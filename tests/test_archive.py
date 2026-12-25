""" What make_archive() puts in a zip, and what repair_zip_file() gets back from a damaged one. """
# Imports
import os
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

import stouputils as stp

# Constants
FILES: dict[str, bytes] = {f"notes/{index}.txt": f"Note {index} of many. ".encode() * 300 for index in range(20)}


# Functions
@pytest.fixture
def folder(tmp_path: Path) -> Path:
	for name, content in FILES.items():
		(tmp_path / "project" / name).parent.mkdir(parents=True, exist_ok=True)
		(tmp_path / "project" / name).write_bytes(content)
	return tmp_path / "project"


def contents(path: Path) -> dict[str, bytes]:
	with zipfile.ZipFile(path) as archive:
		return {name: archive.read(name) for name in archive.namelist()}


def repaired(data: bytes, tmp_path: Path) -> dict[str, bytes]:
	(tmp_path / "damaged.zip").write_bytes(data)
	stp.repair_zip_file(str(tmp_path / "damaged.zip"), str(tmp_path / "repaired.zip"))
	return contents(tmp_path / "repaired.zip")


def test_an_archive_made_in_its_own_source_is_not_in_itself(folder: Path) -> None:
	for _ in range(2):
		assert stp.make_archive(str(folder), str(folder / "release.zip"))
	assert contents(folder / "release.zip") == FILES


@pytest.mark.parametrize("source", ["project", "project/", "project/notes/.."])
def test_a_folder_receives_the_archive_under_the_name_of_its_source(
	folder: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
	monkeypatch.chdir(folder.parent)
	stp.make_archive(source, "out/", create_dir=True)
	assert [path.name for path in (folder.parent / "out").iterdir()] == ["project.zip"]


def test_the_same_files_give_the_same_archive_at_a_given_date(folder: Path) -> None:
	""" Whatever the order and the dates they were written at. """
	copy: Path = folder.parent / "copy"
	for source, names in ((folder, list(FILES)), (copy, list(reversed(FILES)))):
		(source / "notes").mkdir(parents=True, exist_ok=True)
		(source / "empty").mkdir()
		for seconds, name in enumerate(names):
			(source / name).write_bytes(FILES[name])
			os.utime(source / name, (1_700_000_000 + seconds * 60, 1_700_000_000 + seconds * 60))
		stp.make_archive(str(source), f"{source}.zip", override_time=(2026, 1, 1, 0, 0, 0))
	assert Path(f"{folder}.zip").read_bytes() == Path(f"{copy}.zip").read_bytes()


def test_dates_rights_and_empty_folders_are_kept(folder: Path) -> None:
	(folder / "logs").mkdir()
	(folder / "logs/latest.log").write_text("left out")
	script: Path = folder / "notes/0.txt"
	script.chmod(0o755)
	seconds: float = datetime(2024, 2, 29, 12, 30, 4).timestamp()
	os.utime(script, (seconds, seconds))
	stp.make_archive(str(folder), f"{folder}.zip", ignore_patterns="*.log")
	with zipfile.ZipFile(f"{folder}.zip") as archive:
		assert "logs/" in archive.namelist()
		entry: zipfile.ZipInfo = archive.getinfo("notes/0.txt")
	assert entry.date_time == (2024, 2, 29, 12, 30, 4)
	assert entry.external_attr >> 16 & 0o777 == (0o644 if sys.platform == "win32" else 0o755)


def test_a_zip_cut_short_gives_back_the_files_it_still_holds(folder: Path, tmp_path: Path) -> None:
	stp.make_archive(str(folder), str(tmp_path / "a.zip"))
	data: bytes = (tmp_path / "a.zip").read_bytes()
	assert repaired(data[:data.index(b"PK\x01\x02") + 100], tmp_path) == FILES


def test_a_wrong_size_in_the_directory_cuts_no_file(folder: Path, tmp_path: Path) -> None:
	stp.make_archive(str(folder), str(tmp_path / "a.zip"))
	data: bytearray = bytearray((tmp_path / "a.zip").read_bytes())
	size_field: int = data.index(b"PK\x01\x02") + 20
	data[size_field:size_field + 4] = (10).to_bytes(4, "little")
	assert repaired(bytes(data), tmp_path) == FILES


def test_a_damaged_content_is_told(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
	with zipfile.ZipFile(tmp_path / "a.zip", "w") as archive:
		archive.writestr("a.txt", "stored as it is")
	assert repaired((tmp_path / "a.zip").read_bytes().replace(b"stored", b"STORED"), tmp_path) == {"a.txt": b"STORED as it is"}
	assert "a.txt" in capsys.readouterr().err


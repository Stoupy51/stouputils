""" Files read, written and copied, on a real disk since each system treats lines, links and paths its own way. """
# Imports
import os
import sys
from pathlib import Path

import pytest

import stouputils as stp
import stouputils.io.redirect as redirect


# Functions
def test_a_csv_gives_back_the_rows_it_was_written_from(tmp_path: Path) -> None:
	rows: list[list[str]] = [["name", "note"], ["Zoé", "two\r\nlines"]]
	stp.csv_dump(rows, tmp_path / "a.csv")
	assert (tmp_path / "a.csv").read_bytes() == 'name,note\r\nZoé,"two\r\nlines"\r\n'.encode()
	assert stp.csv_load(str(tmp_path / "a.csv"), has_header=False) == rows


def test_a_file_is_copied_beside_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.chdir(tmp_path)
	Path("a.txt").write_text("a")
	stp.super_copy("a.txt", "b.txt")
	assert Path("b.txt").read_text() == "a"


@pytest.mark.skipif(sys.platform == "win32", reason="Links are copies on Windows")
def test_a_link_made_from_a_relative_path_leads_to_its_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.chdir(tmp_path)
	Path("a.txt").write_text("a")
	stp.super_copy("a.txt", "deep/b.txt", symlink=True)
	assert Path("deep/b.txt").samefile("a.txt")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows only lets an administrator make symlinks")
def test_a_folder_is_moved_with_the_links_it_holds(tmp_path: Path) -> None:
	for folder in ("shared", "games"):
		(tmp_path / folder).mkdir()
	(tmp_path / "games/save.dat").write_text("save")
	(tmp_path / "games/mods").symlink_to("../shared")
	stp.redirect_folder(str(tmp_path / "games"), str(tmp_path / "disk/games"), "symlink")
	assert sorted(os.listdir(tmp_path / "disk/games")) == ["mods", "save.dat"]
	assert (tmp_path / "games/mods").samefile(tmp_path / "shared")


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows makes junctions")
def test_a_junction_is_made_whatever_the_name(tmp_path: Path) -> None:
	(tmp_path / "Tom&Jerry").mkdir()
	stp.redirect_folder(str(tmp_path / "Tom&Jerry"), str(tmp_path / "disk/cartoon"), "junction")
	assert os.path.isjunction(tmp_path / "Tom&Jerry")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows makes a junction instead of a mount")
def test_the_line_told_for_fstab_holds_a_name_with_a_space(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
	def no_mount(*_: str) -> None: ...
	monkeypatch.setattr(redirect, "create_bind_mount", no_mount)
	(tmp_path / "my games").mkdir()
	stp.redirect_folder(str(tmp_path / "my games"), str(tmp_path / "disk/my games"), "hardlink")
	told: str = next(line for line in capsys.readouterr().err.splitlines() if "none bind" in line)
	assert stp.remove_ansi(told).split()[2:] == ["none", "bind", "0", "0"]


def test_a_folder_beside_another_is_not_inside_it() -> None:
	assert stp.relative_path("D:/projects/foo-bar/x.py", "D:/projects/foo") == "D:/projects/foo-bar/x.py"


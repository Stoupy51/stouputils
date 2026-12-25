""" What a restore gives back after the accidents a backup folder goes through. """
# Imports
import hashlib
import os
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import stouputils.backup as app

# Constants
OLDEST: datetime = datetime(2026, 5, 18, 4, 0, 47)
""" Date of the first backup the tests write, the others following a week apart. """


# Functions
def write_backup(folder: Path, week: int, files: dict[str, str], deleted: tuple[str, ...] = (), prefix: str = "") -> Path:
	""" Write the zip a backup of these files makes, dated ``week`` weeks after ``OLDEST``. """
	folder.mkdir(parents=True, exist_ok=True)
	path: Path = folder / (prefix + (OLDEST + timedelta(weeks=week)).strftime(app.BACKUP_NAME))
	with zipfile.ZipFile(path, "w") as zipf:
		for name, content in files.items():
			entry = zipfile.ZipInfo(name)
			entry.compress_type = zipfile.ZIP_DEFLATED
			entry.comment = hashlib.sha256(content.encode()).hexdigest().encode()
			zipf.writestr(entry, content)
		if deleted:
			zipf.writestr(app.DELETED_FILES, "\n".join(deleted))
	return path


def stored(path: Path) -> dict[str, str]:
	""" The files of a backup, without its folders. """
	with zipfile.ZipFile(path) as zipf:
		return {name: zipf.read(name).decode() for name in zipf.namelist() if name != app.DELETED_FILES and not name.endswith("/")}


def restored(folder: Path) -> dict[str, str]:
	""" The files as the latest backup of a folder gives them back. """
	app.consolidate_backups(f"{folder}/latest.zip", f"{folder}/restored/all.zip")
	return stored(folder / "restored/all.zip")


def zips(folder: Path) -> list[str]:
	return sorted(path.name for path in folder.glob("*.zip"))


@pytest.fixture
def source(tmp_path: Path) -> Path:
	""" A server with two files, already saved once in ``backups/server``. """
	folder: Path = tmp_path / "server"
	(folder / "world").mkdir(parents=True)
	(folder / "world/level.dat").write_text("world")
	(folder / "server.properties").write_text("motd=1")
	write_backup(tmp_path / "backups/server", 0, {"server/world/level.dat": "world", "server/server.properties": "motd=1"})
	return folder


def back_up(source: Path, *exclude: str) -> dict[str, str]:
	""" Back up a server into ``backups`` beside it, and restore it. """
	app.create_delta_backup(str(source), str(source.parent / "backups"), list(exclude))
	return restored(source.parent / "backups/server")


def entries_after(source: Path) -> dict[str, zipfile.ZipInfo]:
	""" Back up a server and give the files and folders of its restore, with their dates and rights. """
	back_up(source)
	with zipfile.ZipFile(source.parent / "backups/server/restored/all.zip") as zipf:
		return zipf.NameToInfo


def test_the_newest_version_wins_and_a_deleted_file_stays_deleted(tmp_path: Path) -> None:
	write_backup(tmp_path, 0, {"s/plot": "old", "s/gone": "x", "s/back": "old", "s/kept": "k"}, prefix=app.MERGED_PREFIX)
	write_backup(tmp_path, 1, {"s/plot": "new"}, deleted=("s/gone", "s/back"))
	write_backup(tmp_path, 2, {"s/back": "again"})
	assert restored(tmp_path) == {"s/plot": "new", "s/back": "again", "s/kept": "k"}


def test_only_what_changed_since_the_newest_version_is_saved(source: Path) -> None:
	backups: Path = source.parent / "backups/server"
	write_backup(backups, 1, {"server/server.properties": "motd=2"}, deleted=("server/world/level.dat",))
	assert back_up(source) == {"server/world/level.dat": "world", "server/server.properties": "motd=1"}
	(source / "server.properties").write_text("motd=3")
	back_up(source)
	assert stored(backups / zips(backups)[-1]) == {"server/server.properties": "motd=3"}
	back_up(source)
	assert len(zips(backups)) == 4


def test_dates_and_empty_folders_come_back(source: Path) -> None:
	(source / "world/playerdata").mkdir()
	(source / "server.properties").write_text("motd=2")
	for path, seconds in ((source / "server.properties", datetime(2024, 2, 29, 12, 30, 4).timestamp()), (source / "world", 0)):
		os.utime(path, (seconds, seconds))
	entries: dict[str, zipfile.ZipInfo] = entries_after(source)
	assert entries["server/server.properties"].date_time == (2024, 2, 29, 12, 30, 4)
	assert entries["server/world/"].date_time[0] == 1980
	assert "server/world/playerdata/" in entries

	(source / "world/playerdata").rmdir()
	assert "server/world/playerdata/" not in entries_after(source)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such rights")
def test_rights_come_back(source: Path) -> None:
	""" Those of a program saved without them, then those that change while its content does not. """
	script: Path = source / "server.properties"
	for rights in (0o755, 0o640, 0o640):
		script.chmod(rights)
		assert entries_after(source)["server/server.properties"].external_attr >> 16 & 0o777 == rights
	assert len(zips(source.parent / "backups/server")) == 3


def test_a_file_changing_while_it_is_read_is_saved_again(source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	""" A program empties and rewrites its file between the comparison and the copy, always with the same content. """
	settings: Path = source / "server.properties"
	settings.write_text("motd=2")
	hash_file = app.create.get_file_hash

	def emptied_after(path: str, *args: object) -> str | None:
		digest: str | None = hash_file(path)
		if path.endswith("server.properties"):
			settings.write_text("")
		return digest

	monkeypatch.setattr(app.create, "get_file_hash", emptied_after)
	back_up(source)
	monkeypatch.undo()
	settings.write_text("motd=2")
	assert back_up(source)["server/server.properties"] == "motd=2"


@pytest.mark.parametrize("content", ["mot", "motd=9"])
def test_a_content_that_is_not_the_one_hashed_is_saved_again(source: Path, content: str) -> None:
	""" As in the backups of a file that was changing: a size tells at once, and merging them reads what sizes cannot tell. """
	backup: Path = next((source.parent / "backups/server").iterdir())
	with zipfile.ZipFile(backup) as zipf:
		entries: list[tuple[zipfile.ZipInfo, bytes]] = [(entry, zipf.read(entry)) for entry in zipf.infolist()]
	with zipfile.ZipFile(backup, "w") as zipf:
		for entry, saved in entries:
			zipf.writestr(entry, content if entry.filename == "server/server.properties" else saved)

	if len(content) == len("motd=1"):
		app.consolidate_backups(str(backup), str(backup))
		assert stored(backup)["server/server.properties"] == content
	assert back_up(source) == {"server/world/level.dat": "world", "server/server.properties": "motd=1"}


@pytest.mark.parametrize("emptied", [False, True])
def test_a_source_that_is_not_there_deletes_nothing(source: Path, emptied: bool) -> None:  # noqa: FBT001 # given by pytest
	""" A disk that is not mounted leaves no folder, or an empty one. """
	source.rename(source.with_name("elsewhere"))
	if emptied:
		source.mkdir()
	assert len(back_up(source)) == 2


def test_what_cannot_be_read_keeps_its_last_version(source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	real_scandir = os.scandir

	def refuse_world(path: str) -> object:
		if path.endswith("world"):
			raise PermissionError(path)
		return real_scandir(path)

	def refuse_every_file(path: str, on_read: object) -> None: ...

	monkeypatch.setattr(os, "scandir", refuse_world)
	monkeypatch.setattr(app.create, "get_file_hash", refuse_every_file)
	assert back_up(source) == {"server/world/level.dat": "world", "server/server.properties": "motd=1"}


def test_a_copy_cut_short_is_left_out(tmp_path: Path) -> None:
	big: Path = tmp_path / "big"
	big.write_bytes(bytes(3_000_000))

	def stop(_: int) -> None:
		raise OSError("the disk was unplugged")

	with zipfile.ZipFile(tmp_path / "a.zip", "w") as zipf:
		with pytest.raises(OSError, match="unplugged"):
			app.add_file_to_zip(zipf, str(big), "big", stop)
		app.add_file_to_zip(zipf, str(big), "whole")
	with zipfile.ZipFile(tmp_path / "a.zip") as zipf:
		assert zipf.namelist() == ["whole"]
		assert zipf.testzip() is None


def test_a_backup_is_never_named_before_the_newest_one(source: Path) -> None:
	""" The clock went back since a backup, or both come in the same second. """
	backups: Path = source.parent / "backups/server"
	ahead: Path = write_backup(backups, 2000, {"server/server.properties": "motd=2"})
	assert back_up(source)["server/server.properties"] == "motd=1"
	assert zips(backups)[-1] > ahead.name


def test_backups_inside_the_source_leave_themselves_out(source: Path) -> None:
	for _ in range(2):
		app.create_delta_backup(str(source), str(source / "backups"))
	inside: Path = source / "backups/server"
	assert len(zips(inside)) == 1
	assert set(stored(inside / zips(inside)[0])) == {"server/world/level.dat", "server/server.properties"}


def test_backups_never_go_in_the_source_itself(source: Path) -> None:
	app.create_delta_backup(str(source), str(source.parent))
	assert zips(source) == []


def test_two_sources_with_the_same_name_never_mix(source: Path) -> None:
	""" Even once the backups that tell their source are merged. """
	back_up(source)
	backups: Path = source.parent / "backups/server"
	newest: str = str(backups / zips(backups)[-1])
	app.consolidate_backups(newest, newest)
	other: Path = source.parent / "other/server"
	other.mkdir(parents=True)
	(other / "a.txt").write_text("a")
	app.create_delta_backup(str(other), str(source.parent / "backups"))
	assert restored(backups) == {"server/world/level.dat": "world", "server/server.properties": "motd=1"}


def test_the_backups_of_a_source_that_moved_go_on(source: Path) -> None:
	back_up(source)
	moved: Path = source.parent / "moved/server"
	moved.parent.mkdir()
	source.rename(moved)
	(moved / "server.properties").write_text("motd=2")
	app.create_delta_backup(str(moved), str(source.parent / "backups"))
	assert restored(source.parent / "backups/server") == {"server/world/level.dat": "world", "server/server.properties": "motd=2"}


def test_exclusions_are_relative_to_the_source(source: Path) -> None:
	(source / "world/cache").mkdir()
	(source / "cache").mkdir()
	(source / "world/cache/a").write_text("kept")
	(source / "cache/a").write_text("left out")
	assert set(back_up(source, "cache/*", "server.prop*")) == {"server/world/level.dat", "server/world/cache/a"}


def test_a_deleted_name_takes_no_other_file_with_it(source: Path) -> None:
	(source / "notes").write_text("n")
	odd: Path = source / "notes\u2028old"
	odd.write_text("odd")
	assert len(back_up(source)) == 4
	odd.unlink()
	assert set(back_up(source)) == {"server/world/level.dat", "server/server.properties", "server/notes"}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no named pipes in folders, and no such names")
def test_linux_oddities_neither_block_nor_lose_files(source: Path) -> None:
	subprocess.run(["mkfifo", source / "console.in"], check=True)
	(source / "plugins\\config.yml").write_text("windows separator")
	(source / "a").write_text("a")
	newline: Path = source / "a\nserver"
	newline.write_text("newline")
	(source / "linked").symlink_to(source / "world")
	assert {"server/plugins\\config.yml", "server/a", "server/a\nserver"} <= set(back_up(source))
	newline.unlink()
	assert "server/a" in back_up(source)


def test_a_backup_without_hashes_does_not_pass_for_the_one_before(source: Path) -> None:
	""" A repaired zip has lost its hashes, and the server came back to what it was before that zip. """
	backups: Path = source.parent / "backups/server"
	with zipfile.ZipFile(write_backup(backups, 1, {}), "w") as zipf:
		zipf.writestr("server/server.properties", "motd=2")
	assert back_up(source)["server/server.properties"] == "motd=1"


def test_consolidating_a_folder_or_nothing(tmp_path: Path) -> None:
	write_backup(tmp_path, 0, {"s/a": "a"})
	app.consolidate_backups(f"{tmp_path}/", str(tmp_path / "out/full.zip"))
	assert stored(tmp_path / "out/full.zip") == {"s/a": "a"}
	with pytest.raises(FileNotFoundError):
		app.consolidate_backups(str(tmp_path / "missing.zip"), str(tmp_path / "out/other.zip"))


def test_a_consolidation_may_replace_one_of_its_sources(tmp_path: Path) -> None:
	write_backup(tmp_path, 0, {"s/a": "a"})
	newest: Path = write_backup(tmp_path, 1, {"s/b": "é" * 1000})
	app.consolidate_backups(str(newest), str(newest))
	assert stored(newest) == {"s/a": "a", "s/b": "é" * 1000}


def test_limiting_keeps_every_file_however_often_it_runs(tmp_path: Path) -> None:
	for week in range(6):
		write_backup(tmp_path, week, {f"s/{week}": str(week)})
	(tmp_path / "before_migration.zip").write_bytes(b"put there by hand")
	for limit in (4, 4, 1, 1):
		app.limit_backups(limit, str(tmp_path))
	assert restored(tmp_path) == {f"s/{week}": str(week) for week in range(6)}
	assert len(zips(tmp_path)) == 3


def test_limiting_goes_on_after_being_stopped(tmp_path: Path) -> None:
	""" Stopped before the old backups were deleted, it finds its own consolidation beside them. """
	for week in range(3):
		write_backup(tmp_path, week, {f"s/{week}": str(week)})
	newest: str = f"{tmp_path}/{zips(tmp_path)[-1]}"
	app.consolidate_backups(newest, f"{tmp_path}/{app.MERGED_PREFIX}{Path(newest).name}")
	app.limit_backups(2, str(tmp_path))
	assert restored(tmp_path) == {"s/0": "0", "s/1": "1", "s/2": "2"}


def test_limiting_never_deletes_what_it_could_not_copy(tmp_path: Path) -> None:
	""" The next backup finds the damaged file missing, and saves it again. """
	for week in range(4):
		write_backup(tmp_path, week, {f"s/{week}": f"content {week} " * 50})
	unreadable, damaged = tmp_path / zips(tmp_path)[1], tmp_path / zips(tmp_path)[2]
	unreadable.write_bytes(b"cut short")
	first_file: bytearray = bytearray(damaged.read_bytes())
	first_file[40] ^= 0xFF
	damaged.write_bytes(first_file)
	app.limit_backups(2, str(tmp_path))
	assert {unreadable.name, damaged.name} <= set(zips(tmp_path))
	assert {name for backup in app.get_all_previous_backups(str(tmp_path)).values() for name in backup} == {"s/0", "s/3"}


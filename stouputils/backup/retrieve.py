
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import datetime
import os
import zipfile
from collections.abc import Iterable, Mapping
from contextlib import suppress

from ..decorators import measure_time
from ..io.path import clean_path
from ..print.message import warning
from .hash import extract_hash_from_zipinfo
from .source import SourceFile

# Constants
BACKUP_NAME: str = "%Y_%m_%d-%H_%M_%S.zip"
""" Name of a backup, after the date it was made at. """
MERGED_PREFIX: str = "consolidated_"
""" What comes before that name when the zip holds several backups merged into one. """
DELETED_FILES: str = "__deleted_files__.txt"
""" Entry of a backup listing the files deleted since the one before it, one per line. """


def backup_date(path: str) -> datetime.datetime | None:
	""" When a backup was made, read from its name, None for a zip that is not one.

	>>> backup_date("/backups/consolidated_2026_05_18-04_00_47.zip")
	datetime.datetime(2026, 5, 18, 4, 0, 47)
	>>> backup_date("/backups/before_migration.zip") is None
	True
	"""
	try:
		return datetime.datetime.strptime(os.path.basename(path).removeprefix(MERGED_PREFIX), BACKUP_NAME)
	except ValueError:
		return None


def list_backups(backup_folder: str) -> list[str]:
	""" Paths of the backups a folder holds, oldest first. Any other file is left out, a zip put there by hand included. """
	dated: list[tuple[datetime.datetime, str]] = [
		(date, name) for name in os.listdir(backup_folder) if (date := backup_date(name)) is not None
	]
	return [clean_path(os.path.join(os.path.abspath(backup_folder), name)) for _, name in sorted(dated)]


def read_deleted_files(zipf: zipfile.ZipFile) -> list[str]:
	""" Names of the files a backup marks as deleted. """
	# Only "\n" separates them, where splitlines() would also cut a name at characters such as "\u2028"
	return zipf.read(DELETED_FILES).decode().split("\n") if DELETED_FILES in zipf.namelist() else []


# Function to retrieve all previous backups in a folder
@measure_time(message="Retrieving previous backups")
def get_all_previous_backups(backup_folder: str, current: Mapping[str, SourceFile] | None = None) -> dict[str, dict[str, str]]:
	""" Retrieves all previous backups in a folder and maps each backup to a dictionary of file paths and their hashes.

	Args:
		backup_folder: The folder containing previous backup zip files
		current:       The files as they are now, see :func:`read_backup_hashes`
	Returns:
		Dictionary mapping backup file paths to dictionaries of {file_path: file_hash}, ordered from newest to oldest
	"""
	backups: dict[str, dict[str, str]] = {}

	# Resolve each file path to its newest known state
	resolved_files: set[str] = set()
	for zip_path in reversed(list_backups(backup_folder)):
		try:
			backups[zip_path] = read_backup_hashes(zip_path, resolved_files, current or {})
		except Exception as e:  # noqa: BLE001 # a damaged backup is reported and skipped
			warning(f"Error reading backup {zip_path}: {e}")
	return backups


def read_backup_hashes(zip_path: str, resolved_files: set[str], current: Mapping[str, SourceFile]) -> dict[str, str]:
	""" The hash of every file a backup stores that no newer backup already resolved, empty for a file stored without its hash.

	Args:
		resolved_files: Files a newer backup stored or deleted, completed in place with the ones this backup stores or deletes.
		current:        The files as they are now. One stored with another size or other rights also gets an empty hash.
	"""
	with zipfile.ZipFile(zip_path, "r") as zipf:
		file_hashes: dict[str, str] = {
			inf.filename: (extract_hash_from_zipinfo(inf) or "") if may_be_current(inf, current.get(inf.filename)) else ""
			for inf in zipf.infolist() if inf.filename != DELETED_FILES and inf.filename not in resolved_files
		}
		resolved_files.update(file_hashes, read_deleted_files(zipf))
	return file_hashes


def may_be_current(stored: zipfile.ZipInfo, file: SourceFile | None) -> bool:
	""" Whether an entry of a backup may be a file as it is now, None for one that is gone, going by all but its content.

	The size also tells the entry of a file that was cut short while the hash beside it is the one of the whole file.
	An entry without a date was stored without its rights, which only makes a program worth saving again.

	>>> from dataclasses import replace
	>>> script = SourceFile("/srv/start.sh", "srv/start.sh", size=0, rights=0o100755)
	>>> old = zipfile.ZipInfo("srv/start.sh")
	>>> may_be_current(old, script), may_be_current(old, replace(script, rights=0o100644)), may_be_current(old, None)
	(False, True, True)
	"""
	if file is None:
		return True
	if stored.date_time == zipfile.ZipInfo().date_time:
		return stored.file_size == file.size and not file.rights & 0o111
	return (stored.file_size, stored.external_attr >> 16) == (file.size, file.rights)


def recorded_source(backups: Iterable[str]) -> str:
	""" Path of the source that the newest of these backups came from, empty when none of them tells it.

	Args:
		backups: Backup ZIP files, newest first.
	"""
	for path in backups:
		with suppress(Exception), zipfile.ZipFile(path, "r") as zipf:
			if zipf.comment:
				return os.fsdecode(zipf.comment)
	return ""


# Function to check if a file exists in any previous backup
def is_file_in_any_previous_backup(file_path: str, file_hash: str, previous_backups: dict[str, dict[str, str]]) -> bool:
	""" Checks if a file with the same hash exists in any previous backup.

	Args:
		file_path:        The relative path of the file
		file_hash:        The SHA-256 hash of the file
		previous_backups: Dictionary mapping backup zip paths to their stored file hashes
	Returns:
		True if the file exists unchanged in any previous backup, False otherwise
	"""
	return any(file_hashes.get(file_path) == file_hash for file_hashes in previous_backups.values())


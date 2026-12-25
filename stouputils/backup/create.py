
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import datetime
import errno
import fnmatch
import hashlib
import os
import time
import zipfile
from collections.abc import Callable

from ..decorators import handle_error, measure_time
from ..io.path import clean_path, super_open
from ..io.utils import read_chunks, zip_entry
from ..print.message import info, warning
from ..print.progress_tqdm import bytes_progress
from .hash import get_file_hash
from .retrieve import (
	BACKUP_NAME,
	DELETED_FILES,
	backup_date,
	get_all_previous_backups,
	is_file_in_any_previous_backup,
	list_backups,
	recorded_source,
)
from .source import SourceFile, SourceScanner


# Helper to write a file into a ZipFile in chunks, storing its hash in the ZipInfo comment
def add_file_to_zip(zipf: zipfile.ZipFile, source_path: str, arcname: str, on_read: Callable[[int], object] | None = None) -> None:
	""" Write a file into a zip along with the hash of the bytes written, since a file in use is not the one hashed a moment before.

	A read or a write that fails leaves the file out of the zip.

	Args:
		on_read: Called with the number of bytes of each chunk read.
	"""
	digest = hashlib.sha256()
	with open(source_path, "rb") as f:
		zip_info: zipfile.ZipInfo = zip_entry(os.fstat(f.fileno()), arcname)
		try:
			with zipf.open(zip_info, "w", force_zip64=True) as zf:
				for chunk in read_chunks(f):
					digest.update(chunk)
					zf.write(chunk)
					if on_read is not None:
						on_read(len(chunk))
		except BaseException:
			# zipfile lists an entry as soon as it is closed, however little of it was written
			zipf.filelist = [entry for entry in zipf.filelist if entry is not zip_info]
			zipf.NameToInfo.pop(arcname, None)
			raise
	zip_info.comment = digest.hexdigest().encode()


def add_folder_to_zip(zipf: zipfile.ZipFile, source_path: str, arcname: str) -> None:
	""" Write a folder into a zip, without what it holds, along with the hash of nothing so that it compares like a file.

	Args:
		arcname: Name in the zip, with a slash at its end.
	"""
	zip_info: zipfile.ZipInfo = zip_entry(os.stat(source_path), arcname)
	zip_info.comment = hashlib.sha256().hexdigest().encode()
	zipf.open(zip_info, "w").close()


# Main backup function that creates a delta backup (only changed files)
@measure_time(message="Creating ZIP backup")
@handle_error
def create_delta_backup(source_path: str, destination_folder: str, exclude_patterns: list[str] | None = None) -> None:
	""" Creates a ZIP delta backup, saving only modified or new files while tracking deleted files.

	Files and folders keep their date and their rights. A file is saved again when its content or its rights change, not its date.

	Args:
		source_path:        Path to the source file or directory to back up
		destination_folder: Path to the folder where the backup will be saved
		exclude_patterns:   List of glob patterns to exclude from backup, relative to the source or to its parent folder
	Raises:
		FileNotFoundError: If the source is missing, or empty while previous backups hold files, instead of marking them all deleted
		ValueError:        If the backups would go in the source itself, or among those of another source with the same name

	.. code-block:: python

		> create_delta_backup("/path/to/source", "/path/to/backups", exclude_patterns=["libraries/*", "cache/*"])
		[INFO HH:MM:SS] Creating ZIP backup
		[INFO HH:MM:SS] Backup created: '/path/to/backups/backup_2025_02_18-10_00_00.zip'
	"""
	source_path = os.path.abspath(source_path)
	if not os.path.exists(source_path):
		raise FileNotFoundError(f"Source '{source_path}' does not exist")

	# Setup backup paths and create destination folder
	base_name: str = os.path.basename(source_path) or "backup"
	backup_folder: str = clean_path(os.path.join(os.path.abspath(destination_folder), base_name))
	os.makedirs(backup_folder, exist_ok=True)
	if os.path.samefile(source_path, backup_folder):
		raise ValueError(f"The backups of '{source_path}' would go in the source itself, choose another destination")
	refuse_backups_of_another_source(source_path, backup_folder)
	remove_interrupted_backups(backup_folder)

	# Compare the source with the newest version of every file already saved
	source: SourceScanner = SourceScanner(source_path, exclude_patterns or [], backup_folder)
	source.scan()
	current: dict[str, SourceFile] = {file.arcname: file for file in source.files}
	previous_backups: dict[str, dict[str, str]] = get_all_previous_backups(backup_folder, current)
	previous_files: set[str] = {file for backup in previous_backups.values() for file in backup}
	saved_count: int = sum(not name.endswith("/") for name in previous_files)
	if saved_count and all(file.is_folder for file in source.files) and not source.unreadable:
		raise FileNotFoundError(f"Source '{source_path}' is empty, while its previous backups hold {saved_count} files")
	changed_files: list[SourceFile] = list_changed_files(source, previous_backups)
	deleted_files: list[str] = list_deleted_files(source, previous_files)

	# The backup takes its name once complete, so that one cut short never passes for a backup
	destination_zip: str = next_backup_path(backup_folder)
	if (changed_files or deleted_files) and write_backup(destination_zip, source_path, changed_files, deleted_files):
		info(f"Backup created: '{destination_zip}'")
	else:
		info(f"No files to backup, skipping creation of backup '{destination_zip}'")


def refuse_backups_of_another_source(source_path: str, backup_folder: str) -> None:
	""" Raise a ValueError when a folder holds the backups of another source that still exists, whose files would be marked deleted.

	A source that is gone was moved, and its backups go on with the new path.
	"""
	previous: str = recorded_source(reversed(list_backups(backup_folder)))
	if not previous or previous == source_path:
		return
	if not os.path.exists(previous):
		warning(f"The backups of '{backup_folder}' came from '{previous}', which is gone, and go on with '{source_path}'")
	elif not os.path.samefile(previous, source_path):
		raise ValueError(
			f"'{backup_folder}' holds the backups of '{previous}', another source with the same name as '{source_path}'. "
			"Choose another destination, or move these backups elsewhere to start over."
		)


def remove_interrupted_backups(backup_folder: str) -> None:
	""" Delete the temporary files left by a backup killed over a day ago, a running one writing to its own all along. """
	for name in fnmatch.filter(os.listdir(backup_folder), ".*.zip.*.tmp"):
		path: str = f"{backup_folder}/{name}"
		if time.time() - os.path.getmtime(path) > 24 * 60 * 60:
			os.remove(path)


def list_changed_files(source: SourceScanner, previous_backups: dict[str, dict[str, str]]) -> list[SourceFile]:
	""" The files that are new or whose content is not the one last saved, without the ones that cannot be read to be compared. """
	known: list[SourceFile] = [file for file in source.files if any(backup.get(file.arcname) for backup in previous_backups.values())]
	unchanged: set[str] = set()
	with bytes_progress(sum(file.size for file in known), f"Comparing '{source.base_name}'") as bar:
		for file in known:
			file_hash: str | None = None if file.is_folder else get_file_hash(file.path, bar.update)
			if file_hash is None or is_file_in_any_previous_backup(file.arcname, file_hash, previous_backups):
				unchanged.add(file.arcname)
	return [file for file in source.files if file.arcname not in unchanged]


def list_deleted_files(source: SourceScanner, previous_files: set[str]) -> list[str]:
	""" Names the previous backups hold and the source does not, leaving out what it holds without letting it be read. """
	missing: set[str] = previous_files - {file.arcname for file in source.files} - set(source.unreadable)
	unreadable_folders: tuple[str, ...] = tuple(f"{name}/" for name in source.unreadable)

	# A name holding a newline cannot be listed: cut in two, it would delete another file
	return sorted(name for name in missing if not name.startswith(unreadable_folders) and "\n" not in name)


def next_backup_path(backup_folder: str) -> str:
	""" Path of a new backup, dated from now, or a second after the newest one when the clock is not past it.

	Two backups in the same second, or in the hour lived twice in autumn, would otherwise replace each other or change order.
	"""
	date: datetime.datetime = datetime.datetime.now()
	backups: list[str] = list_backups(backup_folder)
	if backups and (newest := backup_date(backups[-1])) is not None:
		date = max(date, newest + datetime.timedelta(seconds=1))
	return f"{backup_folder}/{date.strftime(BACKUP_NAME)}"


def write_backup(destination_zip: str, source_path: str, changed_files: list[SourceFile], deleted_files: list[str]) -> bool:
	""" Write a backup, warning about the files that cannot be read.

	Args:
		source_path: Kept as the comment of the zip, for :func:`refuse_backups_of_another_source`.
	Returns:
		Whether anything was saved, the backup being removed otherwise.
	"""
	base_name: str = os.path.basename(os.path.dirname(destination_zip))
	with (
		super_open(destination_zip, "wb") as file, zipfile.ZipFile(file, "w") as zipf,
		bytes_progress(sum(changed.size for changed in changed_files), f"Saving '{base_name}'") as bar,
	):
		zipf.comment = os.fsencode(source_path)
		for changed in changed_files:
			try:
				if changed.is_folder:
					add_folder_to_zip(zipf, changed.path, changed.arcname)
				else:
					add_file_to_zip(zipf, changed.path, changed.arcname, bar.update)
			except (OSError, UnicodeEncodeError) as e:
				if isinstance(e, OSError) and e.errno == errno.ENOSPC:
					raise
				warning(f"Error writing file {changed.path} to backup: {e}")
		if deleted_files:
			zipf.writestr(DELETED_FILES, "\n".join(deleted_files), compress_type=zipfile.ZIP_DEFLATED)

	if not zipf.filelist:
		os.remove(destination_zip)
	return bool(zipf.filelist)


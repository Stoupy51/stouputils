
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import copy
import hashlib
import os
import struct
import zipfile
from collections.abc import Callable
from itertools import groupby
from typing import IO

from ..config import StouputilsConfig as Cfg
from ..decorators import measure_time
from ..io.path import clean_path, super_open
from ..print.message import info, warning
from ..print.progress_tqdm import bytes_progress
from .hash import extract_hash_from_zipinfo
from .retrieve import DELETED_FILES, list_backups, read_deleted_files, recorded_source


# Function to consolidate multiple backups into one comprehensive backup
@measure_time(message="Consolidating backups")
def consolidate_backups(zip_path: str, destination_zip: str) -> set[str]:
	""" Consolidates the files from the given backup and all previous ones into a new ZIP file,
	ensuring that the most recent version of each file is kept and deleted files are not restored.

	A file whose content is damaged is left out and marked as deleted, so that the next backup of the source saves it again.
	A content that is not the one of the hash beside it loses this hash, for the same reason.

	Args:
		zip_path:        Path to the latest backup ZIP file (If endswith "/latest.zip" or is a folder, the latest backup will be used)
		destination_zip: Path to the destination ZIP file where the consolidated backup will be saved
	Returns:
		The backups that could not be read whole, the only ones to hold what the consolidated backup lacks
	Raises:
		FileNotFoundError: If ``zip_path`` is not a backup

	.. code-block:: python

		> consolidate_backups("/path/to/backups/latest.zip", "/path/to/consolidated.zip")
		[INFO HH:MM:SS] Consolidating backups
		[INFO HH:MM:SS] Consolidated backup created: '/path/to/consolidated.zip'
	"""
	zip_path = clean_path(os.path.abspath(zip_path))
	destination_zip = clean_path(os.path.abspath(destination_zip))
	backups: list[str] = list_backups_up_to(zip_path)
	file_registry, deleted_files, damaged_backups = build_file_registry(backups)

	# The consolidated backup takes its name once complete, and may be one of those it was made from
	total: int = sum(inf.file_size for _, inf in file_registry.values())
	with (
		super_open(destination_zip, "wb") as file, zipfile.ZipFile(file, "w") as zipf_out,
		bytes_progress(total, f"Consolidating '{os.path.basename(os.path.dirname(backups[0]))}'") as bar,
	):
		zipf_out.comment = os.fsencode(recorded_source(backups))
		for backup_path, entries in groupby(file_registry.values(), key=lambda entry: entry[0]):
			with open(backup_path, "rb") as source, zipfile.ZipFile(source) as zipf_in:
				for _, inf in entries:
					try:
						is_content_hashed: bool = check_entry(zipf_in, inf, bar.update)
					except Exception as e:  # noqa: BLE001 # damaged content may raise anything as it is read
						warning(f"'{inf.filename}' is damaged in {backup_path}: {e}")
						damaged_backups.add(backup_path)
						deleted_files.add(inf.filename)
						continue

					if not is_content_hashed:
						warning(f"'{inf.filename}' was changing while {backup_path} saved it, the next backup saves it again")
						inf.comment = b""
					copy_entry(source, inf, zipf_out)

		# Add only unresolved deleted files to the consolidated backup
		active_deleted_files: list[str] = sorted(deleted_files - set(zipf_out.namelist()))
		if active_deleted_files:
			zipf_out.writestr(DELETED_FILES, "\n".join(active_deleted_files), compress_type=zipfile.ZIP_DEFLATED)

	info(f"Consolidated backup created: {destination_zip}")
	return damaged_backups


def list_backups_up_to(zip_path: str) -> list[str]:
	""" A backup and those before it, newest first, or every backup of a folder given as such or with ``/latest.zip`` after it. """
	is_folder: bool = os.path.isdir(zip_path)
	backups: list[str] = list_backups(zip_path if is_folder else os.path.dirname(zip_path))
	if zip_path in backups:
		backups = backups[:backups.index(zip_path) + 1]
	elif not backups or not (is_folder or zip_path.endswith("/latest.zip")):
		raise FileNotFoundError(f"No backup at '{zip_path}'")
	return backups[::-1]


def build_file_registry(backup_paths: list[str]) -> tuple[dict[str, tuple[str, zipfile.ZipInfo]], set[str], set[str]]:
	""" The newest stored version of every file across backups, and the files some backup marked as deleted.

	A file a backup deletes is not taken from older backups, while one stored in that same backup still counts.

	Args:
		backup_paths: Backup ZIP files, newest first.
	Returns:
		Each file name mapped to the backup holding it and its entry there, in the order the backups store them,
		then the deleted files, and the backups that cannot be opened.
	"""
	deleted_files: set[str] = set()
	damaged_backups: set[str] = set()
	file_registry: dict[str, tuple[str, zipfile.ZipInfo]] = {}
	for backup_path in backup_paths:
		try:
			with zipfile.ZipFile(backup_path, "r") as zipf_in:
				newly_deleted: list[str] = read_deleted_files(zipf_in)
				for inf in zipf_in.infolist():
					if inf.filename != DELETED_FILES and inf.filename not in deleted_files:
						file_registry.setdefault(inf.filename, (backup_path, inf))
				deleted_files.update(newly_deleted)
		except Exception as e:  # noqa: BLE001 # a damaged backup is reported and skipped
			warning(f"Error processing backup {backup_path}: {e}")
			damaged_backups.add(backup_path)
	return file_registry, deleted_files, damaged_backups


def check_entry(zipf: zipfile.ZipFile, inf: zipfile.ZipInfo, on_read: Callable[[int], object]) -> bool:
	""" Read an entry to its end, which raises when its content is not the one that was written.

	Returns:
		Whether it is also the content of the hash beside it, if any, which a file rewritten during its backup may not be.
	"""
	digest = hashlib.sha256()
	with zipf.open(inf, "r") as content:
		while chunk := content.read(Cfg.CHUNK_SIZE):
			digest.update(chunk)
			on_read(len(chunk))
	return extract_hash_from_zipinfo(inf) in (None, digest.hexdigest())


def copy_entry(source: IO[bytes], inf: zipfile.ZipInfo, zipf_out: zipfile.ZipFile) -> None:
	""" Copy an entry without decompressing it, where zipfile can only write a content it compresses, ten times slower.

	Args:
		source: The zip file holding the entry, as opened by ``open()``.
	"""
	target: IO[bytes] | None = zipf_out.fp
	assert target is not None, "the destination is closed"
	copied: zipfile.ZipInfo = copy.copy(inf)
	copied.header_offset = zipf_out.start_dir
	copied.extra = b""

	# The sizes of the name and of the extra field end the 30 bytes in front of them, then comes the content
	source.seek(inf.header_offset + 26)
	source.seek(sum(struct.unpack("<2H", source.read(4))), os.SEEK_CUR)
	target.seek(copied.header_offset)
	target.write(copied.FileHeader())
	left: int = inf.compress_size
	while chunk := source.read(min(left, Cfg.LARGE_CHUNK_SIZE)):
		target.write(chunk)
		left -= len(chunk)

	# What zipfile does after writing an entry of its own
	zipf_out.start_dir = target.tell()
	zipf_out.filelist.append(copied)
	zipf_out.NameToInfo[copied.filename] = copied


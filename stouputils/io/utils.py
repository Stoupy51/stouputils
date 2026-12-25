
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import os
import stat
import time
from collections.abc import Iterator
from contextlib import suppress
from typing import IO, Any
from zipfile import ZIP_DEFLATED, ZipInfo

from ..config import StouputilsConfig as Cfg

# Constants
ZIP_DATES: tuple[int, int] = (315619200, 4354560000)
""" First and last ``st_mtime`` a zip can hold in every time zone, 1980-01-02 and 2107-12-29. """


# Functions
def read_chunks(file: IO[bytes]) -> Iterator[bytes]:
	""" Read an open file in chunks, no larger than itself when it is small.

	Windows takes longer to give a whole chunk of memory than to read a small file into it.
	"""
	size: int = min(max(os.fstat(file.fileno()).st_size + 1, 65536), Cfg.CHUNK_SIZE)
	while chunk := file.read(size):
		yield chunk

def zip_entry(stats: os.stat_result, name: str) -> ZipInfo:
	""" Entry of a zip for a file or a folder, with its date and its rights.

	Args:
		name: Name in the zip, with a slash at its end for a folder.

	>>> entry = zip_entry(os.stat(os.curdir), "folder/")
	>>> entry.is_dir(), entry.date_time > (1980, 1, 1, 0, 0, 0)
	(True, True)
	"""
	date: time.struct_time = time.localtime(min(max(stats.st_mtime, ZIP_DATES[0]), ZIP_DATES[1]))
	entry: ZipInfo = ZipInfo(name, (date.tm_year, date.tm_mon, date.tm_mday, date.tm_hour, date.tm_min, date.tm_sec))
	entry.external_attr = zip_rights(stats) << 16
	if entry.is_dir():
		entry.external_attr |= 0x10  # The same for MS-DOS
		return entry
	entry.compress_type = ZIP_DEFLATED
	entry.file_size = stats.st_size
	return entry

def zip_rights(stats: os.stat_result) -> int:
	""" Kind and rights of a file or a folder, as a zip keeps them.

	Windows has no such rights beyond read-only, so what comes from there gets the ones Linux gives to a new file.
	"""
	if os.name != "nt":
		return stats.st_mode & 0xFFFF
	return stats.st_mode & ~(0o022 if stat.S_ISDIR(stats.st_mode) else 0o133) & 0xFFFF

def safe_close(file: IO[Any] | int | Any | None) -> None:
	""" Safely close a file object (or file descriptor) after flushing, ignoring any exceptions.

	Args:
		file: The file object or file descriptor to close
	"""
	if isinstance(file, int):
		if file != -1:
			for func in (os.fsync, os.close):
				with suppress(Exception):
					func(file)
	elif file:
		for func in ("flush", "close"):
			with suppress(Exception):
				getattr(file, func)()


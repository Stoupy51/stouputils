
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import os
from collections.abc import Iterator
from contextlib import suppress
from typing import IO, Any

from ..config import StouputilsConfig as Cfg


# Functions
def read_chunks(file: IO[bytes]) -> Iterator[bytes]:
	""" Read an open file in chunks, no larger than itself when it is small.

	Windows takes longer to give a whole chunk of memory than to read a small file into it.
	"""
	size: int = min(max(os.fstat(file.fileno()).st_size + 1, 65536), Cfg.CHUNK_SIZE)
	while chunk := file.read(size):
		yield chunk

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


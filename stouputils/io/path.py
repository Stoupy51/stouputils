
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import io
import os
import shutil
import stat
import sys
from collections.abc import Buffer
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import IO, Any


# Function that takes a relative path and returns the absolute path of the directory
def get_root_path(relative_path: str | Path, go_up: int = 0) -> str:
	""" Get the absolute path of the directory.
	Usually used to get the root path of the project using the __file__ variable.

	Args:
		relative_path: The path to get the absolute directory path from
		go_up:         Number of parent directories to go up (default: 0)
	Returns:
		The absolute path of the directory

	.. code-block:: python

		> get_root_path(__file__)
		'C:/Users/Alexandre-PC/AppData/Local/Programs/Python/Python310/lib/site-packages/stouputils'

		> get_root_path(__file__, 3)
		'C:/Users/Alexandre-PC/AppData/Local/Programs/Python/Python310'
	"""
	return clean_path(
		os.path.dirname(os.path.abspath(relative_path))
		+ "/.." * go_up
	) or "."

# Function that returns the relative path of a file
def relative_path(file_path: str | Path, relative_to: str | Path = "") -> str:
	""" Get the relative path of a file relative to a given directory.

	Args:
		file_path:   The path to get the relative path from
		relative_to: The path to get the relative path to (default: current working directory -> os.getcwd())
	Returns:
		The relative path of the file

	>>> relative_path("D:/some/random/path/stouputils/io.py", "D:\\\\some")
	'random/path/stouputils/io.py'
	>>> relative_path("D:/some/random/path/stouputils/io.py", "D:\\\\some\\\\")
	'random/path/stouputils/io.py'
	"""
	if not relative_to:
		relative_to = os.getcwd()
	file_path = clean_path(file_path)
	relative_to = clean_path(relative_to, trailing_slash=False) or clean_path(os.getcwd())
	if f"{file_path}/".startswith(f"{relative_to}/"):
		return clean_path(os.path.relpath(file_path, relative_to)) or "."
	return file_path or "."

# For easy file copy
def super_copy(src: str | Path, dst: str | Path, *, create_dir: bool = True, symlink: bool = False) -> str:
	""" Copy a file (or a folder) from the source to the destination

	Args:
		src:        The source path
		dst:        The destination path
		create_dir: Whether to create the directory if it doesn't exist (default: True)
		symlink:    Whether to create a symlink instead of copying (Linux only)
	Returns:
		The destination path
	"""
	# Disable symlink functionality on Windows as it uses shortcuts instead of proper symlinks
	symlink = symlink and os.name != "nt"
	src, dst = os.fspath(src), os.fspath(dst)
	if create_dir and os.path.dirname(dst):
		os.makedirs(os.path.dirname(dst), exist_ok=True)

	is_dir: bool = os.path.isdir(src)
	if not symlink:
		return shutil.copytree(src, dst, dirs_exist_ok=True) if is_dir else shutil.copy(src, dst)

	# An existing destination is replaced, unless it already is the source
	if os.path.exists(dst):
		if os.path.samefile(src, dst):
			return dst
		if is_dir and os.path.isdir(dst):
			shutil.rmtree(dst)
		else:
			os.remove(dst)
	# A link is followed from the folder it is in, not from the current one
	target: str = src if os.path.isabs(src) else os.path.relpath(src, os.path.dirname(dst.rstrip("/")) or ".")
	os.symlink(target.rstrip("/"), dst.rstrip("/"), target_is_directory=is_dir)
	return dst

# For easy file management
def super_open(file_path: str | Path, mode: str, encoding: str = "utf-8", *, atomic: bool = True) -> IO[Any]:
	""" Open a file with the given mode, creating the directory if it doesn't exist (only if writing)

	In ``"w"`` or ``"wb"`` mode the file is written atomically: the content goes to a temporary file beside it,
	which takes its place once closed. A reader sees the old content or the new one, never half of it,
	and a process killed mid-write, or a ``with`` block that raises, leaves the old file.
	The new file keeps the permissions and the owner of the old one, and a symlink keeps pointing to it.
	A hard-linked file, a device, a pipe, or a file whose owner this process cannot give back is written in place.
	Atomic does not mean durable: call ``os.fsync(f.fileno())`` before closing a file that must survive a power cut.

	Args:
		file_path: The path to the file
		mode:      The mode to open the file with, ex: "w", "r", "a", "wb", "rb", "ab"
		encoding:  The encoding to use when opening the file (default: "utf-8")
		atomic:    Whether "w" and "wb" write atomically, False for a file read while written, such as a log (default: True)
	Returns:
		The file object, ready to be used

	>>> import tempfile
	>>> folder = tempfile.mkdtemp()
	>>> with super_open(f"{folder}/state.json", "w") as f:
	...     _ = f.write('{"ready": true}')
	>>> with super_open(f"{folder}/state.json", "w") as f:
	...     _ = f.write('{"ready": fa')
	...     raise ValueError("stopped mid-write")
	Traceback (most recent call last):
	...
	ValueError: stopped mid-write
	>>> read_file(f"{folder}/state.json"), os.listdir(folder)
	('{"ready": true}', ['state.json'])
	>>> shutil.rmtree(folder)
	"""
	# Make directory
	file_path = clean_path(file_path)
	if "/" in file_path and ("w" in mode or "a" in mode):
		os.makedirs(os.path.dirname(file_path), exist_ok=True)

	# Write under a temporary name, unless only a write in place keeps the file what it is
	if atomic and mode in ("w", "wt", "wb") and (target := _replaceable(file_path)):
		with suppress(PermissionError):
			raw = _ReplacingFile(*target)
			if "b" in mode:
				return _ReplacingBytes(raw)
			return _ReplacingText(raw, encoding)

	# Open file and return
	if "b" in mode:
		return open(file_path, mode)
	return open(file_path, mode, encoding = encoding) # Always use utf-8 encoding to avoid issues

# Function that says which file a rename may replace for a path
def _replaceable(file_path: str) -> tuple[str, os.stat_result | None] | None:
	""" The file a rename may replace when writing a path, a symlink's target rather than the link, with its status if it exists.

	Args:
		file_path: The path to write
	Returns:
		The path to rename over and its status, None when only a write in place keeps the file what it is

	>>> _replaceable("a/path/that/does/not/exist.json")
	('a/path/that/does/not/exist.json', None)
	"""
	try:
		status: os.stat_result = os.lstat(file_path)
		if stat.S_ISLNK(status.st_mode):
			file_path = os.path.realpath(file_path)
			status = os.stat(file_path)
	except FileNotFoundError:
		return file_path, None

	# A device or a pipe is written in place, and a hard link renamed over would leave the other names the old content
	if not stat.S_ISREG(status.st_mode) or status.st_nlink > 1:
		return None
	return file_path, status

# The file super_open() writes under a temporary name
class _ReplacingFile(io.FileIO):
	""" A temporary file beside the one it replaces, renamed over it once closed, or removed when its ``with`` block raised. """

	def __init__(self, target: str, status: os.stat_result | None) -> None:
		""" Create the temporary file, with the permissions and the owner of the file it replaces.

		Args:
			target: The file to replace once closed
			status: The status of that file, None if it doesn't exist yet
		Raises:
			PermissionError: The directory refuses a new file, or the owner of the old one cannot be given back
		"""
		# In the same directory, as os.replace() only renames within one filesystem
		self.temporary: str = f"{os.path.dirname(target) or '.'}/.{os.path.basename(target)}.{os.urandom(4).hex()}.tmp"
		""" Where the content goes until the file is closed """
		self.failed: bool = False
		""" Whether the block writing the file raised, which keeps the old one """
		self.incomplete: bool = False
		""" Whether the last write failed, as on a full disk, which keeps the old one too """
		super().__init__(self.temporary, "x")
		self.name = target

		if status and sys.platform != "win32":
			try:
				os.chmod(self.fileno(), stat.S_IMODE(status.st_mode))
				created: os.stat_result = os.fstat(self.fileno())
				if (created.st_uid, created.st_gid) != (status.st_uid, status.st_gid):
					os.chown(self.fileno(), status.st_uid, status.st_gid)
			except PermissionError:
				self.failed = True
				self.close()
				raise

	def write(self, data: Buffer, /) -> int:
		""" Write to the temporary file, which also happens as the file is closed, once its ``with`` block has ended well. """
		self.incomplete = True
		written: int = super().write(data)
		self.incomplete = False
		return written

	def close(self) -> None:
		""" Rename the temporary file over the one it replaces, or remove it if it was not written whole. """
		if self.closed:
			return
		super().close()
		if self.failed or self.incomplete:
			os.remove(self.temporary)
			return

		# Windows refuses to rename over a file another process holds open, as a sticky directory over another user's file
		try:
			os.replace(self.temporary, str(self.name))
		except PermissionError:
			try:
				shutil.copyfile(self.temporary, str(self.name))
			finally:
				os.remove(self.temporary)

# The text file super_open() returns for a "w" mode
class _ReplacingText(io.TextIOWrapper):
	""" A text file whose content takes the place of the old one once closed, unless its ``with`` block raised. """

	def __init__(self, replacing: _ReplacingFile, encoding: str) -> None:
		super().__init__(io.BufferedWriter(replacing), encoding=encoding)
		self.replacing: _ReplacingFile = replacing

	@property
	def mode(self) -> str:
		""" The mode super_open() was given, as open() tells it """
		return "w"

	def __exit__(self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: TracebackType | None) -> None:
		self.replacing.failed = exc_type is not None
		super().__exit__(exc_type, exc_val, exc_tb)

# The binary file super_open() returns for a "wb" mode
class _ReplacingBytes(io.BufferedWriter):
	""" A binary file whose content takes the place of the old one once closed, unless its ``with`` block raised. """

	def __init__(self, replacing: _ReplacingFile) -> None:
		super().__init__(replacing)
		self.replacing: _ReplacingFile = replacing

	@property
	def mode(self) -> str:
		""" The mode super_open() was given, as open() tells it """
		return "wb"

	def __exit__(self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: TracebackType | None) -> None:
		self.replacing.failed = exc_type is not None
		super().__exit__(exc_type, exc_val, exc_tb)

def read_file(file_path: str | Path, encoding: str = "utf-8") -> str:
	""" Read the content of a file and return it as a string

	Args:
		file_path: The path to the file
		encoding:  The encoding to use when opening the file (default: "utf-8")
	Returns:
		The content of the file
	"""
	with super_open(file_path, "r", encoding=encoding) as f:
		return f.read()

# Function that replace the "~" by the user's home directory
def replace_tilde(path: str | Path) -> str:
	""" Replace the "~" by the user's home directory

	Args:
		path: The path to replace the "~" by the user's home directory
	Returns:
		The path with the "~" replaced by the user's home directory

	.. code-block:: python

		> replace_tilde("~/Documents/test.txt")
		'/home/user/Documents/test.txt'
	"""
	if isinstance(path, Path):
		path = str(path)

	# Only expand tilde if it's at the start of the path (not in middle like Windows short names)
	if path.startswith("~"):
		return os.path.expanduser(path).replace("\\", "/")
	return path.replace("\\", "/")

# Utility function to clean the path
def clean_path(file_path: str | Path, *, trailing_slash: bool = True) -> str:
	""" Clean the path by replacing backslashes with forward slashes and simplifying the path

	Args:
		file_path:      The path to clean
		trailing_slash: Whether to keep the trailing slash, ex: "test/" -> "test/"
	Returns:
		The cleaned path
	>>> clean_path("C:\\\\Users\\\\Stoupy\\\\Documents\\\\test.txt")
	'C:/Users/Stoupy/Documents/test.txt'
	>>> clean_path("Some Folder////")
	'Some Folder/'
	>>> clean_path("test/uwu/1/../../")
	'test/'
	>>> clean_path("some/./folder/../")
	'some/'
	>>> clean_path("folder1/folder2/../../folder3")
	'folder3'
	>>> clean_path("./test/./folder/")
	'test/folder/'
	>>> clean_path("C:/folder1\\\\folder2")
	'C:/folder1/folder2'
	>>> clean_path("sftp://example.com/./folder/../file.txt")
	'sftp://example.com/file.txt'
	"""
	import re

	# Replace tilde
	file_path = replace_tilde(str(file_path))

	# Check if original path ends with slash
	ends_with_slash: bool = file_path.endswith(('/', '\\'))

	# Extract and preserve URL scheme (e.g. "sftp://", "https://")
	scheme: str = ""
	scheme_match = re.match(r'^([a-zA-Z][a-zA-Z0-9+\-.]*://)', file_path)
	if scheme_match:
		scheme = scheme_match.group(1)
		file_path = file_path[len(scheme):]

	# Use os.path.normpath to clean up the path
	file_path = os.path.normpath(file_path)

	# Convert backslashes to forward slashes
	file_path = file_path.replace(os.sep, '/')

	# Add trailing slash back if original had one
	if ends_with_slash and not file_path.endswith('/'):
		file_path += '/'

	# Remove trailing slash if requested
	if not trailing_slash and file_path.endswith('/'):
		file_path = file_path[:-1]

	# Reattach scheme
	file_path = scheme + file_path

	# Return the cleaned path
	return file_path if file_path != "." else ""


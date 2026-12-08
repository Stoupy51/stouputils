
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import os
import secrets
import shutil
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path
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
	relative_to = clean_path(relative_to)
	if file_path.startswith(relative_to):
		return clean_path(os.path.relpath(file_path, relative_to)) or "."
	return file_path or "."

# For easy file copy
def super_copy(src: str | Path, dst: str | Path, create_dir: bool = True, symlink: bool = False) -> str:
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
	if create_dir:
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
	os.symlink(src.rstrip("/"), dst.rstrip("/"), target_is_directory=is_dir)
	return dst

# For easy file management
def super_open(file_path: str | Path, mode: str, encoding: str = "utf-8") -> IO[Any]:
	""" Open a file with the given mode, creating the directory if it doesn't exist (only if writing)

	Args:
		file_path: The path to the file
		mode:      The mode to open the file with, ex: "w", "r", "a", "wb", "rb", "ab"
		encoding:  The encoding to use when opening the file (default: "utf-8")
	Returns:
		The file object, ready to be used
	"""
	# Make directory
	file_path = clean_path(file_path)
	if "/" in file_path and ("w" in mode or "a" in mode):
		os.makedirs(os.path.dirname(file_path), exist_ok=True)

	# Open file and return
	if "b" in mode:
		return open(file_path, mode)
	return open(file_path, mode, encoding = encoding) # Always use utf-8 encoding to avoid issues

# For files that a crash or a reader must never see half written
@contextmanager
def atomic_open(file_path: str | Path, mode: str = "w", encoding: str = "utf-8") -> Generator[IO[Any]]:
	""" Open a file to write it whole, which takes the place of the old one only once the block ends without an error.

	The content goes to a temporary file in the same directory, which is then renamed over the file:
	a reader sees either the old content or the new one, and a process killed mid-write leaves the old one.
	The new file keeps the permissions of the one it replaces, and the directory is created if it doesn't exist.

	Args:
		file_path: The path to the file
		mode:      "w" for text, "wb" for bytes
		encoding:  The encoding of a text file (default: "utf-8")
	Returns:
		The temporary file, ready to be written

	>>> import tempfile
	>>> folder = tempfile.mkdtemp()
	>>> with atomic_open(f"{folder}/state.json") as f:
	...     _ = f.write('{"ready": true}')
	>>> with atomic_open(f"{folder}/state.json") as f:
	...     _ = f.write('{"ready": fa')
	...     raise ValueError("stopped mid-write")
	Traceback (most recent call last):
	...
	ValueError: stopped mid-write
	>>> read_file(f"{folder}/state.json"), os.listdir(folder)
	('{"ready": true}', ['state.json'])
	>>> shutil.rmtree(folder)
	"""
	assert mode in ("w", "wb"), f"atomic_open() writes a whole file, its mode is 'w' or 'wb', not {mode!r}"
	file_path = clean_path(file_path)
	directory: str = os.path.dirname(file_path) or "."
	os.makedirs(directory, exist_ok=True)

	# In the same directory, as os.replace() only renames within one filesystem
	temporary: str = f"{directory}/.{os.path.basename(file_path)}.{secrets.token_hex(4)}.tmp"
	try:
		with open(temporary, mode.replace("w", "x"), encoding=None if "b" in mode else encoding) as f:
			yield f
			f.flush()
			os.fsync(f.fileno())
		if os.path.exists(file_path):
			shutil.copymode(file_path, temporary)
		os.replace(temporary, file_path)
	except BaseException:
		with suppress(FileNotFoundError):
			os.remove(temporary)
		raise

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
def clean_path(file_path: str | Path, trailing_slash: bool = True) -> str:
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


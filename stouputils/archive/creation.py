
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import fnmatch
import os
from collections.abc import Iterator
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from ..decorators import LogLevels, handle_error
from ..io.path import clean_path, super_copy, super_open
from ..io.utils import read_chunks
from ..print.progress_tqdm import bytes_progress


# Function that makes an archive with consistency (same zip file each time)
@handle_error
def make_archive(
	source: str,
	destinations: list[str] | str | None = None,
	override_time: tuple[int, int, int, int, int, int] | None = None,
	*,
	create_dir: bool = False,
	ignore_patterns: str | None = None,
) -> bool:
	""" Create a zip archive from a source directory with consistent file timestamps.
	(Meaning deterministic zip file each time)

	Creates a zip archive from the source directory and copies it to one or more destinations.
	Every file is dated from override_time, or from 1980-01-01 if it is not specified.
	Uses the default compression level (6) with ZIP_DEFLATED algorithm, the maximum one being much slower for 0.5 % less.

	Args:
		source:          The source folder to archive
		destinations:    The destination folder(s) or file(s) to copy the archive to
		override_time:   The constant time to use for the archive
			(e.g. (2024, 1, 1, 0, 0, 0) for 2024-01-01 00:00:00)
		create_dir:      Whether to create the destination directory if it doesn't exist
		ignore_patterns: Glob pattern(s) of the files to ignore, one pattern or several separated by commas
			(e.g. "*.pyc" or "*.pyc,__pycache__,*.log")
	Returns:
		Always returns True unless any strong error

	.. code-block:: python

		> make_archive("/path/to/source", "/path/to/destination.zip")
		> make_archive("/path/to/source", ["/path/to/destination.zip", "/path/to/destination2.zip"])
		> make_archive("src", "hello_from_year_2085.zip", override_time=(2085,1,1,0,0,0))
		> make_archive("src", "output.zip", ignore_patterns="*.pyc")
		> make_archive("src", "output.zip", ignore_patterns="__pycache__")
		> make_archive("src", "output.zip", ignore_patterns="*.pyc,__pycache__,*.log")
	"""
	if not destinations:
		raise ValueError("destinations must be a list of at least one destination")

	# A destination ending with "/" is a directory, receiving the archive under the source's name
	archive_name: str = os.path.basename(os.path.abspath(source)) + ".zip"
	destinations = [
		os.path.join(dest, archive_name) if dest.endswith(("/", "\\")) else dest
		for dest in ([destinations] if isinstance(destinations, str) else destinations)
	]

	# Create the archive, the copies creating their own folders when they are made
	destination: str = clean_path(destinations[0])
	destination = destination if ".zip" in os.path.basename(destination) else destination + ".zip"
	if not create_dir and not os.path.isdir(os.path.dirname(destination) or "."):
		raise FileNotFoundError(f"The folder of '{destination}' does not exist, and create_dir is not set")
	ignore_pattern_list: list[str] = [pattern.strip() for pattern in ignore_patterns.split(",")] if ignore_patterns else []
	zip_folder(source, destination, ignore_pattern_list, override_time)

	# Copy the archive to the destination(s)
	for dest_file in destinations[1:]:
		message: str = f"Unable to copy '{destination}' to '{dest_file}'"
		copy = handle_error(super_copy, exceptions=Exception, message=message, error_log=LogLevels.WARNING)
		copy(destination, clean_path(dest_file), create_dir=create_dir)
	return True


def zip_folder(
	source: str, destination: str, ignore_patterns: list[str], override_time: tuple[int, int, int, int, int, int] | None
) -> None:
	""" Write every file under ``source`` into a new zip, at its path relative to ``source``.

	The archive is the same byte for byte whenever the files are, and takes its name once complete.

	Args:
		ignore_patterns: Glob patterns of the files and folders left out, matched as in :func:`matches_any`.
		override_time:   Timestamp given to every entry, None for 1980-01-01, the first date a zip can hold.
	Raises:
		OSError: If ``source`` is not a folder, or one of its folders cannot be read
	"""
	# The files are listed first, so that an archive made inside its own source is not in itself
	archive_path: str = os.path.normcase(os.path.abspath(destination))
	files: list[tuple[str, str, int]] = [
		file for file in list_files(os.path.abspath(source), ignore_patterns) if os.path.normcase(file[0]) != archive_path
	]
	with (
		super_open(destination, "wb") as target, ZipFile(target, "w") as zip,
		bytes_progress(sum(size for _, _, size in files), f"Archiving '{os.path.basename(destination)}'") as bar,
	):
		for path, name, size in files:
			info: ZipInfo = ZipInfo(name)
			info.compress_type = ZIP_DEFLATED
			info.file_size = size
			if override_time:
				info.date_time = override_time
			with open(path, "rb") as f, zip.open(info, "w") as entry:
				for chunk in read_chunks(f):
					entry.write(chunk)
					bar.update(len(chunk))


def list_files(folder: str, ignore_patterns: list[str], folder_name: str = "") -> Iterator[tuple[str, str, int]]:
	""" Path, name in the archive and size of each file under a folder, in an order that depends on their names alone.

	Args:
		folder_name: Name of the folder in the archive, with a slash at its end, empty for the source itself.
	"""
	with os.scandir(folder) as scanned:
		entries: list[os.DirEntry[str]] = sorted(scanned, key=lambda entry: entry.name)
	for entry in entries:
		if entry.is_file() and not matches_any(f"{folder_name}{entry.name}", ignore_patterns):
			yield entry.path, f"{folder_name}{entry.name}", entry.stat().st_size
	for entry in entries:
		if entry.is_dir(follow_symlinks=False) and not matches_any(entry.name, ignore_patterns):
			yield from list_files(entry.path, ignore_patterns, f"{folder_name}{entry.name}/")


def matches_any(path: str, patterns: list[str]) -> bool:
	""" Whether the path, or its last component, matches one of the glob patterns.

	>>> matches_any("src/cache/data.pyc", ["*.pyc"]), matches_any("src/__pycache__", ["__pycache__"]), matches_any("a.py", [])
	(True, True, False)
	"""
	return any(fnmatch.fnmatch(os.path.basename(path), pattern) or fnmatch.fnmatch(path, pattern) for pattern in patterns)


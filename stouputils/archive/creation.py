
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import fnmatch
import os
from collections.abc import Iterator
from zipfile import ZipFile, ZipInfo

from ..decorators import LogLevels, handle_error
from ..io.path import clean_path, super_copy, super_open
from ..io.utils import read_chunks, zip_entry
from ..print.progress_tqdm import bytes_progress


# Function that makes an archive, the same zip file each time when it is given a date
@handle_error
def make_archive(
	source: str,
	destinations: list[str] | str | None = None,
	override_time: tuple[int, int, int, int, int, int] | None = None,
	*,
	create_dir: bool = False,
	ignore_patterns: str | None = None,
) -> bool:
	""" Create a zip archive from a source directory and copy it to one or more destinations.

	Files keep their date and their rights, and empty folders are kept too.
	Uses the default compression level (6) with ZIP_DEFLATED algorithm, the maximum one being much slower for 0.5 % less.

	Args:
		source:          The source folder to archive
		destinations:    The destination folder(s) or file(s) to copy the archive to
		override_time:   Date given to every file instead of its own, which makes the same zip file each time from the same files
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
	""" Write every file and empty folder under ``source`` into a new zip, at its path relative to ``source``.

	The archive takes its name once complete.

	Args:
		ignore_patterns: Glob patterns of the files and folders left out, matched as in :func:`matches_any`.
		override_time:   Date given to every entry, None to keep the ones of the files.
	Raises:
		OSError: If ``source`` is not a folder, or one of its folders cannot be read
	"""
	# The files are listed first, so that an archive made inside its own source is not in itself
	archive_path: str = os.path.normcase(os.path.abspath(destination))
	entries: list[tuple[str, ZipInfo]] = [
		found for found in list_entries(os.path.abspath(source), ignore_patterns) if os.path.normcase(found[0]) != archive_path
	]
	with (
		super_open(destination, "wb") as target, ZipFile(target, "w") as zip,
		bytes_progress(sum(entry.file_size for _, entry in entries), f"Archiving '{os.path.basename(destination)}'") as bar,
	):
		for path, entry in entries:
			if override_time:
				entry.date_time = override_time
			if entry.is_dir():
				zip.open(entry, "w").close()
				continue
			with open(path, "rb") as f, zip.open(entry, "w") as content:
				for chunk in read_chunks(f):
					content.write(chunk)
					bar.update(len(chunk))


def list_entries(folder: str, ignore_patterns: list[str], folder_name: str = "") -> Iterator[tuple[str, ZipInfo]]:
	""" Path and entry of each file and empty folder under a folder, in an order that depends on their names alone.

	Args:
		folder_name: Name of the folder in the archive, with a slash at its end, empty for the source itself.
	"""
	with os.scandir(folder) as scanned:
		found: list[os.DirEntry[str]] = sorted(scanned, key=lambda entry: entry.name)
	files = [entry for entry in found if entry.is_file() and not matches_any(f"{folder_name}{entry.name}", ignore_patterns)]
	folders = [entry for entry in found if entry.is_dir(follow_symlinks=False) and not matches_any(entry.name, ignore_patterns)]
	if folder_name and not files and not folders:
		yield folder, zip_entry(os.stat(folder), folder_name)

	for entry in files:
		yield entry.path, zip_entry(entry.stat(), f"{folder_name}{entry.name}")
	for entry in folders:
		yield from list_entries(entry.path, ignore_patterns, f"{folder_name}{entry.name}/")


def matches_any(path: str, patterns: list[str]) -> bool:
	""" Whether the path, or its last component, matches one of the glob patterns.

	>>> matches_any("src/cache/data.pyc", ["*.pyc"]), matches_any("src/__pycache__", ["__pycache__"]), matches_any("a.py", [])
	(True, True, False)
	"""
	return any(fnmatch.fnmatch(os.path.basename(path), pattern) or fnmatch.fnmatch(path, pattern) for pattern in patterns)


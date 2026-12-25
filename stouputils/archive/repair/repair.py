
# Lazy imports (PEP 810), ignored before Python 3.15
from ...lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import itertools
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import ClassVar
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from ...decorators.error_handling import handle_error
from ...io.path import super_open
from ...print.message import warning
from ...print.progress_tqdm import bytes_progress
from .scanner import CentralEntry, LocalHeader, RecoveredContent, ZipScanner


# Classes
# Every recovered entry advances entry_index, and is added to seen_names and recovered_ends
@dataclass
class RecoveredArchive:
	""" Archive being rebuilt, which decides what each recovered entry is named. """
	METADATA_NAME: ClassVar[str] = "pack.mcmeta"
	""" Entry worth a second recovery pass, since a pack is worthless without it. """
	SUPPORTED_METHODS: ClassVar[tuple[int, ...]] = (0, 8)
	""" Compression methods this module can decode, stored and deflated. """

	scanner: ZipScanner
	""" View over the damaged archive. """
	zip_file: ZipFile
	""" Archive being written. """
	on_read: Callable[[int], object] | None = None
	""" Called with the compressed size of each entry recovered. """
	seen_names: set[str] = field(default_factory=set[str])
	""" Names already written, so a duplicate never silently replaces an entry. """
	entry_index: int = 0
	""" Counter naming the entries whose own name did not survive. """
	recovered_ends: dict[int, int] = field(default_factory=dict[int, int])
	""" Offset right after each recovered content, by the offset of its first byte. """
	damaged: list[str] = field(default_factory=list[str])
	""" Entries written although their content is cut short or altered. """
	lost: list[str] = field(default_factory=list[str])
	""" Entries nothing could be read from. """

	def unique_name(self, name: str) -> str:
		""" Make a name that no written entry uses yet.

		Args:
			name: Name the entry would like to take
		Returns:
			Same name, or a suffixed variant when it is already taken
		>>> import io
		>>> with ZipFile(io.BytesIO(), "w") as zip_file:
		...     archive = RecoveredArchive(scanner=ZipScanner(b""), zip_file=zip_file, seen_names={"v1.2/a", "v1.2/a_recovered"})
		...     archive.unique_name("v1.2/a")
		'v1.2/a_recovered_2'
		"""
		if name not in self.seen_names:
			return name
		stem, extension = os.path.splitext(name)
		suffixes: Iterable[str] = itertools.chain(("_recovered",), (f"_recovered_{number}" for number in itertools.count(2)))
		return next(variant for suffix in suffixes if (variant := f"{stem}{suffix}{extension}") not in self.seen_names)

	def write(self, name: str, header: LocalHeader, content: RecoveredContent | None) -> None:
		""" Write one entry, or note that it is lost when it has no content. """
		if content is None:
			self.lost.append(name)
			return

		name = self.unique_name(name)
		self.zip_file.writestr(name, content.content)
		self.seen_names.add(name)
		self.recovered_ends[header.data_start] = content.end
		if not content.intact:
			self.damaged.append(name)
		if self.on_read is not None:
			self.on_read(content.end - header.data_start)

	def write_central_entry(self, entry: CentralEntry) -> None:
		""" Recover one entry from its central directory metadata.

		Args:
			entry: Entry announced by the central directory
		"""
		name: str = self.scanner.sanitize_name(entry.name, self.entry_index)
		header: LocalHeader | None = self.scanner.read_local_header(self.scanner.find_local_header_near(entry.local_offset))
		if header is None:
			self.lost.append(name)
			return
		local_name: str = self.scanner.sanitize_name(header.name, self.entry_index)
		self.entry_index += 1

		# The directory sometimes announces a directory where the local header knows a real file
		if name.endswith("/") and not local_name.endswith("/"):
			name = local_name

		method: int = entry.method if entry.method in self.SUPPORTED_METHODS else header.method
		self.write(name, header, self.scanner.extract_content(method, header.data_start, (entry.csize, header.csize), entry.crc))

	def write_local_entries(self, wanted: str | None) -> None:
		""" Recover the entries the central directory did not lead to, from the header in front of each content.

		Args:
			wanted: The only name to recover, None for all of them.
		"""
		position: int = self.scanner.data.find(self.scanner.LOCAL_SIGNATURE)
		while position != -1:
			end: int = position + 4
			header: LocalHeader | None = self.scanner.read_local_header(position)
			if header is not None and header.data_start not in self.recovered_ends:
				name: str = self.scanner.sanitize_name(header.name, self.entry_index)
				self.entry_index += 1
				if wanted in (None, name):
					content = self.scanner.extract_content(header.method, header.data_start, (header.csize,), header.crc)
					self.write(name, header, content)

			# What a recovered content holds is skipped, since it may be another archive
			if header is not None:
				end = max(end, self.recovered_ends.get(header.data_start, 0))
			position = self.scanner.data.find(self.scanner.LOCAL_SIGNATURE, end)


# Functions
@handle_error
def repair_zip_file(file_path: str, destination: str) -> bool:
	""" Try to repair a corrupted zip file by ignoring some of the errors

	This function manually parses the ZIP file structure to extract files even when the ZIP file is corrupted.
	It reads the central directory entries and attempts to decompress each file individually,
	then turns to the header in front of each file when the end of the archive is missing.
	A warning names the files written with a damaged content, and the ones that are lost.

	Args:
		file_path:   Path of the zip file to repair
		destination: Destination of the new file
	Returns:
		Always returns True unless any strong error
	Raises:
		BadZipFile: If nothing can be recovered

	.. code-block:: python

		> repair_zip_file("/path/to/source.zip", "/path/to/destination.zip")
	"""
	# Check
	if not os.path.exists(file_path):
		raise FileNotFoundError(f"File '{file_path}' not found")
	dirname: str = os.path.dirname(destination)
	if dirname and not os.path.exists(dirname):
		raise FileNotFoundError(f"Directory '{dirname}' not found")

	# Read the entire ZIP file into memory
	with open(file_path, "rb") as f:
		scanner = ZipScanner(f.read())

	# Recover entries primarily from central directory metadata
	with (
		super_open(destination, "wb") as target, ZipFile(target, "w", compression=ZIP_DEFLATED) as new_zip_file,
		bytes_progress(scanner.size, f"Repairing '{os.path.basename(file_path)}'") as bar,
	):
		archive = RecoveredArchive(scanner=scanner, zip_file=new_zip_file, on_read=bar.update)
		for entry in scanner.central_entries():
			archive.write_central_entry(entry)

		is_cut: bool = ZipScanner.EOCD_SIGNATURE not in scanner.data
		if is_cut or RecoveredArchive.METADATA_NAME not in archive.seen_names:
			archive.write_local_entries(None if is_cut else RecoveredArchive.METADATA_NAME)
		if not archive.seen_names:
			raise BadZipFile(f"Nothing can be recovered from '{file_path}'")

	for names, fate in ((archive.damaged, "recovered do not match the checksum they had in the archive"), (archive.lost, "are lost")):
		if names:
			warning(f"{len(names)} files {fate}, starting with {', '.join(names[:10])}")
	return True


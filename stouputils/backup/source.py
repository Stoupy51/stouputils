
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import fnmatch
import os
from dataclasses import dataclass, field

from ..io.utils import zip_rights
from ..print.message import warning


# Classes
@dataclass(frozen=True)
class SourceFile:
	""" A file or a folder to back up. """
	path: str
	arcname: str
	""" Name in the backup, relative to the parent folder of the source, with a slash at its end for a folder. """
	size: int
	""" Bytes of its content, 0 for a folder. """
	rights: int
	""" What :func:`~stouputils.io.utils.zip_rights` gives. """

	@property
	def is_folder(self) -> bool:
		return self.arcname.endswith("/")


# scan() fills files and unreadable as it goes through the folders
@dataclass
class SourceScanner:
	""" Lists the files a backup covers, and what the source holds without letting it be read, which must not pass for deleted. """
	source_path: str
	exclude_patterns: list[str]
	backup_folder: str
	""" Left out when it is inside the source, since a backup would read itself while it is written. """
	files: list[SourceFile] = field(default_factory=list[SourceFile])
	unreadable: list[str] = field(default_factory=list[str])
	""" Names in the backup of the files and folders that could not be read. """

	@property
	def base_name(self) -> str:
		return os.path.basename(self.source_path)

	def scan(self) -> None:
		if not os.path.isdir(self.source_path):
			self.take(self.source_path, self.base_name, os.stat(self.source_path))
			return
		folders: list[tuple[str, str]] = [(self.source_path, self.base_name)]
		while folders:
			folders += self.scan_folder(*folders.pop())

	def scan_folder(self, folder: str, folder_name: str) -> list[tuple[str, str]]:
		""" Take one folder and its files.

		Returns:
			The folders it holds, as ``(path, name in the backup)``.
		"""
		try:
			with os.scandir(folder) as scanned:
				entries: list[os.DirEntry[str]] = sorted(scanned, key=lambda entry: entry.name)
			if folder_name:
				self.take(folder, f"{folder_name}/", os.stat(folder))
		except OSError as e:
			self.report_unreadable(folder, folder_name, str(e))
			return []

		subfolders: list[tuple[str, str]] = []
		for entry in entries:
			arcname: str = f"{folder_name}/{entry.name}" if folder_name else entry.name
			if entry.is_dir(follow_symlinks=False):
				if not self.is_excluded(f"{arcname}/") and not os.path.samefile(entry.path, self.backup_folder):
					subfolders.append((entry.path, arcname))
			elif not self.is_excluded(arcname):
				self.take_file(entry, arcname)
		return subfolders

	def take_file(self, entry: os.DirEntry[str], arcname: str) -> None:
		""" Add an entry to the files. A pipe would block whoever opens it, and a linked folder may lead back to this one. """
		try:
			if entry.is_file():
				self.take(entry.path, arcname, entry.stat())
				return
			reason: str = "it is a link to a folder" if entry.is_dir() else "it is neither a file nor a folder"
		except OSError as e:
			reason = str(e)
		self.report_unreadable(entry.path, arcname, reason)

	def take(self, path: str, arcname: str, stats: os.stat_result) -> None:
		size: int = 0 if arcname.endswith("/") else stats.st_size
		self.files.append(SourceFile(path, arcname, size, zip_rights(stats)))

	def report_unreadable(self, path: str, arcname: str, reason: str) -> None:
		self.unreadable.append(arcname)
		warning(f"'{path}' is not backed up, and stays as it is in the previous backups: {reason}")

	def is_excluded(self, arcname: str) -> bool:
		""" Whether a glob pattern matches a name of the backup, with or without the folder of the source in front.

		Args:
			arcname: Name of a file, or of a folder with a slash at its end, excluded when the pattern matches all it may hold.

		>>> scanner = SourceScanner("/srv/server", ["cache/*", "*.tmp"], "/backups/server")
		>>> [scanner.is_excluded(f"server/{name}") for name in ("cache/a.bin", "cache/", "world/cache/a.bin", "a.tmp")]
		[True, True, False, True]
		"""
		patterns: list[str] = self.exclude_patterns
		if arcname.endswith("/"):
			patterns = [pattern for pattern in patterns if pattern.endswith(("*", "/"))]
		names: tuple[str, str] = (arcname, arcname.removeprefix(f"{self.base_name}/"))
		return any(fnmatch.fnmatch(name, pattern) for pattern in patterns for name in names)


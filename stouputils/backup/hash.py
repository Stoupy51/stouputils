
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import hashlib
import zipfile
from collections.abc import Callable

from ..io.utils import read_chunks
from ..print.message import warning


# Function to compute the SHA-256 hash of a file
def get_file_hash(file_path: str, on_read: Callable[[int], object] | None = None) -> str | None:
	""" Computes the SHA-256 hash of a file.

	Args:
		on_read: Called with the number of bytes of each chunk read, such as the ``update`` of a progress bar
	Returns:
		SHA-256 hash as a hexadecimal string or None if an error occurs
	"""
	try:
		sha256_hash = hashlib.sha256()
		with open(file_path, "rb") as f:
			for chunk in read_chunks(f):
				sha256_hash.update(chunk)
				if on_read is not None:
					on_read(len(chunk))
		return sha256_hash.hexdigest()
	except OSError as e:
		warning(f"Error computing hash for file {file_path}: {e}")
		return None

# Function to extract the stored hash from a ZipInfo object's comment
def extract_hash_from_zipinfo(zip_info: zipfile.ZipInfo) -> str | None:
	""" Extracts the stored hash from a ZipInfo object's comment.

	Args:
		zip_info: The ZipInfo object representing a file in the ZIP
	Returns:
		The stored hash if available, otherwise None
	"""
	comment: bytes | None = zip_info.comment
	comment_str: str | None = comment.decode() if comment else None
	return comment_str if comment_str and len(comment_str) == 64 else None  # Ensure it's a valid SHA-256 hash


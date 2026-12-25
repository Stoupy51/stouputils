
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import os

from ..decorators import handle_error, measure_time
from ..print.message import info, warning
from .consolidate import consolidate_backups
from .retrieve import MERGED_PREFIX, list_backups


# Function to limit the number of delta backups by consolidating the oldest ones
@measure_time(message="Limiting backups")
@handle_error
def limit_backups(max_backups: int, backup_folder: str, *, keep_oldest: bool = True) -> None:
	""" Limits the number of delta backups by consolidating the oldest ones.

	If the number of backups exceeds max_backups, the oldest backups are consolidated
	into a single backup file, then deleted, until the count is within the limit.
	A backup that cannot be read whole is never deleted, and counts in addition to the limit.

	Args:
		max_backups:   Maximum number of delta backups to keep
		backup_folder: Path to the folder containing backups
		keep_oldest:   If True, never delete the oldest backup (default: True)

	.. code-block:: python

		> limit_backups(5, "/path/to/backups")
		[INFO HH:MM:SS] Limiting backups
		[INFO HH:MM:SS] Consolidated 3 oldest backups into '/path/to/backups/consolidated_YYYY_MM_DD-HH_MM_SS.zip'
		[INFO HH:MM:SS] Deleted 3 old backups
	"""
	if max_backups < 1:
		raise ValueError("max_backups must be at least 1")

	# Take one more backup than there are in excess, since their consolidation counts as one
	backups: list[str] = list_backups(backup_folder)
	first: int = 1 if keep_oldest else 0
	merged: list[str] = backups[first:first + len(backups) - max_backups + 1]
	if len(backups) <= max_backups or len(merged) < 2:
		info(f"Nothing to consolidate among {len(backups)} backups, for a limit of {max_backups}")
		return
	info(f"Found {len(backups)} backups, consolidating {len(merged)} oldest backups...")

	# The consolidated backup is dated like the newest one it holds, and may be that one
	folder, newest_name = os.path.split(merged[-1])
	consolidated_path: str = f"{folder}/{MERGED_PREFIX}{newest_name.removeprefix(MERGED_PREFIX)}"
	damaged_backups: set[str] = consolidate_backups(merged[-1], consolidated_path)
	for backup_path in merged:
		if backup_path in damaged_backups:
			warning(f"Keeping '{backup_path}', which could not be read whole")
		elif backup_path != consolidated_path:
			os.remove(backup_path)
			info(f"Deleted old backup: {os.path.basename(backup_path)}")


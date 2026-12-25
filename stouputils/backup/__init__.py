"""
💾 This module provides utilities for backup management.

- :py:func:`~cli.backup_cli` - Main entry point for command line usage
- :py:func:`~create.create_delta_backup` - Creates a ZIP delta backup, saving only modified or new files while tracking deleted files
- :py:func:`~consolidate.consolidate_backups` - Consolidates the files from the given backup and all previous ones into a new ZIP file
- :py:func:`~limiter.limit_backups` - Limits the number of delta backups by consolidating the oldest ones
- :py:func:`~hash.get_file_hash` - Computes the SHA-256 hash of a file
- :py:func:`~hash.extract_hash_from_zipinfo` - Extracts the stored hash from a ZipInfo object's comment
- :py:func:`~retrieve.get_all_previous_backups` - Maps each backup of a folder to its file paths and their hashes
- :py:func:`~retrieve.is_file_in_any_previous_backup` - Checks if a file with the same hash exists in any previous backup

.. code-block:: python

	import time
	from pathlib import Path
	import stouputils as stp

	# Create a project with 300 text files
	for index in range(300):
		path: str = f"project/notes/note_{index}.txt"
		stp.super_open(path, "w").write(f"Note {index}. " * 2000)

	# First backup: every file is saved
	stp.create_delta_backup("project", "backups")

	# Edit one file and delete another
	Path("project/notes/note_0.txt").write_text("Edited")
	Path("project/notes/note_1.txt").unlink()
	time.sleep(1)  # Backups are named by the second

	# Second backup: only the edited file and the deletion are saved
	stp.create_delta_backup("project", "backups")

	# Merge the latest backup with the ones before it into one complete zip
	latest_backup = sorted(Path("backups/project").glob("*.zip"))[-1]
	stp.consolidate_backups(str(latest_backup), "full.zip")

.. image:: https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/assets/backup_module.svg
  :alt: Terminal output of the example, with two backups and their consolidation
"""

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
from .cli import (
	backup_cli as backup_cli,
)
from .consolidate import (
	build_file_registry as build_file_registry,
	check_entry as check_entry,
	consolidate_backups as consolidate_backups,
	copy_entry as copy_entry,
	list_backups_up_to as list_backups_up_to,
)
from .create import (
	add_file_to_zip as add_file_to_zip,
	add_folder_to_zip as add_folder_to_zip,
	create_delta_backup as create_delta_backup,
	list_changed_files as list_changed_files,
	list_deleted_files as list_deleted_files,
	next_backup_path as next_backup_path,
	refuse_backups_of_another_source as refuse_backups_of_another_source,
	remove_interrupted_backups as remove_interrupted_backups,
	write_backup as write_backup,
)
from .hash import (
	extract_hash_from_zipinfo as extract_hash_from_zipinfo,
	get_file_hash as get_file_hash,
)
from .limiter import (
	limit_backups as limit_backups,
)
from .retrieve import (
	BACKUP_NAME as BACKUP_NAME,
	DELETED_FILES as DELETED_FILES,
	MERGED_PREFIX as MERGED_PREFIX,
	backup_date as backup_date,
	get_all_previous_backups as get_all_previous_backups,
	is_file_in_any_previous_backup as is_file_in_any_previous_backup,
	list_backups as list_backups,
	may_be_current as may_be_current,
	read_backup_hashes as read_backup_hashes,
	read_deleted_files as read_deleted_files,
	recorded_source as recorded_source,
)
from .source import (
	SourceFile as SourceFile,
	SourceScanner as SourceScanner,
)

if __name__ == "__main__":
	backup_cli()


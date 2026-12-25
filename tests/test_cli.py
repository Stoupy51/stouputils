""" What the stouputils command answers when it cannot do what it was asked. """
# Imports
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest


# Functions
def run(folder: Path, *arguments: str, **environment: str) -> subprocess.CompletedProcess[str]:
	return subprocess.run(
		[sys.executable, "-m", "stouputils", *arguments], cwd=folder, env={**os.environ, "PYTHONUTF8": "1", **environment},
		capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, check=False,
	)


@pytest.mark.parametrize("command", [
	"backup delta missing backups",
	"backup consolidate missing.zip out.zip",
	"backup limit 0 .",
	"archive make missing out.zip",
	"archive make file.txt out.zip",
	"archive make folder missing/out.zip",
	"archive repair missing.zip",
	"archive repair file.txt",
	"changelog tag v9.9.9",
	"redirect file.txt elsewhere --symlink",
	"redirect folder folder/inside --symlink",
	"check missing.py",
	"all_doctests missing",
	"--version no-such-package",
	"build --no-such-option",
	"no_such_command",
])
def test_a_command_that_fails_says_so_and_leaves_everything_as_it_was(tmp_path: Path, command: str) -> None:
	(tmp_path / "folder").mkdir()
	(tmp_path / "folder/kept.txt").write_text("kept")
	(tmp_path / "file.txt").write_text("not a zip")
	result = run(tmp_path, *command.split())
	assert result.returncode != 0
	assert "Successfully" not in result.stdout
	assert sorted(path.name for path in tmp_path.rglob("*") if path.is_file()) == ["file.txt", "kept.txt"]


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS refuses to write such a name")
def test_a_file_with_an_invalid_name_does_not_stop_a_backup(tmp_path: Path) -> None:
	""" A Latin-1 name found on Linux, which neither a zip nor a terminal can show. """
	(tmp_path / "server").mkdir()
	for name in ("a", "caf\udce9", "z"):
		(tmp_path / "server" / name).write_text("content")
	assert run(tmp_path, "backup", "delta", "server", "backups").returncode == 0
	with zipfile.ZipFile(next((tmp_path / "backups/server").iterdir())) as backup:
		assert backup.namelist() == ["server/", "server/a", "server/z"]


def test_a_module_that_does_not_parse_fails_the_doctests(tmp_path: Path) -> None:
	""" Unless it is in a hidden folder, such as a virtual environment. """
	(tmp_path / "package/.venv").mkdir(parents=True)
	(tmp_path / "package/.venv/template.py").write_text("def f(:\n")
	(tmp_path / "package/good.py").write_text('""" Sum.\n\n>>> 1 + 1\n2\n"""\n')
	assert run(tmp_path, "all_doctests", "package").returncode == 0
	(tmp_path / "package/broken.py").write_text("def f(:\n")
	assert run(tmp_path, "all_doctests", "package").returncode != 0


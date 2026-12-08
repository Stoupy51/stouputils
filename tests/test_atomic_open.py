""" What atomic_open and json_dump(atomic=True) leave on disk when the writer dies, and what they keep of the file they replace. """
# Imports
import os
import subprocess
import sys
from pathlib import Path

import pytest

import stouputils as stp


# Functions
def test_a_writer_killed_mid_write_leaves_the_previous_file_whole(tmp_path: Path) -> None:
	""" The writer's process ends without unwinding, as a killed one does, after half of the new content is flushed. """
	state: Path = tmp_path / "state.json"
	stp.json_dump({"conversations": ["first"]}, state, atomic=True)
	writer: str = (
		"import os, sys, stouputils as stp\n"
		"with stp.atomic_open(sys.argv[1]) as f:\n"
		"    f.write('{\"conversations\": [\"fir')\n"
		"    f.flush()\n"
		"    os._exit(1)\n"
	)
	subprocess.run([sys.executable, "-c", writer, str(state)], check=False)
	assert stp.json_load(state) == {"conversations": ["first"]}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows files have no permission bits beyond read-only")
def test_the_new_file_keeps_the_permissions_of_the_one_it_replaces(tmp_path: Path) -> None:
	secret: Path = tmp_path / "token.json"
	stp.json_dump({"token": "old"}, secret)
	secret.chmod(0o600)
	stp.json_dump({"token": "new"}, secret, atomic=True)
	assert secret.stat().st_mode & 0o777 == 0o600
	assert os.listdir(tmp_path) == ["token.json"]


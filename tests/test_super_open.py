""" What super_open() leaves on disk when it writes a file atomically, and what it keeps of the file it replaces. """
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
	stp.json_dump({"conversations": ["first"]}, state)
	writer: str = (
		"import os, sys, stouputils as stp\n"
		"with stp.super_open(sys.argv[1], 'w') as f:\n"
		"    f.write('{\"conversations\": [\"fir')\n"
		"    f.flush()\n"
		"    os._exit(1)\n"
	)
	subprocess.run([sys.executable, "-c", writer, str(state)], check=False)
	assert stp.json_load(state) == {"conversations": ["first"]}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot limit the size of a file")
def test_a_write_that_only_fails_as_the_file_closes_keeps_the_previous_one(tmp_path: Path) -> None:
	""" As on a full disk, where the content still in memory finds no room. """
	(tmp_path / "state.txt").write_text("previous")
	writer: str = (
		"import resource, signal, stouputils as stp\n"
		"signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n"
		"resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))\n"
		"with stp.super_open('state.txt', 'w') as f:\n"
		"    f.write('x' * 6000)\n"
	)
	subprocess.run([sys.executable, "-c", writer], cwd=tmp_path, capture_output=True, check=False)
	assert (tmp_path / "state.txt").read_text() == "previous"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows files have no permission bits beyond read-only")
def test_the_new_file_keeps_the_permissions_of_the_one_it_replaces(tmp_path: Path) -> None:
	secret: Path = tmp_path / "token.json"
	stp.json_dump({"token": "old"}, secret)
	secret.chmod(0o600)
	stp.json_dump({"token": "new"}, secret)
	assert secret.stat().st_mode & 0o777 == 0o600
	assert os.listdir(tmp_path) == ["token.json"]


def test_a_symlink_keeps_pointing_to_the_file_it_writes(tmp_path: Path) -> None:
	target: Path = tmp_path / "real.json"
	link: Path = tmp_path / "link.json"
	stp.json_dump({"version": 1}, target)
	try:
		link.symlink_to(target)
	except OSError:
		pytest.skip("this account may not create symlinks")
	stp.json_dump({"version": 2}, link)
	assert link.is_symlink()
	assert stp.json_load(target) == {"version": 2}


def test_a_hard_linked_file_is_written_in_place_so_that_every_name_sees_it(tmp_path: Path) -> None:
	""" A rename would give one name the new content and leave the other names the old one. """
	first: Path = tmp_path / "first.json"
	stp.json_dump({"version": 1}, first)
	os.link(first, tmp_path / "second.json")
	stp.json_dump({"version": 2}, first)
	assert stp.json_load(tmp_path / "second.json") == {"version": 2}


def test_a_file_another_handle_holds_open_still_gets_the_new_content(tmp_path: Path) -> None:
	""" Windows refuses to rename over a file open elsewhere without delete sharing, as Python opens files. """
	state: Path = tmp_path / "state.json"
	stp.json_dump({"version": 1}, state)
	with open(state, encoding="utf-8"):
		stp.json_dump({"version": 2}, state)
	assert stp.json_load(state) == {"version": 2}
	assert os.listdir(tmp_path) == ["state.json"]


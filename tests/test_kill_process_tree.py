""" What kill_process_tree stops when given a pid: the whole tree, a process that ignores the request to terminate included. """
# Imports
import subprocess
import sys
import time

import psutil
import pytest

import stouputils as stp


# Functions
def test_a_grandchild_is_stopped_with_its_parent() -> None:
	""" The parent dies at the first signal, so the tree must be listed before it is stopped, or the grandchild is never found. """
	parent: str = (
		"import subprocess, sys, time\n"
		"grandchild = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
		"print(grandchild.pid, flush=True)\n"
		"time.sleep(60)\n"
	)
	with subprocess.Popen([sys.executable, "-c", parent], stdout=subprocess.PIPE, text=True) as child:
		assert child.stdout is not None
		grandchild: psutil.Process = psutil.Process(int(child.stdout.readline()))
		stp.kill_process_tree(child.pid)
		child.wait(timeout=10)
	grandchild.wait(timeout=10)
	assert not grandchild.is_running()


@pytest.mark.skipif(sys.platform == "win32", reason="Terminating a process on Windows already kills it")
def test_a_process_that_ignores_terminate_is_killed_after_the_timeout() -> None:
	stubborn: str = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint(flush=True)\ntime.sleep(60)\n"
	with subprocess.Popen([sys.executable, "-c", stubborn], stdout=subprocess.PIPE, text=True) as child:
		assert child.stdout is not None
		child.stdout.readline()
		start: float = time.monotonic()
		stp.kill_process_tree(child.pid, timeout=0.5)
		assert child.wait(timeout=10) is not None
	assert time.monotonic() - start < 5


""" Functions run in other processes: what comes back, when it is given up, and what it costs the computer. """
# Imports
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

import stouputils as stp
from stouputils.mlflow import ProcessMetricsMonitor


# Functions
def unpicklable() -> threading.Lock:
	return threading.Lock()


def slow() -> None:
	time.sleep(60)


def niceness(_: int) -> int:
	return int(psutil.Process().nice())


def say(number: int) -> None:
	print(f"line {number}")
	print("unfinished", end="")


@pytest.mark.parametrize("desc", ["", "With a progress bar"])
def test_what_the_workers_print_reaches_the_parent_whole(capsys: pytest.CaptureFixture[str], desc: str) -> None:
	stp.multiprocessing(say, range(12), max_workers=3, desc=desc)
	shown: str = capsys.readouterr().out
	assert [shown.count(f"line {number}\n") for number in range(12)] == [1] * 12
	assert shown.count("unfinished") == 12


def test_the_bar_takes_the_total_of_the_caller() -> None:
	assert stp.multiprocessing(abs, [1, -2], desc="Processes", total=2, max_workers=2) == [1, 2]
	assert stp.multithreading(abs, [1, -2], desc="Threads", total=2, max_workers=2) == [1, 2]


def test_a_result_that_cannot_be_sent_back_says_so() -> None:
	with pytest.raises(TypeError, match="cannot pickle"):
		stp.run_in_subprocess(unpicklable)


def test_a_subprocess_is_given_up_when_its_time_is_out() -> None:
	""" Whether it is stopped as it starts, or once it runs. """
	for timeout in (0.1, 3):
		begin: float = time.monotonic()
		with pytest.raises(TimeoutError):
			stp.run_in_subprocess(slow, timeout=timeout)
		assert time.monotonic() - begin < timeout + 1.8


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has priority classes instead")
def test_a_worker_keeps_its_priority_from_task_to_task() -> None:
	lower: int = min(niceness(0) + 5, 19)
	assert stp.multiprocessing(niceness, range(6), max_workers=2, nice=lower) == [lower] * 6


@pytest.mark.skipif(sys.platform != "win32", reason="Linux adds them to the count of the parent")
def test_the_bytes_written_by_an_ended_child_still_count(tmp_path: Path) -> None:
	monitor = ProcessMetricsMonitor()
	before: float = monitor.collect_once()["io_write_megabytes"]
	write_then_wait: str = "import sys; open(sys.argv[1], 'wb').write(bytes(20_000_000)); print(flush=True); input()"
	command: list[str] = [sys.executable, "-c", write_then_wait, str(tmp_path / "file")]
	with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
		assert child.stdout
		child.stdout.readline()
		assert monitor.collect_once()["io_write_megabytes"] > before + 15
		child.communicate(b"\n")
	assert monitor.collect_once()["io_write_megabytes"] > before + 15


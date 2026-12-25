""" What the package reads of the computer it runs on, and the alarms it sets there. """
# Imports
import os
import subprocess
import sys
import time

import pytest

import stouputils as stp


# Functions
@pytest.mark.parametrize(("value", "threads"), [("4,2", "4"), ("", str(stp.CPU_COUNT))])
def test_the_openmp_variable_may_be_a_list_or_empty(value: str, threads: str) -> None:
	command: list[str] = [sys.executable, "-c", "import stouputils; print(stouputils.CPU_COUNT)"]
	environment: dict[str, str] = {**os.environ, "MKL_NUM_THREADS": "", "OMP_NUM_THREADS": value}
	assert subprocess.run(command, env=environment, capture_output=True, text=True, check=True).stdout.strip() == threads


@pytest.mark.skipif(sys.platform != "linux", reason="Only Linux tells the cores a process is bound to")
def test_a_process_bound_to_one_core_counts_one() -> None:
	command: list[str] = ["taskset", "-c", "0", sys.executable, "-c", "import stouputils; print(stouputils.cpu_limit() <= 1)"]
	assert subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip() == "True"


@pytest.mark.skipif(sys.platform == "win32", reason="Alarms exist on Unix only")
def test_a_timeout_holds_when_another_one_ends_inside_it() -> None:
	@stp.timeout(seconds=0.2)
	def inner() -> None: ...

	@stp.timeout(seconds=0.5, message="outer")
	def outer() -> None:
		inner()
		time.sleep(5)
	with pytest.raises(TimeoutError, match="outer"):
		outer()


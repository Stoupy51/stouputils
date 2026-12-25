""" What messages show, on a terminal, in several files at once, and under a log. """
# Imports
import os
import subprocess
import sys
import time
from io import StringIO
from pathlib import Path

import pytest

import stouputils as stp


# Classes
class Terminal(StringIO):
	def isatty(self) -> bool:
		return True


# Functions
def test_a_message_is_written_above_the_bar_of_a_work_going_on(monkeypatch: pytest.MonkeyPatch) -> None:
	terminal = Terminal()
	for name in ("stdout", "stderr"):
		monkeypatch.setattr(sys, name, terminal)
	with stp.bytes_progress(2048, "Saving") as bar:
		time.sleep(0.11)
		bar.update(1024)
		stp.info("hello")
		drawn: str = terminal.getvalue()
	assert "50%" in drawn
	assert "ends at" in drawn
	assert stp.remove_ansi(stp.LineState().feed(terminal.getvalue())).endswith("] hello \n")


def test_a_repeated_message_goes_back_over_all_its_lines() -> None:
	output = StringIO()
	for _ in range(2):
		stp.info("one\ntwo", prefix="\n", file=output)
	assert output.getvalue().count(stp.LINE_UP) == 3
	assert "(x2) one\ntwo" in output.getvalue()


def test_a_value_that_changed_is_a_new_message() -> None:
	output, values = StringIO(), [1]
	for _ in range(2):
		stp.info(values, file=output)
		values.append(2)
	for value in (1, True):
		stp.info(value, file=output)
	assert "(x2)" not in output.getvalue()


def test_a_message_is_the_same_in_every_file() -> None:
	files: list[StringIO] = [StringIO(), StringIO()]
	stp.info("hello", file=[*files])
	assert files[0].getvalue() == files[1].getvalue()


def test_a_table_is_described_without_its_content() -> None:
	pandas = pytest.importorskip("pandas")
	assert "bound method" not in "".join(stp.value_metadata(pandas.DataFrame({"a": range(3)})))


def test_a_deprecation_with_a_traceback_shows_the_caller(capsys: pytest.CaptureFixture[str]) -> None:
	@stp.deprecated(error_log=stp.LogLevels.WARNING_TRACEBACK)
	def old() -> None: ...
	old()
	assert "test_a_deprecation_with_a_traceback_shows_the_caller" in capsys.readouterr().err


def test_coloring_leaves_the_colors_already_there() -> None:
	assert stp.remove_colors(stp.format_colored("\x1b[92mok\x1b[0m in 42 ms")) == "ok in 42 ms"


def test_a_muffled_failure_that_is_only_logged_shows_its_message() -> None:
	""" In a program of its own, since pytest configures logging in this one. """
	script: str = """
import logging, stouputils as stp
with stp.Muffle(replay_on_error=True, error_log_level=logging.ERROR):
	print("context")
	logging.getLogger("library").error("failure")
"""
	result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
	assert (result.stdout.strip(), result.stderr.strip()) == ("context", "failure")


def test_bytes_go_to_the_standard_output_under_a_log(tmp_path: Path) -> None:
	script: str = "import sys, stouputils as stp\nwith stp.LogToFile('run.log'):\n\tsys.stdout.buffer.write(b'bytes')"
	assert subprocess.run([sys.executable, "-c", script], cwd=tmp_path, capture_output=True, check=True).stdout == b"bytes"


@pytest.mark.parametrize(("encoding", "shown"), [("utf-8", "été █"), ("cp1252", "été #")])
def test_a_redirected_output_and_its_log_keep_their_accents(tmp_path: Path, encoding: str, shown: str) -> None:
	script: str = "import stouputils as stp\nwith stp.LogToFile('run.log'):\n\tprint('\\xe9t\\xe9 \\u2588')"
	environment: dict[str, str] = {**os.environ, "PYTHONIOENCODING": encoding}
	result = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env=environment, capture_output=True, check=True)
	assert result.stdout.decode(encoding).strip() == shown
	assert (tmp_path / "run.log").read_text(encoding="utf-8").strip() == "été █"


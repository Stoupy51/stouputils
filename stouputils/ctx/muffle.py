
# Imports
from __future__ import annotations

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

import io
import logging
import os
import sys
from collections.abc import Sequence
from typing import IO, Any, Self

from .common import AbstractBothContextManager


# Logging handler used to detect error-level records while muffling
class ErrorLevelDetector(logging.Handler):
	""" Logging handler that remembers whether a record at/above a level was emitted.

	Used by :py:class:`Muffle` to decide whether captured output should be replayed,
	since some libraries log their failures instead of raising.
	"""
	def __init__(self, error_level: int) -> None:
		super().__init__()
		self.error_level: int = error_level
		""" Level from which a record counts as an error """
		self.triggered: bool = False
		""" Whether a record at/above the configured level has been seen """

	def emit(self, record: logging.LogRecord) -> None:
		self.triggered = self.triggered or record.levelno >= self.error_level

		handlers: list[logging.Handler] = []
		logger: logging.Logger | None = logging.getLogger(record.name)
		while logger is not None:
			handlers += logger.handlers
			logger = logger.parent if logger.propagate else None

		# Logging prints by itself a warning that has no handler, which the presence of this one prevents
		printer: logging.Handler | None = logging.lastResort
		if printer is not None and record.levelno >= printer.level and all(handler is self for handler in handlers):
			printer.handle(record)


# Context manager to temporarily silence output
class Muffle(AbstractBothContextManager["Muffle"]):
	""" Context manager that temporarily silences output.
	(No thread-safety guaranteed)

	Alternative to :py:deco:`~stouputils.decorators.silencing.silent`

	By default the output is sent to devnull and lost. When ``replay_on_error`` is enabled,
	the output is captured in memory instead and only written back to the original stream if
	an error occurs inside the block. An "error" is either an exception propagating out of the block,
	or - when ``error_log_level`` is set - any logging record at/above that level emitted
	by the watched loggers (handy for libraries that log their failures instead of raising).

	Args:
		mute_stderr:     Whether to mute stderr as well as stdout
		replay_on_error: Capture output in memory and replay it if an error occurs
		error_log_level: Also treat log records at/above this level as an error (e.g. ``logging.ERROR``)
		watch_loggers:   Names of the loggers to watch for ``error_log_level`` (default: root logger only)
	>>> with Muffle():
	...     print("This will not be printed")

	>>> # Replays the captured output because an exception escapes the block
	>>> try:
	...     with Muffle(replay_on_error=True):
	...         print("Context that explains the failure below")
	...         raise ValueError("boom")
	... except ValueError:
	...     pass
	Context that explains the failure below

	>>> # Stays silent because nothing went wrong
	>>> import logging
	>>> with Muffle(replay_on_error=True, error_log_level=logging.ERROR):
	...     print("This will not be printed")
	"""
	def __init__(
		self,
		*,
		mute_stderr: bool = False,
		replay_on_error: bool = False,
		error_log_level: int | None = None,
		watch_loggers: Sequence[str] | None = None,
	) -> None:
		self.mute_stderr: bool = mute_stderr
		""" Attribute remembering if stderr should be muted """
		self.replay_on_error: bool = replay_on_error
		""" Attribute remembering if captured output should be replayed on error """
		self.error_log_level: int | None = error_log_level
		""" Attribute remembering the logging level that counts as an error (if any) """
		self.watch_loggers: Sequence[str] | None = watch_loggers
		""" Attribute remembering which loggers to watch for error records """
		self.original_stdout: IO[Any]
		""" Attribute remembering original stdout """
		self.original_stderr: IO[Any]
		""" Attribute remembering original stderr """
		self._buffer: io.StringIO | None = None
		""" In-memory buffer holding captured output when replay_on_error is enabled """
		self._devnull: IO[Any] | None = None
		""" Sink swallowing the output when replay_on_error is disabled, closed on exit """
		self._detector: ErrorLevelDetector | None = None
		""" Logging handler watching for error-level records """
		self._watched: list[logging.Logger] = []
		""" Loggers the detector is currently attached to """

	def __enter__(self) -> Self:
		""" Enter context manager which redirects stdout (and optionally stderr) to a sink """
		self.original_stdout = sys.stdout

		# Pick the sink: an in-memory buffer (to allow replay) or devnull (output is lost)
		if self.replay_on_error:
			self._buffer = io.StringIO()
			sys.stdout = self._buffer
			if self.mute_stderr:
				self.original_stderr = sys.stderr
				sys.stderr = self._buffer   # Shared buffer so stdout/stderr ordering is preserved

			# Optionally watch loggers so output is also replayed when a failure is only logged
			if self.error_log_level is not None:
				self.attach_detector(self.error_log_level)
		else:
			self._devnull = open(os.devnull, "w", encoding="utf-8")
			sys.stdout = self._devnull
			if self.mute_stderr:
				self.original_stderr = sys.stderr
				sys.stderr = self._devnull

		# Return self
		return self

	def __exit__(self, exc_type: type[BaseException]|None, exc_val: BaseException|None, exc_tb: Any|None) -> None:
		""" Exit context manager which restores original streams (and replays output on error) """
		had_log_error: bool = self.detach_detector()
		captured: str = self._buffer.getvalue() if self._buffer is not None else ""
		sys.stdout = self.original_stdout
		if self.mute_stderr:
			sys.stderr = self.original_stderr
		for sink in (self._buffer, self._devnull):
			if sink is not None:
				sink.close()
		self._buffer, self._devnull = None, None

		# Replay only when something went wrong (exception propagating or error logged)
		if (exc_type is not None or had_log_error) and captured:
			self.write_safely(self.original_stdout, captured)

	def attach_detector(self, level: int) -> None:
		""" Watch the loggers for records at ``level`` or above, so a failure that is only logged also replays the output. """
		self._detector = ErrorLevelDetector(level)
		names: list[str] = list(self.watch_loggers) if self.watch_loggers is not None else [""]
		self._watched = [logging.getLogger(name) for name in names]
		for logger in self._watched:
			logger.addHandler(self._detector)

	def detach_detector(self) -> bool:
		""" Stop watching the loggers.

		Returns:
			Whether a record at the watched level was logged meanwhile.
		"""
		triggered: bool = self._detector is not None and self._detector.triggered
		if self._detector is not None:
			for logger in self._watched:
				logger.removeHandler(self._detector)
		self._watched = []
		self._detector = None
		return triggered

	@staticmethod
	def write_safely(stream: IO[Any], text: str) -> None:
		""" Write text to a stream, replacing characters the stream's encoding cannot represent.

		Captured output may contain unicode (e.g. Rich panels) that a narrow console encoding
		(such as cp1252 on Windows) cannot encode, which would otherwise raise UnicodeEncodeError.
		"""
		encoding: str = getattr(stream, "encoding", None) or "utf-8"
		stream.write(text.encode(encoding, errors="replace").decode(encoding, errors="replace"))
		stream.flush()

	async def __aenter__(self) -> Self:
		""" Enter async context manager which redirects stdout and stderr to devnull """
		return self.__enter__()

	async def __aexit__(self, exc_type: type[BaseException]|None, exc_val: BaseException|None, exc_tb: Any|None) -> None:
		""" Exit async context manager which restores original stdout and stderr """
		self.__exit__(exc_type, exc_val, exc_tb)


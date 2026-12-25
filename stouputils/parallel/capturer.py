
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import os
from contextlib import suppress
from typing import IO, Any

from ..io.utils import safe_close

# Constants
END_OF_OUTPUT: bytes = b"\0end of output\0"
""" Message that stops the listener, after everything sent before it. """


# Classes
class PipeWriter:
	""" A line-buffered writer sending each finished line, and whatever a flush finds, to a multiprocessing Connection.

	print() writes a text and its newline apart, so sending each write would let workers sharing a pipe cut into each other's lines.
	"""
	def __init__(self, conn: Any, encoding: str, errors: str):
		self.conn: Any = conn
		self.encoding: str = encoding
		self.errors: str = errors
		self.pending: str = ""
		""" Text written since the last newline, sent once its line ends or on flush """

	def write(self, data: str) -> int:
		finished, newline, self.pending = (self.pending + data).rpartition("\n")
		if newline:
			self.send(finished + newline)
		return len(data)

	def flush(self) -> None:
		if self.pending:
			self.send(self.pending)
			self.pending = ""

	def send(self, text: str) -> None:
		self.conn.send_bytes(text.encode(self.encoding, errors=self.errors))

	def isatty(self) -> bool:
		return False


class CaptureOutput:
	""" Utility to capture stdout/stderr from a subprocess and relay it to the parent's stdout.

	The class creates an os.pipe(), marks fds as inheritable (for spawn method),
	provides methods to start a listener thread that reads from the pipe and writes
	to the main process's sys.stdout/sys.stderr, and to close/join the listener.

	>>> capturer = CaptureOutput(encoding="utf-8", errors="replace")

	>>> pass # send capturer object to subprocess
	>>> capturer.redirect()  # Redirects sys.stdout/sys.stderr to the pipe

	>>> pass # in parent process:
	>>> #capturer.parent_close_write()  # Close parent's write end
	>>> capturer.start_listener()      # Start listener thread to read from pipe
	>>> ...                            # do other work
	>>> capturer.join_listener(timeout=0.1)       # Wait for listener to finish (on EOF)
	"""
	def __init__(self, encoding: str = "utf-8", errors: str = "replace"):
		import multiprocessing as mp
		import threading
		self.encoding: str = encoding
		self.errors: str = errors
		self.read_conn: Any = None
		self.write_conn: Any = None
		self.read_conn, self.write_conn = mp.Pipe(duplex=False)
		self.read_fd = self.read_conn.fileno()
		self.write_fd = self.write_conn.fileno()
		# Internal state for the listener thread and reader handle
		self._thread: threading.Thread | None = None
		self._reader_file: IO[Any] | None = None
		# Sentinel string that will terminate the listener when seen in the stream
		with suppress(Exception):
			os.set_inheritable(self.read_fd, True)
			os.set_inheritable(self.write_fd, True)

	def __repr__(self) -> str:
		return f"<CaptureOutput read_fd={self.read_fd} write_fd={self.write_fd}>"

	# Pickle support: exclude unpicklable attributes
	def __getstate__(self) -> dict[str, Any]:
		state = self.__dict__.copy()
		state["_thread"] = None
		return state

	def redirect(self) -> None:
		""" Redirect sys.stdout and sys.stderr to the pipe's write end. """
		import sys
		writer = PipeWriter(self.write_conn, self.encoding, self.errors)
		sys.stdout = writer
		sys.stderr = writer

	def parent_close_write(self) -> None:
		""" Close the parent's copy of the write end; the child's copy remains. """
		safe_close(self.write_conn)
		self.write_fd = -1  # Prevent accidental reuse

	def child_close(self) -> None:
		""" Close the child's copy of the write end; the parent's copy remains. """
		import sys
		sys.stdout = sys.__stdout__
		sys.stderr = sys.__stderr__
		self.parent_close_write()

	def start_listener(self) -> None:
		""" Start a daemon thread that forwards data from the pipe to sys.stdout/sys.stderr. """
		import sys
		if self._thread is not None:
			return

		# Handler function for reading from the pipe
		buffer: str = ""
		def _handle_buffer() -> None:
			nonlocal buffer
			if buffer:
				with suppress(Exception):
					sys.stdout.write(buffer)
					sys.stdout.flush()
				buffer = ""

		# Thread target function
		def _reader() -> None:
			nonlocal buffer
			try:
				while True:
					# Read the next message from the pipe. Use recv_bytes() without a maxlength
					# so we don't error when a single message is larger than our chunk size.
					try:
						data: bytes = self.read_conn.recv_bytes()
					except (EOFError, OSError, BrokenPipeError):
						data = END_OF_OUTPUT
					if data == END_OF_OUTPUT:
						_handle_buffer()
						break

					# Decode bytes to text & append to buffer
					try:
						chunk: str = data.decode(self.encoding, errors=self.errors)
					except (UnicodeDecodeError, LookupError):
						chunk = data.decode(self.encoding, errors="replace")
					buffer += chunk
					_handle_buffer()
			finally:
				safe_close(self.read_conn)
				self.read_fd = -1
				self._thread = None     # Mark thread as stopped so callers don't block unnecessarily

		# Start the listener thread
		import threading
		self._thread = threading.Thread(target=_reader, daemon=True)
		self._thread.start()

	def join_listener(self, timeout: float | None = None) -> None:
		""" Wait for the listener thread to write what it received so far, once the processes writing to it are done.

		It is told where to stop, since a process killed as it started may leave the pipe open for good on Windows.
		"""
		listener = self._thread
		if listener is None:
			safe_close(self.read_conn)
			self.read_fd = -1
			return
		with suppress(OSError):
			self.write_conn.send_bytes(END_OF_OUTPUT)
		self.parent_close_write()
		listener.join(timeout)


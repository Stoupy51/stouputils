
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from ..typing import JsonDict
from .capturer import CaptureOutput
from .common import resolve_process_title

if TYPE_CHECKING:
	from multiprocessing import Process, Queue


class RemoteSubprocessError(RuntimeError):
	""" Raised in the parent when the child raised an exception - contains the child's formatted traceback. """
	def __init__(self, exc_type: str, exc_repr: str, traceback_str: str):
		msg = f"Exception in subprocess ({exc_type}): {exc_repr}\n\nRemote traceback:\n{traceback_str}"
		super().__init__(msg)
		self.remote_type = exc_type
		self.remote_repr = exc_repr
		self.remote_traceback = traceback_str


def run_in_subprocess[R](
	func: Callable[..., R],
	*args: Any,
	timeout: float | None = None,
	no_join: bool = False,
	capture_output: bool = True,
	process_title: str | None = None,
	**kwargs: Any
) -> R:
	""" Execute a function in a subprocess with positional and keyword arguments.

	This is useful when you need to run a function in isolation to avoid memory leaks,
	resource conflicts, or to ensure a clean execution environment. The subprocess will be created,
	run the function with the provided arguments, and return the result.

	Args:
		func:           The function to execute in a subprocess.
			(SHOULD BE A TOP-LEVEL FUNCTION TO BE PICKLABLE)
		*args:          Positional arguments to pass to the function.
		timeout:        Maximum time in seconds to wait for the subprocess.
			If None, wait indefinitely. If the subprocess exceeds this time, it will be terminated.
		no_join:        If True, do not wait for the subprocess to finish (fire-and-forget) and return the Process object.
		capture_output: If True, capture the subprocess' stdout/stderr and relay it
			in real time to the parent's stdout. This enables seeing print() output
			from the subprocess in the main process.
		process_title:  If provided, sets the process title visible in process lists.
			If it starts with '+++', this prefix is replaced by the current process title.
		**kwargs:       Keyword arguments to pass to the function.
	Returns:
		The return value of the function.

	Raises:
		Exception:                       The child's own exception, when it survives a pickle round trip.
			It is chained from a :py:exc:`RemoteSubprocessError` holding the child's formatted traceback.
		:py:exc:`RemoteSubprocessError`: If the child raised an exception that cannot be pickled back.
		:py:exc:`RuntimeError`: If the subprocess exits with a non-zero exit code or did not return a result.
		:py:exc:`TimeoutError`: If the subprocess exceeds the specified timeout.

	.. code-block:: python

		import stouputils as stp

		def train(epochs: int, learning_rate: float = 0.1) -> str:
			# Printed by the child, shown here
			stp.info(f"Training for {epochs} epochs at lr={learning_rate}")
			return "model.pt"

		def crash() -> None:
			raise ValueError("CUDA out of memory")

		# Needed because the new process imports this file again
		if __name__ == "__main__":
			# Run train(3, learning_rate=0.01) in a fresh process and get its result back
			stp.info("Saved", stp.run_in_subprocess(train, 3, learning_rate=0.01))

			# An error in the child is raised again here, as the same exception
			try:
				stp.run_in_subprocess(crash)
			except ValueError as error:
				stp.warning("The child failed:", error)

	.. image:: https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/assets/run_in_subprocess.svg
		:alt: Terminal output of the example, the child's log line then its error caught in the parent
	"""
	import multiprocessing as mp
	from multiprocessing import Queue

	# Create a queue to get the result from the subprocess (only if we need to wait)
	result_queue: Queue[JsonDict] | None = None if no_join else Queue()

	# Optionally setup output capture pipe and listener
	capturer: CaptureOutput | None = None
	if capture_output:
		capturer = CaptureOutput()

	# Create and start the subprocess using the module-level wrapper
	process: mp.Process = mp.Process(
		target=_subprocess_wrapper,
		args=(result_queue, func, args, kwargs),
		kwargs={"capturer": capturer, "process_title": resolve_process_title(process_title)}
	)
	process.start()

	if capturer is not None:
		capturer.start_listener()

	# Detach process if no_join (fire-and-forget)
	if result_queue is None:
		# If capturing, leave listener running in background (daemon) until the child closes its end of the pipe, then the only one
		if capturer is not None:
			capturer.parent_close_write()
		return process  # pyright: ignore[reportReturnType]

	try:
		return unpack_payload(wait_for_payload(result_queue, process, timeout))

	# Finally, clean up queue resources and drain/join the listener
	finally:
		with suppress(Exception):
			result_queue.cancel_join_thread()
			result_queue.close()
		if capturer is not None:
			capturer.join_listener(timeout=5.0)


def wait_for_payload(result_queue: "Queue[JsonDict]", process: "Process", timeout: float | None) -> JsonDict:
	""" The payload a child puts on its queue, the child being stopped afterwards whatever happened.

	The queue is polled every 0.1 seconds, so a KeyboardInterrupt in the parent lands quickly.

	Raises:
		TimeoutError: If no payload came within ``timeout`` seconds.
		RuntimeError: If the child died without sending one.
	"""
	import pickle
	import queue
	start_time: float = time.time()
	payload: JsonDict | None = None
	try:
		while payload is None:
			ended: bool = not process.is_alive()
			try:
				payload = result_queue.get(timeout=0.1)
			except queue.Empty as e:
				if timeout is not None and (time.time() - start_time) >= timeout:
					kill_process_tree(process)
					raise TimeoutError(f"Subprocess exceeded timeout of {timeout} seconds and was terminated") from e
				if ended:
					process.join()
					raise RuntimeError(f"Subprocess terminated unexpectedly with exit code {process.exitcode}") from e

		# Read while the child is there, which a tensor in shared memory needs
		if payload["ok"]:
			payload["result"] = pickle.loads(payload["result"])
		return payload
	finally:
		# A short grace period lets the child run its atexit handlers, which unlink the semaphores kill_process_tree() would leak
		if process.is_alive():
			process.join(timeout=2.0)
		kill_process_tree(process)


def unpack_payload(payload: JsonDict) -> Any:
	""" The value a child returned, or its exception raised again.

	The child's own exception is raised when it survived pickling, chained to a :py:exc:`RemoteSubprocessError` holding its traceback.
	"""
	if payload.pop("ok", False) is not False:
		return payload["result"]
	import pickle
	pickled: bytes | None = payload.pop("exception", None)
	remote = RemoteSubprocessError(**payload)
	if pickled is None:
		raise remote
	raise pickle.loads(pickled) from remote


def kill_process_tree(process: "Process | int", timeout: float = 3.0) -> None:
	""" Stop a process and every process it started, terminating them first and killing whatever outlives ``timeout`` seconds.

	The whole tree is listed before anything is stopped, so a child is stopped even when its parent exits first.
	It blocks until the tree is gone: from an asyncio loop, call it through :py:func:`asyncio.to_thread`.

	Args:
		process: A :py:class:`multiprocessing.Process`, joined once stopped,
			or the pid of any process, such as :py:attr:`subprocess.Popen.pid`
		timeout: Seconds each process is given to exit once terminated, before it is killed

	>>> import subprocess
	>>> child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
	>>> kill_process_tree(child.pid)
	>>> child.wait(timeout=5) is not None
	True
	"""
	if not isinstance(process, int):
		if process.is_alive() and process.pid is not None:
			kill_process_tree(process.pid, timeout)
			process.join()
		return

	import psutil
	try:
		parent = psutil.Process(process)
		tree: list[psutil.Process] = [parent, *parent.children(recursive=True)]
	except psutil.NoSuchProcess:
		return

	for each in tree:
		with suppress(psutil.NoSuchProcess):
			each.terminate()
	_, alive = psutil.wait_procs(tree, timeout=timeout)

	for each in alive:
		with suppress(psutil.NoSuchProcess):
			each.kill()
	psutil.wait_procs(alive, timeout=timeout)


# "Private" function for subprocess wrapper (must be at module level for pickling on Windows)
def _subprocess_wrapper[R](
	result_queue: Any | None,
	func: Callable[..., R],
	args: tuple[Any, ...],
	kwargs: dict[str, Any],
	capturer: CaptureOutput | None = None,
	process_title: str | None = None
) -> None:
	""" Wrapper function to execute the target function and store the result in the queue.

	Must be at module level to be pickable on Windows (spawn context).

	Args:
		result_queue:  Queue to store the result or exception (None if detached).
		func:          The target function to execute.
		args:          Positional arguments for the function.
		kwargs:        Keyword arguments for the function.
		capturer:      Optional CaptureOutput instance for stdout capture.
		process_title: Optional process title to set.
	"""
	try:
		# Set process title if provided
		if process_title is not None:
			import setproctitle
			setproctitle.setproctitle(process_title)

		# If a CaptureOutput instance was passed, redirect stdout/stderr to the pipe.
		if capturer is not None:
			capturer.redirect()

		# Execute the target function and put the result in the queue, pickled here since the queue does not tell when it cannot
		result: R = func(*args, **kwargs)
		if result_queue is not None:
			from multiprocessing.reduction import ForkingPickler
			result_queue.put({"ok": True, "result": bytes(ForkingPickler.dumps(result))})

	# Handle KeyboardInterrupt specially - don't try to send it back, just exit
	except KeyboardInterrupt:
		# Exit immediately without trying to communicate with parent
		pass

	# Handle cleanup and exceptions
	except Exception as e:  # noqa: BLE001 # handed to the parent process, which raises it
		if result_queue is not None:
			# Nothing we can do if even this reporting fails
			with suppress(Exception):
				import pickle
				import traceback
				tb = traceback.format_exc()
				# Loaded back here too: an exception can pickle yet fail to unpickle, and the parent must not be the one to find out
				pickled: bytes | None
				try:
					pickled = pickle.dumps(e)
					pickle.loads(pickled)
				except Exception:  # noqa: BLE001 # an exception that does not pickle is sent without itself
					pickled = None
				# Use timeout to prevent blocking if parent stopped listening
				result_queue.put({
					"ok": False,
					"exc_type": e.__class__.__name__,
					"exc_repr": repr(e),
					"traceback_str": tb,
					"exception": pickled,
				}, timeout=5.0)

	finally:
		# A line the function left unfinished is still in the pipe writer
		if capturer is not None:
			with suppress(Exception):
				sys.stdout.flush()

		# Clean up queue to release its internal semaphores
		if result_queue is not None:
			with suppress(Exception):
				result_queue.close()
				result_queue.join_thread()

		# Restore stdout/stderr and close capturer write end
		if capturer is not None:
			capturer.child_close()  # Close child's copy of the write end


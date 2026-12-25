
# Imports
from __future__ import annotations

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

import os
import threading
from typing import ClassVar
from weakref import WeakValueDictionary

from .base import LockFifo


class RLockFifo(LockFifo):
	""" A re-entrant cross-process lock backed by a file.

    This lock is re-entrant for the same owner, identified by the tuple ``(path, pid, thread_id)``.
    Repeated calls to :meth:`acquire` by the same owner increment an internal counter,
    and only the final :meth:`release` releases the underlying file lock managed by :class:`LockFifo`.

    Key behaviour:
      - Owner identity: (path, pid, thread_id)
      - Reentrancy applies only within the same thread of the same process.
        Other threads or processes will block (or raise ``LockTimeoutError``)
        according to the lock's timeout and blocking parameters.
      - Implemented on top of :class:`LockFifo` and shares its constructor
        parameters and error semantics.

    Args:
        name:               Lock filename or path. If a simple name is given,
            it is created in the system temporary directory.
        timeout:            Seconds to wait for the lock. ``None`` means block indefinitely.
        blocking:           Whether to block until acquired (subject to ``timeout``).
        check_interval:     Interval between lock attempts, in seconds.
        fifo:               Whether to enforce Fifo ordering (default: True).
        fifo_stale_timeout: Seconds without a sign of life, one at least, after which a ticket is considered stale.
            If ``None`` the lock's ``timeout`` value will be used. The ticket of a process that ended is always removed.

    Raises:
        :py:exc:`LockTimeoutError`: If the lock could not be acquired within the timeout (LockError & TimeoutError subclass)
        :py:exc:`LockError`: On unexpected locking errors. (RunTimeError subclass)

    >>> with RLockFifo("my.lock", timeout=5):
    ...     # critical section
    ...     pass

    >>> lock = RLockFifo("my.lock")
    >>> lock.acquire()
    >>> lock.acquire()  # re-entrant acquire by same thread/process
    >>> lock.release()
    >>> lock.release()  # underlying lock released here

    >>> # Reentrancy with Fifo enabled should not create multiple tickets
    >>> lock = RLockFifo("my_r.lock", fifo=True, timeout=1)
    >>> lock.acquire()
    >>> lock.acquire()
    >>> lock.release()
    >>> lock.release()

    >>> # Cleanup behaviour: after closing a re-entrant lock the queue should be removed when empty
    >>> import tempfile, os
    >>> tmp = tempfile.mkdtemp()
    >>> p = tmp + "/rlock"
    >>> r = RLockFifo(p, fifo=True, timeout=1)
    >>> r.acquire(); r.acquire(); r.release(); r.release(); r.close()
    >>> os.path.exists(p + ".queue")
    False
    """
	owners: ClassVar[WeakValueDictionary[tuple[str, int, int], RLockFifo]] = WeakValueDictionary()
	""" Instance that holds the file lock of each owner. """

	entries: int = 0
	""" How many times the owner entered through the instance that holds its file lock. """

	holder: RLockFifo | None = None
	""" Other instance this one entered through, kept alive because deleting it would free the lock. """

	@property
	def key(self) -> tuple[str, int, int]:
		""" Owner asking for the lock, which is the calling thread, whichever thread made the instance. """
		return self.path, os.getpid(), threading.get_ident()

	def acquire(self, timeout: float | None = None, *, blocking: bool | None = None, check_interval: float | None = None) -> None:
		""" Acquire the lock with re-entrancy for the same owner.

		If the current owner (same ``self.key``) already holds the lock,
		the internal counter is incremented and the underlying file lock is not re-acquired.
		Otherwise this delegates to :meth:`LockFifo.acquire`.
		"""
		holder: RLockFifo | None = self.owners.get(self.key)
		if holder is None or not holder.is_locked:
			super().acquire(timeout=timeout, blocking=blocking, check_interval=check_interval)
			self.owners[self.key] = holder = self
			self.entries = 0
		elif holder is not self:
			self.holder = holder
		holder.entries += 1

	def release(self) -> None:
		""" Release the lock for this owner.

		Decrements the re-entrant counter for the current owner and only when
		the counter reaches zero the underlying :class:`LockFifo` is released.
		"""
		holder: RLockFifo | None = self.owners.get(self.key)
		if holder is None:
			return
		holder.entries -= 1
		if holder.entries == 0:
			del self.owners[self.key]
			LockFifo.release(holder)


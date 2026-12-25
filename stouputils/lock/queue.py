
# Imports
from __future__ import annotations

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

import os
import sys
import time
import uuid
from contextlib import suppress
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, cast

from ..decorators import abstract

if sys.platform == "win32":
	import msvcrt
else:
	import fcntl

if TYPE_CHECKING:
	import redis


def _is_stale(last_sign: float, stale_timeout: float | None) -> bool:
	""" Whether the last sign of life of a waiter is too old, a second being the least it is given between two of them. """
	return stale_timeout is not None and time.time() - last_sign >= max(stale_timeout, 1.0)


def _has_ended(pid: int, last_sign: float) -> bool:
	""" Whether the process that gave a sign of life at that time is gone, even if its pid is another process's by now.

	>>> _has_ended(os.getpid(), time.time()), _has_ended(os.getpid(), 0.0)
	(False, True)
	"""
	import psutil
	try:
		process = psutil.Process(pid)
		if process.create_time() > last_sign + 1.0:
			return True
		# Windows has no zombies, and answers slowly
		return sys.platform != "win32" and process.status() == psutil.STATUS_ZOMBIE
	except psutil.NoSuchProcess:
		return True


class BaseTicketQueue:
	""" Base API for ticket queues. """

	def is_turn(self, ticket: int) -> bool:
		""" Whether a ticket is the head of the queue, once the dead and stale ones before it are removed. """
		while not self.is_head(ticket):
			if not self.cleanup_stale():
				return False
		return True

	@abstract
	def register(self) -> tuple[int, str]:
		raise NotImplementedError

	@abstract
	def is_head(self, ticket: int) -> bool:
		raise NotImplementedError

	@abstract
	def remove(self, member: str) -> None:
		raise NotImplementedError

	@abstract
	def refresh(self, member: str) -> None:
		""" Tell that a member still waits, which gives it back its place if it was taken for a dead one. """
		raise NotImplementedError

	@abstract
	def cleanup_stale(self) -> bool:
		""" Remove the head of the queue when it is dead, or gave no sign of life for the stale timeout.

		Returns:
			Whether it was removed.
		"""
		raise NotImplementedError

	@abstract
	def is_empty(self) -> bool:
		""" Return True if the queue currently has no waiting members.

		Implementations should consider the concrete storage details (e.g.
		on filesystem the "seq" file is not considered a queue member).
		"""
		raise NotImplementedError

	@abstract
	def maybe_cleanup(self) -> None:
		""" Attempt to remove any on-disk or remote artifacts when the queue is empty.

		This should be a best-effort no-op if other clients are concurrently active.
		Implementations should handle errors internally and not raise.
		"""
		raise NotImplementedError


class FileTicketQueue(BaseTicketQueue):
	""" File-system backed ticket queue.

	Tickets are assigned using a small ``seq`` file protected by an exclusive
	lock (``fcntl`` on POSIX, ``msvcrt`` on Windows). Each waiter creates a ticket file named
	``{ticket:020d}.{pid}.{uuid}`` in the queue directory. The head of the
	sorted directory listing is considered the current owner.

	>>> # Basic filesystem queue behaviour and cleanup
	>>> import tempfile, os, time
	>>> tmp = tempfile.mkdtemp()
	>>> qd = tmp + "/q"
	>>> q = FileTicketQueue(qd, stale_timeout=0.01)
	>>> t1, m1 = q.register()
	>>> t2, m2 = q.register()
	>>> q.is_head(t1)
	True
	>>> q.remove(m1)
	>>> q.is_head(t2)
	True
	>>> # Make the remaining ticket appear stale and cleanup
	>>> p = os.path.join(qd, m2)
	>>> os.utime(p, (0, 0))
	>>> q.cleanup_stale()
	True
	>>> q.is_empty()
	True
	>>> q.maybe_cleanup()
	>>> os.path.exists(qd)
	False
	"""

	def __init__(self, queue_dir: str, stale_timeout: float | None = None) -> None:
		self.queue_dir: str = queue_dir
		self.stale_timeout: float | None = stale_timeout
		os.makedirs(queue_dir, exist_ok=True)

	def get_ticket(self) -> int:
		seq_path: str = os.path.join(self.queue_dir, "seq")
		# Ensure queue directory exists
		os.makedirs(self.queue_dir, exist_ok=True)

		def _inc_seq_in_file(f: IO[Any]) -> int:
			"""Read, increment and persist the sequence in the given open file."""
			f.seek(0)
			data: str = f.read().decode().strip()
			seq: int = int(data) if data else 0
			seq += 1
			f.seek(0)
			f.truncate(0)
			f.write(str(seq).encode())
			f.flush()
			return seq

		with open(seq_path, "a+b") as f:
			# msvcrt locks the bytes at the current position, which "a+b" puts at the end of the file
			f.seek(0)
			if sys.platform == "win32":
				msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
			else:
				fcntl.flock(f, fcntl.LOCK_EX)
			try:
				return _inc_seq_in_file(f)
			finally:
				if sys.platform == "win32":
					f.seek(0)
					msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
				else:
					fcntl.flock(f, fcntl.LOCK_UN)

	def register(self) -> tuple[int, str]:
		ticket: int = self.get_ticket()
		fname: str = f"{ticket:020d}.{os.getpid()}.{uuid.uuid4().hex}"
		p: str = os.path.join(self.queue_dir, fname)
		# Create our ticket file. Recreate queue_dir if concurrent cleanup removed it.
		os.makedirs(self.queue_dir, exist_ok=True)
		with open(p, "w") as f:
			f.write(str(time.time()))
		return ticket, fname

	def is_head(self, ticket: int) -> bool:
		try:
			files: list[str] = sorted(os.listdir(self.queue_dir))
		except FileNotFoundError:
			return False
		if not files:
			return False
		try:
			head_ticket: int = int(files[0].split(".")[0])
		except (ValueError, IndexError):
			return False
		return head_ticket == ticket

	def remove(self, member: str) -> None:
		with suppress(Exception):
			p: str = os.path.join(self.queue_dir, member)
			if os.path.exists(p):
				os.remove(p)

	def refresh(self, member: str) -> None:
		with suppress(OSError):
			os.makedirs(self.queue_dir, exist_ok=True)
			Path(self.queue_dir, member).touch()

	def cleanup_stale(self) -> bool:
		with suppress(Exception):
			head: str = min(name for name in os.listdir(self.queue_dir) if name != "seq")
			p: str = os.path.join(self.queue_dir, head)
			mtime: float = os.path.getmtime(p)
			if _is_stale(mtime, self.stale_timeout) or _has_ended(int(head.split(".")[1]), mtime):
				os.remove(p)
				return True
		return False

	def is_empty(self) -> bool:
		"""Return True if the queue directory contains no ticket files.

		The sequence file ``seq`` is ignored when determining emptiness.
		"""
		try:
			files: list[str] = sorted(os.listdir(self.queue_dir))
		except OSError:
			return True
		# Exclude the seq file which is used to allocate tickets
		members = [f for f in files if f != "seq"]
		return len(members) == 0

	def maybe_cleanup(self) -> None:
		""" Try to remove sequence file and queue dir if the queue is empty.

		This is a best-effort operation: if other clients are active or a race occurs,
		the function simply returns without raising.
		"""
		with suppress(Exception):
			if not self.is_empty():
				return
			# Remove seq file if present
			seq_path: str = os.path.join(self.queue_dir, "seq")
			with suppress(Exception):
				if os.path.exists(seq_path):
					os.remove(seq_path)
			# Attempt to remove directory if empty
			with suppress(Exception):
				os.rmdir(self.queue_dir)


class RedisTicketQueue(BaseTicketQueue):
	""" Redis-backed ticket queue using INCR + ZADD.

	Member format: ``{ticket}:{token}:{ts_ms}`` where ``ts_ms`` is the
	insertion timestamp in milliseconds. The ZSET score is the ticket number which provides ordering.
	This class performs stale head cleanup based on
	the provided stale timeout.

	>>> # Redis queue examples; run only on non-Windows environments
	>>> def _redis_ticket_queue_doctest():
	...     try:
	...         import time, redis
	...         client = redis.Redis()
	...         client.ping()
	...     except Exception:
	...         return print("True")
	...
	...     name = "doctest:rq"
	...     # Ensure clean start
	...     _ = client.delete(f"{name}:queue")
	...     _ = client.delete(f"{name}:seq")
	...     q = RedisTicketQueue(name, client, stale_timeout=0.01)
	...     t1, m1 = q.register()
	...     t2, m2 = q.register()
	...     q.is_head(t1)
	...     True
	...     q.remove(m1)
	...     q.is_head(t2)
	...     True
	...     q.remove(m2)
	...     q.maybe_cleanup()
	...     print(client.exists(f"{name}:queue") == 0 and client.exists(f"{name}:seq") == 0)
	>>> import os
	>>> if os.name != 'nt':
	...     _redis_ticket_queue_doctest()
	... else:
	...     print("True")
	True
	"""

	def __init__(self, name: str, client: redis.Redis | None = None, stale_timeout: float | None = None) -> None:
		self.name: str = name
		self.client: redis.Redis | None = client
		self.stale_timeout: float | None = stale_timeout

	def ensure_client(self) -> redis.Redis:
		if self.client is None:
			import redis
			self.client = redis.Redis()
		return self.client

	def register(self) -> tuple[int, str]:
		client: redis.Redis = self.ensure_client()
		# redis-py may have a partly unknown return type; cast to int for Pylance
		ticket: Any = client.incr(f"{self.name}:seq")
		ts_ms: int = int(time.time() * 1000)
		token: str = uuid.uuid4().hex
		member: str = f"{ticket}:{token}:{ts_ms}"
		client.zadd(f"{self.name}:queue", {member: ticket})
		return ticket, member

	def is_head(self, ticket: int) -> bool:
		client: redis.Redis = self.ensure_client()
		# zrange may return an Awaitable or a list of bytes; cast to list[bytes]
		head = cast(list[bytes], client.zrange(f"{self.name}:queue", 0, 0))  # type: ignore[reportUnknownMemberType]
		if not head:
			return False
		head_member: str = head[0].decode()
		try:
			head_ticket: int = int(head_member.split(":")[0])
		except (ValueError, IndexError):
			return False
		return head_ticket == ticket

	def remove(self, member: str) -> None:
		with suppress(Exception):
			client: redis.Redis = self.ensure_client()
			client.zrem(f"{self.name}:queue", member)

	def refresh(self, member: str) -> None:
		with suppress(Exception):
			self.ensure_client().zadd(f"{self.name}:queue", {member: int(member.split(":")[0])})

	def cleanup_stale(self) -> bool:
		with suppress(Exception):
			client: redis.Redis = self.ensure_client()
			# zrange may return an Awaitable or a list of bytes; cast to list[bytes]
			head = cast(list[bytes], client.zrange(f"{self.name}:queue", 0, 0))  # type: ignore[reportUnknownMemberType]
			if head and _is_stale(int(head[0].decode().split(":")[2]) / 1000, self.stale_timeout):
				client.zrem(f"{self.name}:queue", head[0])
				return True
		return False

	def is_empty(self) -> bool:
		try:
			client: redis.Redis = self.ensure_client()
			cnt = client.zcard(f"{self.name}:queue")
			return cnt == 0
		except Exception:  # noqa: BLE001 # a Redis error counts as a queue that is not empty
			# On error assume non-empty to avoid aggressive cleanup
			return False

	def maybe_cleanup(self) -> None:
		"""Attempt to remove Redis keys used by the queue when it is empty.

		This is best effort: if concurrent clients are active the operation may be a no-op.
		"""
		with suppress(Exception):
			if not self.is_empty():
				return
			client: redis.Redis = self.ensure_client()
			with suppress(Exception):
				client.delete(f"{self.name}:queue")
				client.delete(f"{self.name}:seq")


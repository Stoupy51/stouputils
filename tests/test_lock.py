""" Who may enter a lock, and when, across processes that crash, wait, or share an instance. """
# Imports
import os
import socket
import threading
import time
from collections.abc import Callable
from multiprocessing import get_all_start_methods, get_context
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import redis

from stouputils.lock import FileTicketQueue, LockFifo, LockTimeoutError, RedisLockFifo, RedisTicketQueue, RLockFifo


# Functions
def start(target: Callable[..., None], *args: object, method: str = "spawn") -> BaseProcess:
	context: Any = get_context(method)
	process: BaseProcess = context.Process(target=target, args=args)
	process.start()
	return process


def die_holding(path: str) -> None:
	with LockFifo(path):
		os._exit(1)


def add_with_new_locks(path: str, counter: str, fifo: str) -> None:
	""" Closing a lock on each turn removes the files that the other processes are opening. """
	for _ in range(40):
		with LockFifo(path, fifo=fifo == "ordered", check_interval=0.001):
			add_one(Path(counter))


def add_with(lock: LockFifo, counter: Path) -> None:
	for _ in range(40):
		with lock:
			add_one(counter)


def add_one(counter: Path) -> None:
	""" Loses turns as soon as two processes are in the lock together. """
	counter.write_text(str(int(counter.read_text()) + 1))


def test_a_process_that_died_with_the_lock_leaves_it_free(tmp_path: Path) -> None:
	start(die_holding, str(tmp_path / "a.lock")).join()
	with LockFifo(str(tmp_path / "a.lock"), timeout=5, fifo_stale_timeout=1000):
		pass


@pytest.mark.parametrize("fifo", ["ordered", "unordered"])
def test_one_process_at_a_time_enters(tmp_path: Path, fifo: str) -> None:
	counter: Path = tmp_path / "counter"
	counter.write_text("0")
	workers: list[BaseProcess] = [start(add_with_new_locks, str(tmp_path / "a.lock"), str(counter), fifo) for _ in range(4)]
	for worker in workers:
		worker.join()
	assert counter.read_text() == "160"


@pytest.mark.skipif("fork" not in get_all_start_methods(), reason="This system cannot fork")
def test_a_forked_process_does_not_share_the_lock_of_its_parent(tmp_path: Path) -> None:
	counter: Path = tmp_path / "counter"
	counter.write_text("0")
	lock = LockFifo(str(tmp_path / "a.lock"), fifo=False, check_interval=0.001)
	with lock:
		workers: list[BaseProcess] = [start(add_with, lock, counter, method="fork") for _ in range(4)]
	for worker in workers:
		worker.join(30)
	assert counter.read_text() == "160"


def test_a_waiter_taken_for_dead_gets_its_place_back(tmp_path: Path) -> None:
	queue = FileTicketQueue(str(tmp_path / "queue"), stale_timeout=1)
	first, member = queue.register()
	queue.register()
	os.utime(tmp_path / "queue" / member, (0, 0))
	assert queue.cleanup_stale()
	assert not queue.is_head(first)
	queue.refresh(member)
	assert queue.is_head(first)
	assert not queue.cleanup_stale()


def test_redis_waiters_of_two_computers_compare_their_clocks(monkeypatch: pytest.MonkeyPatch) -> None:
	""" ``time.monotonic()`` counts from the start of each computer, the other one having started later here. """
	try:
		socket.create_connection(("127.0.0.1", 6379), timeout=0.5).close()
	except OSError:
		pytest.skip("No Redis server on this computer")
	client = redis.Redis()
	name: str = f"stouputils-test-{uuid4().hex}"
	started_later: float = time.monotonic() - 1000
	with monkeypatch.context() as other_computer:
		other_computer.setattr(time, "monotonic", lambda: started_later)
		RedisTicketQueue(name, client).register()
	assert not RedisTicketQueue(name, client, stale_timeout=60).cleanup_stale()
	RedisLockFifo(name, client, timeout=0, fifo=False).acquire()
	client.delete(name, f"{name}:queue", f"{name}:seq")


def test_a_free_lock_is_taken_without_waiting(tmp_path: Path) -> None:
	lock = LockFifo(str(tmp_path / "a.lock"), timeout=0)
	lock.acquire()
	with pytest.raises(LockTimeoutError):
		LockFifo(str(tmp_path / "a.lock"), timeout=0).acquire()
	lock.release()
	LockFifo(str(tmp_path / "a.lock"), timeout=0).acquire()


def test_waiting_in_the_queue_counts_in_the_timeout(tmp_path: Path) -> None:
	""" The ticket of the holder goes stale while the other one waits, which then waits for the file itself. """
	path: str = str(tmp_path / "a.lock")
	with LockFifo(path) as lock:
		assert lock.member is not None
		a_second_ago: float = time.time() - 1.0
		os.utime(Path(lock.queue_dir, lock.member), (a_second_ago, a_second_ago))
		begin: float = time.monotonic()
		with pytest.raises(LockTimeoutError):
			LockFifo(path, timeout=2).acquire()
	assert time.monotonic() - begin < 2.8


@pytest.mark.parametrize("kind", [LockFifo, RLockFifo])
def test_threads_share_an_instance(tmp_path: Path, kind: type[LockFifo]) -> None:
	lock: LockFifo = kind(str(tmp_path / "a.lock"), timeout=10, check_interval=0.001)
	total: int = 0

	def add() -> None:
		nonlocal total
		for _ in range(20):
			with lock:
				seen: int = total
				time.sleep(0.001)
				total = seen + 1

	threads: list[threading.Thread] = [threading.Thread(target=add) for _ in range(4)]
	for thread in threads:
		thread.start()
	for thread in threads:
		thread.join()
	assert total == 80


def test_instances_of_a_re_entrant_lock_are_released_in_any_order(tmp_path: Path) -> None:
	path: str = str(tmp_path / "a.lock")
	first, second = RLockFifo(path, timeout=1), RLockFifo(path, timeout=1)
	first.acquire()
	second.acquire()
	RLockFifo(path).close()
	first.release()
	del first
	with pytest.raises(LockTimeoutError):
		LockFifo(path, timeout=0).acquire()
	second.release()
	LockFifo(path, timeout=0).acquire()


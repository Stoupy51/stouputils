""" What run_git_command does with a remote that asks for credentials, and with one that never answers. """
# Imports
import socket
import subprocess
import threading
import time
from collections.abc import Iterator

import pytest

import stouputils as stp

# Constants
UNAUTHORIZED: bytes = b'HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic realm="git"\r\nContent-Length: 0\r\n\r\n'
""" What a git remote over HTTP answers to a client that gave no user and password. """


# Functions
@pytest.fixture
def listening() -> Iterator[socket.socket]:
	""" A server socket on a free local port, which accepts connections into its backlog without being asked. """
	with socket.socket() as server:
		server.bind(("127.0.0.1", 0))
		server.listen()
		yield server


def url_of(server: socket.socket) -> str:
	return f"http://127.0.0.1:{server.getsockname()[1]}/repository.git"


def ask_for_credentials(server: socket.socket) -> None:
	""" Answers every connection with a demand for credentials, until the server socket closes. """
	while True:
		try:
			connection, _ = server.accept()
		except OSError:
			return
		with connection:
			connection.recv(65536)
			connection.sendall(UNAUTHORIZED)


def test_a_remote_asking_for_credentials_fails_at_once(listening: socket.socket) -> None:
	""" A prompt for a password would wait until the timeout, with no one there to answer it. """
	threading.Thread(target=ask_for_credentials, args=(listening,), daemon=True).start()
	with pytest.raises(RuntimeError, match="Git command failed"):
		stp.run_git_command(["ls-remote", url_of(listening)], timeout=30)


def test_a_remote_that_never_answers_is_given_up_after_the_timeout(listening: socket.socket) -> None:
	""" git leaves the transfer to a helper that holds its pipes, which must be stopped too for the call to return. """
	start: float = time.monotonic()
	with pytest.raises(subprocess.TimeoutExpired):
		stp.run_git_command(["ls-remote", url_of(listening)], timeout=1)
	assert time.monotonic() - start < 10


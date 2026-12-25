""" Changelogs of throwaway repositories, and releases on a server of this computer that answers page by page as the real ones do. """
# Imports
import json
import os
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from inspect import unwrap
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import requests

import stouputils as stp
from stouputils.config import StouputilsConfig
from stouputils.continuous_delivery import release_common
from stouputils.continuous_delivery.gitlab import build_gitlab_config, get_gitlab_commit_date, get_gitlab_sha


# Classes
class Forge(BaseHTTPRequestHandler):
	""" Lists what the tests give it, and remembers what it is told to delete. """
	lists: dict[str, list[dict[str, Any]]]
	deleted: list[str]

	def answer(self, status: int, body: object) -> None:
		content: bytes = json.dumps(body).encode()
		self.send_response(status)
		self.send_header("Content-Length", str(len(content)))
		self.end_headers()
		self.wfile.write(content)

	def do_GET(self) -> None:
		url = urlparse(self.path)
		query = parse_qs(url.query)
		folder, _, name = url.path.rpartition("/")
		if items := self.lists.get(name):
			size, page = int(query.get("per_page", ["20"])[0]), int(query["page"][0])
			return self.answer(200, items[(page - 1) * size:page * size])
		return self.answer(200, next(item for item in self.lists[folder.rpartition("/")[2]] if item["id"] == name))

	def do_DELETE(self) -> None:
		self.deleted.append(self.path)
		self.answer(200, {})

	def log_message(self, format: str, *args: object) -> None: ...


# Functions
@pytest.fixture
def forge() -> Iterator[str]:
	Forge.lists, Forge.deleted = {}, []
	server = ThreadingHTTPServer(("127.0.0.1", 0), Forge)
	threading.Thread(target=server.serve_forever, daemon=True).start()
	yield f"http://127.0.0.1:{server.server_port}"
	server.shutdown()
	server.server_close()


def git(folder: Path, *arguments: str, date: str = "2026-01-20T12:00:00") -> str:
	""" Run git away from the settings of this computer, which may sign commits and tags. """
	environment: dict[str, str] = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
	for person in ("AUTHOR", "COMMITTER"):
		environment |= {f"GIT_{person}_NAME": "a", f"GIT_{person}_EMAIL": "a@example.org", f"GIT_{person}_DATE": date}
	return subprocess.run(
		["git", *arguments], cwd=folder, env={**os.environ, **environment}, capture_output=True, text=True, check=True,
	).stdout.strip()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
	git(tmp_path, "init", "-q", "-b", "main")
	git(tmp_path, "commit", "-q", "--allow-empty", "-m", "feat: first")
	git(tmp_path, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
	git(tmp_path, "tag", "backup-2025")
	git(tmp_path, "commit", "-q", "--allow-empty", "-m", "feat: ✨ second")
	return tmp_path


def test_the_changelog_goes_alone_to_the_standard_output(repository: Path) -> None:
	""" As in ``stouputils changelog > CHANGELOG.md``, whose encoding Windows chooses, from a clone whose remote holds a token. """
	git(repository, "remote", "add", "origin", "https://user:secret@github.com/user/repo.git")
	result = subprocess.run(
		[sys.executable, "-m", "stouputils", "changelog", "--remote", "origin"],
		cwd=repository, env={**os.environ, "PYTHONUTF8": "0"}, capture_output=True, text=True, encoding="utf-8", check=True,
	)
	sha: str = git(repository, "rev-parse", "HEAD")
	assert result.stdout.splitlines()[:4] == [
		"## Changelog", "", "### Features", f"- ✨ second [{sha[:7]}](https://github.com/user/repo/commit/{sha})",
	]
	assert "secret" not in result.stdout + result.stderr


def test_the_latest_tag_is_a_version_and_gives_its_commit(repository: Path) -> None:
	assert stp.get_latest_tag(str(repository)) == ("v1.0.0", git(repository, "rev-parse", "--short", "v1.0.0^{commit}"))


def test_the_day_comes_before_the_month(repository: Path) -> None:
	assert len(stp.get_commits_since_date("05/01/2026", str(repository))) == 2


def test_the_release_to_replace_is_found_on_the_next_pages(forge: str) -> None:
	newer: list[dict[str, Any]] = [{"id": number, "tag_name": f"v2.{number}.0"} for number in range(35)]
	Forge.lists["releases"] = [*newer, {"id": 99, "tag_name": "v1.5.0"}]
	stp.delete_github_release(stp.build_github_config("user", {}, "repo", "1.5.0", "dist", [], forge))
	assert Forge.deleted == ["/repos/user/repo/releases/99"]


def test_the_commits_of_a_gitlab_release_start_after_its_latest_tag(forge: str) -> None:
	tags: list[dict[str, Any]] = [{"name": f"v0.{number}.0", "commit": {"id": "old"}} for number in range(120)]
	Forge.lists["tags"] = [*tags, {"name": "v1.4.0rc1", "commit": {"id": "tagged"}}]
	Forge.lists["commits"] = [{"id": sha, "committed_date": "2026-01-01T12:00:00Z"} for sha in ("same second", "tagged")]
	config = build_gitlab_config(forge, {}, "user/repo", "1.5.0", "dist", [])
	assert release_common.fetch_latest_tag(config, get_gitlab_sha) == ("tagged", "1.4.0rc1")
	commits = release_common.fetch_commits_since_tag(config, "tagged", get_gitlab_commit_date)
	assert [commit["id"] for commit in commits] == ["same second"]


def test_a_forge_that_never_answers_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(StouputilsConfig, "HTTP_TIMEOUT", 0.2)
	with socket.create_server(("127.0.0.1", 0)) as silent, pytest.raises(requests.exceptions.Timeout):
		stp.paginate_api(f"http://127.0.0.1:{silent.getsockname()[1]}", {}, {})


def test_a_new_version_leaves_the_accents_of_the_pyproject(tmp_path: Path) -> None:
	path: Path = tmp_path / "pyproject.toml"
	path.write_text('[project]\nversion = "1.0.0"\nauthors = [{ name = "Zoé" }]\n', encoding="utf-8")
	stp.increment_version_from_pyproject(str(path))
	assert (stp.get_version_from_pyproject(str(path)), "Zoé" in path.read_text(encoding="utf-8")) == ("1.0.1", True)


def test_an_upload_that_fails_stops_the_pypi_routine(tmp_path: Path) -> None:
	def refused_upload(repository: str, path: str) -> int:
		return 1
	(tmp_path / "package-1.0.tar.gz").write_text("")
	with pytest.raises(Exception, match="Error while uploading"):
		unwrap(stp.pypi_full_routine)(
			"pypi", str(tmp_path), update_all_function=int, build_package_function=int, upload_package_function=refused_upload,
		)


""" 📜 This module contains utilities for generating changelogs from local git repositories.

- changelog_cli: CLI interface for generating changelogs from local git history
- get_commits_since_tag: Get all commits since a specific tag
- get_commits_since_date: Get all commits since a specific date
- get_commits_since_commit: Get all commits since a specific commit
- parse_remote_url: Parse a git remote URL to extract the base URL for commit links

Usage:
- stouputils changelog [tag|date|commit] [value] [--remote <remote>] [-o <file>]

- stouputils changelog                          # Uses latest tag (default)
- stouputils changelog tag v1.9.0               # All commits since tag v1.9.0
- stouputils changelog date 2026/01/05          # All commits since date
- stouputils changelog commit 847b27e           # All commits since commit
- stouputils changelog --remote origin          # Use origin remote for commit URLs
- stouputils changelog -o CHANGELOG.md          # Output to file
"""

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import argparse
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ..io.path import super_open
from ..parallel.subprocess import kill_process_tree
from ..print.message import info, progress, warning
from .cd_utils import format_changelog, tag_sort_key

# Constants
REMOTE_ADDRESSES: tuple[re.Pattern[str], ...] = (
	re.compile(r"git@([^:/]+):(.+?)(?:\.git)?/?$"),
	re.compile(r"ssh://(?:[^/@]*@)?([^:/]+)(?::\d+)?/(.+?)(?:\.git)?/?$"),
	re.compile(r"https?://(?:[^/]*@)?([^/]+)/(.+?)(?:\.git)?/?$"),
)
""" The shapes a remote's address has, each one capturing the host then the path of the repository's web page. """


def run_git_command(args: list[str], cwd: str | Path | None = None, timeout: float | None = None) -> str:
	""" Run a git command and return the output, without ever waiting on a password prompt or opening a console window.

	Args:
		args:    Git command arguments (without 'git' prefix)
		cwd:     Working directory for the command
		timeout: Seconds after which git and the helpers it started are stopped, None to wait for the command to end
	Returns:
		Command output (stdout)
	Raises:
		:py:exc:`RuntimeError`:              If the git command fails, a remote that asks for credentials included
		:py:exc:`subprocess.TimeoutExpired`: If the command outlived ``timeout``

	>>> run_git_command(["--version"]).startswith("git version")
	True
	"""
	cmd: list[str] = ["git", *args]
	with subprocess.Popen(
		cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
		text=True, encoding="utf-8", errors="replace",
		# Credentials are asked neither in a terminal nor in Git Credential Manager's window: the command fails instead
		env=os.environ | {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
		creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
	) as process:
		try:
			stdout, stderr = process.communicate(timeout=timeout)
		except subprocess.TimeoutExpired:
			# A fetch runs in helpers that hold git's pipes open, which communicate() would wait for
			kill_process_tree(process.pid, timeout=0)
			process.communicate()
			raise
	if process.returncode != 0:
		raise RuntimeError(f"Git command failed: {' '.join(cmd)}\n{stderr}")
	return stdout.strip()


def get_local_tags(cwd: str | None = None) -> list[tuple[str, str]]:
	""" Get all tags from the local git repository, sorted by version.

	Args:
		cwd: Working directory for the git command
	Returns:
		List of (tag_name, commit_sha) tuples, sorted by version (newest first)
	"""
	try:
		# The second name is the commit an annotated tag leads to, empty for a lightweight one, whose object is the commit
		output: str = run_git_command(["tag", "--format=%(refname:short) %(*objectname:short) %(objectname:short)"], cwd=cwd)
	except RuntimeError:
		return []
	tags: list[tuple[str, str]] = [(parts[0], parts[1]) for line in output.splitlines() if (parts := line.split())]
	return sorted(tags, key=lambda tag: tag_sort_key(tag[0]), reverse=True)


def get_latest_tag(cwd: str | None = None, exclude_version: str | None = None) -> tuple[str, str] | tuple[None, None]:
	""" Get the latest tag from the local git repository.

	Args:
		cwd:             Working directory for the git command
		exclude_version: Version to exclude from the search
	Returns:
		(tag_name, commit_sha) or (None, None) if no tags exist
	"""
	tags: list[tuple[str, str]] = get_local_tags(cwd)

	# Exclude specified version if provided
	if exclude_version:
		tags = [t for t in tags if t[0].removeprefix("v") != exclude_version.removeprefix("v")]

	if not tags:
		return None, None
	return tags[0]


def get_commits_since_tag(tag: str, cwd: str | None = None) -> list[tuple[str, str]]:
	""" Get all commits since a specific tag.

	Args:
		tag: Tag name to start from (exclusive)
		cwd: Working directory for the git command
	Returns:
		List of (sha, message) tuples
	Raises:
		:py:exc:`RuntimeError`: If the repository has no such tag
	"""
	return parse_commit_log(run_git_command(["log", f"{tag}..HEAD", "--format=%H%x00%s%x00%b%x1E"], cwd=cwd))


def get_commits_since_date(date_str: str, cwd: str | None = None) -> list[tuple[str, str]]:
	""" Get all commits since a specific date.

	Args:
		date_str: Date string, the day before the month in 05/01/2026 (supports more formats when dateutil is installed)
		cwd:      Working directory for the git command
	Returns:
		List of (sha, message) tuples
	"""
	# The formats known without dateutil come first, so that a date means the same day whether it is installed or not
	try:
		iso_date: str = parse_date_fallback(date_str)
	except ValueError as unknown_format:
		try:
			from dateutil import parser as date_parser
			iso_date = date_parser.parse(date_str).strftime("%Y-%m-%dT%H:%M:%S")
		except Exception as e:
			raise unknown_format from e
	return parse_commit_log(run_git_command(["log", f"--since={iso_date}", "--format=%H%x00%s%x00%b%x1E"], cwd=cwd))


def get_commits_since_commit(commit_sha: str, cwd: str | None = None) -> list[tuple[str, str]]:
	""" Get all commits since a specific commit (exclusive).

	Args:
		commit_sha: Commit SHA to start from (this commit is excluded)
		cwd:        Working directory for the git command
	Returns:
		List of (sha, message) tuples
	Raises:
		:py:exc:`RuntimeError`: If the repository has no such commit
	"""
	return parse_commit_log(run_git_command(["log", f"{commit_sha}..HEAD", "--format=%H%x00%s%x00%b%x1E"], cwd=cwd))


def parse_date_fallback(date_str: str) -> str:
	""" Parse a date string without dateutil, trying common formats.

	Args:
		date_str: Date string to parse
	Returns:
		ISO 8601 formatted date string
	Raises:
		:py:exc:`ValueError`:	If the date cannot be parsed

	>>> parse_date_fallback("2026/01/15")
	'2026-01-15T00:00:00'
	>>> parse_date_fallback("2026-01-15")
	'2026-01-15T00:00:00'
	>>> parse_date_fallback("2026-01-15 14:30:00")
	'2026-01-15T14:30:00'
	>>> parse_date_fallback("2026-01-15T14:30:00")
	'2026-01-15T14:30:00'
	"""
	formats: list[str] = [
		"%Y/%m/%d",
		"%Y-%m-%d",
		"%d/%m/%Y",
		"%d-%m-%Y",
		"%Y/%m/%d %H:%M:%S",
		"%Y-%m-%d %H:%M:%S",
		"%Y-%m-%dT%H:%M:%S",
	]
	for fmt in formats:
		try:
			parsed = datetime.strptime(date_str, fmt)
			return parsed.strftime("%Y-%m-%dT%H:%M:%S")
		except ValueError:
			continue
	raise ValueError(f"Could not parse date '{date_str}'. Supported formats: YYYY/MM/DD, YYYY-MM-DD")


def parse_commit_log(output: str) -> list[tuple[str, str]]:
	""" Parse git log output into a list of (sha, message) tuples.

	Args:
		output: Output from git log command
	Returns:
		List of (sha, full_message) tuples
	"""
	if not output:
		return []

	commits: list[tuple[str, str]] = []
	# Split by record separator (0x1E)
	for record in output.split("\x1E"):
		record = record.strip()
		if not record:
			continue
		# Split by null character (0x00)
		parts: list[str] = record.split("\x00")
		if len(parts) >= 2:
			sha: str = parts[0]
			subject: str = parts[1]
			body: str = parts[2] if len(parts) > 2 else ""
			full_message: str = f"{subject}\n{body}".strip() if body else subject
			commits.append((sha, full_message))
	return commits


def get_remotes(cwd: str | None = None) -> dict[str, str]:
	""" Get all git remotes and their URLs.

	Args:
		cwd: Working directory for the git command
	Returns:
		Dictionary mapping remote names to their push URLs
	"""
	try:
		output = run_git_command(["remote", "-v"], cwd=cwd)
	except RuntimeError:
		return {}

	remotes: dict[str, str] = {}
	for line in output.split("\n"):
		if "(push)" in line:
			parts: list[str] = line.split()
			if len(parts) >= 2:
				name: str = parts[0]
				url: str = parts[1]
				remotes[name] = url
	return remotes


def parse_remote_url(remote_url: str) -> tuple[str, str, str] | None:
	""" Parse a git remote URL to extract hosting info.

	Supports:
	- SSH format: git@github.com:user/repo.git
	- SSH format: ssh://git@gitlab.example.com:2222/group/repo.git
	- HTTPS format: https://github.com/user/repo.git
	- HTTPS format: https://user:token@gitlab.example.com/group/repo.git, whose user and token are left out

	Args:
		remote_url: Git remote URL
	Returns:
		(host_type, base_url, repo_path) or None if cannot parse
			host_type:	host_type: "github", "gitlab", or "unknown"
			base_url:	Base URL for the repository (e.g., "https://github.com/user/repo")
			repo_path:	Repository path (e.g., "user/repo")

	>>> parse_remote_url("git@github.com:Stoupy51/stouputils.git")
	('github', 'https://github.com/Stoupy51/stouputils', 'Stoupy51/stouputils')
	>>> parse_remote_url("https://github.com/Stoupy51/stouputils.git")
	('github', 'https://github.com/Stoupy51/stouputils', 'Stoupy51/stouputils')
	>>> parse_remote_url("git@gitlab.example.com:group/project.git")
	('gitlab', 'https://gitlab.example.com/group/project', 'group/project')
	>>> parse_remote_url("https://gitlab.company.com/team/repo.git")
	('gitlab', 'https://gitlab.company.com/team/repo', 'team/repo')
	>>> parse_remote_url("git@custom-server.com:user/repo.git")
	('gitlab', 'https://custom-server.com/user/repo', 'user/repo')
	>>> parse_remote_url("https://user:token@github.com/Stoupy51/stouputils.git")
	('github', 'https://github.com/Stoupy51/stouputils', 'Stoupy51/stouputils')
	>>> parse_remote_url("ssh://git@gitlab.example.com:2222/group/project.git")
	('gitlab', 'https://gitlab.example.com/group/project', 'group/project')
	>>> parse_remote_url("invalid-url") is None
	True
	"""
	for shape in REMOTE_ADDRESSES:
		if address := shape.match(remote_url):
			host, path = address.groups()
			return detect_host_type(host), f"https://{host}/{path}", path
	return None


def detect_host_type(host: str) -> str:
	""" Detect the type of git hosting service from hostname.

	Args:
		host: Hostname (e.g., "github.com", "gitlab.example.com")
	Returns:
		"github", "gitlab", or "unknown"

	>>> detect_host_type("github.com")
	'github'
	>>> detect_host_type("gitlab.com")
	'gitlab'
	>>> detect_host_type("gitlab.example.com")
	'gitlab'
	>>> detect_host_type("custom-server.com")
	'gitlab'
	>>> detect_host_type("my-github-mirror.org")
	'github'
	"""
	host_lower: str = host.lower()
	if "github" in host_lower:
		return "github"
	if "gitlab" in host_lower:
		return "gitlab"
	# Default to GitLab-style URLs for unknown hosts (more common for self-hosted)
	return "gitlab"


def create_url_formatter(remote_url: str) -> tuple[Callable[[str], str], Callable[[str, str], str]] | None:
	""" Create URL formatter functions for a git remote.

	Args:
		remote_url: Git remote URL
	Returns:
		(commit_url_formatter, compare_url_formatter) or None.
			The compare formatter takes two git refs as they are, a tag name or a commit SHA.

	>>> commit_url, compare_url = create_url_formatter("git@github.com:Stoupy51/stouputils.git")
	>>> commit_url("847b27e")
	'https://github.com/Stoupy51/stouputils/commit/847b27e'
	>>> compare_url("v1.9.0", "847b27e")
	'https://github.com/Stoupy51/stouputils/compare/v1.9.0...847b27e'
	"""
	parsed: tuple[str, str, str] | None = parse_remote_url(remote_url)
	if not parsed:
		return None

	host_type, base_url, _ = parsed

	if host_type == "github":
		def commit_formatter(sha: str) -> str:
			return f"{base_url}/commit/{sha}"
		def compare_formatter(old_ref: str, new_ref: str) -> str:
			return f"{base_url}/compare/{old_ref}...{new_ref}"

	# GitLab or unknown (use GitLab format)
	else:
		def commit_formatter(sha: str) -> str:
			return f"{base_url}/-/commit/{sha}"
		def compare_formatter(old_ref: str, new_ref: str) -> str:
			return f"{base_url}/-/compare/{old_ref}...{new_ref}"

	return commit_formatter, compare_formatter


def generate_local_changelog(
	mode: str = "tag",
	value: str | None = None,
	remote: str | None = None,
	cwd: str | None = None,
) -> str:
	""" Generate a changelog from local git history.

	Args:
		mode:   Mode for selecting commits - "tag", "date", or "commit"
		value:  Value for the mode (tag name, date, or commit SHA).
			If None and mode is "tag", uses the latest tag.
		remote: Remote name to use for commit URLs. If None, no URLs are generated.
		cwd:    Working directory for git commands
	Returns:
		Generated changelog in Markdown format
	"""
	commits, compare_from = local_commits(mode, value, cwd)
	url_formatter, compare_url_formatter = remote_url_formatters(remote, cwd)

	# The comparison ends on the local HEAD, which the remote only knows once it is pushed
	compare_to: str | None = run_git_command(["rev-parse", "HEAD"], cwd=cwd) if compare_from and compare_url_formatter else None
	return format_changelog(
		commits=commits,
		url_formatter=url_formatter,
		latest_tag_version=compare_from,
		current_version=compare_to,
		compare_url_formatter=compare_url_formatter,
	)


def local_commits(mode: str, value: str | None, cwd: str | None) -> tuple[list[tuple[str, str]], str | None]:
	""" The commits a local changelog covers, and the git ref its comparison link starts from.

	Messages go to the standard error, as the changelog itself is often redirected to a file.

	Args:
		mode:  "tag", "date" or "commit".
		value: Tag name, date or commit SHA, the latest tag being used when None in "tag" mode.
	Returns:
		The ``(sha, message)`` commits, and the starting tag or commit, None in "date" mode or when the repository has no tag.
	Raises:
		ValueError:   If the mode is unknown, or its value missing in "date" and "commit" modes.
		RuntimeError: If git does not know the tag or the commit, or the folder is no repository.
	"""
	if mode == "tag":
		tag_name: str | None = value or get_latest_tag(cwd=cwd)[0]
		if tag_name:
			commits: list[tuple[str, str]] = get_commits_since_tag(tag_name, cwd=cwd)
			progress(f"Found {len(commits)} commits since tag '{tag_name}'", file=sys.stderr)
			return commits, tag_name
		info("No tags found in the repository. Showing all commits.", file=sys.stderr)
		return parse_commit_log(run_git_command(["log", "--format=%H%x00%s%x00%b%x1E"], cwd=cwd)), None
	if mode == "date":
		if not value:
			raise ValueError("Date value is required for 'date' mode")
		commits = get_commits_since_date(value, cwd=cwd)
		progress(f"Found {len(commits)} commits since {value}", file=sys.stderr)
		return commits, None
	if mode == "commit":
		if not value:
			raise ValueError("Commit SHA is required for 'commit' mode")
		commits = get_commits_since_commit(value, cwd=cwd)
		progress(f"Found {len(commits)} commits since commit '{value[:7]}'", file=sys.stderr)
		return commits, value
	raise ValueError(f"Unknown mode: {mode}. Valid modes are: tag, date, commit")


def remote_url_formatters(
	remote: str | None, cwd: str | None
) -> tuple[Callable[[str], str] | None, Callable[[str, str], str] | None]:
	""" The commit and comparison URL formatters of a git remote, both None without a remote or when it cannot be read. """
	if not remote:
		return None, None

	remotes: dict[str, str] = get_remotes(cwd=cwd)
	if remote not in remotes:
		warning(f"Remote '{remote}' not found. Available remotes: {', '.join(remotes.keys()) if remotes else 'none'}")
		return None, None

	formatters = create_url_formatter(remotes[remote])
	if not formatters:
		# The address itself is not shown, as it may hold an access token
		warning(f"The address of remote '{remote}' leads to no web page")
		return None, None
	info(f"Using remote '{remote}' for commit URLs", file=sys.stderr)
	return formatters


def changelog_cli() -> None:
	""" CLI interface for generating changelogs from local git history.

	Usage::

		stouputils changelog [tag|date|commit] [value] [--remote <remote>] [-o <file>]
		stouputils changelog                          # Uses latest tag (default)
		stouputils changelog tag v1.9.0               # All commits since tag v1.9.0
		stouputils changelog date 2026/01/05          # All commits since date
		stouputils changelog commit 847b27e           # All commits since commit
		stouputils changelog --remote origin          # Use origin remote for commit and comparison URLs
		stouputils changelog -o CHANGELOG.md          # Output to file
	"""
	parser = argparse.ArgumentParser(
		prog="stouputils changelog",
		description="Generate changelog from local git history",
		formatter_class=argparse.RawDescriptionHelpFormatter,
		epilog="""
Examples:
  stouputils changelog                          Uses latest tag (default)
  stouputils changelog tag v1.9.0               All commits since tag v1.9.0
  stouputils changelog date 2026/01/05          All commits since date
  stouputils changelog commit 847b27e           All commits since commit
  stouputils changelog --remote origin          Use origin remote for commit and comparison URLs
  stouputils changelog -o CHANGELOG.md          Output to file
""",
	)

	parser.add_argument("mode",
		nargs="?",
		choices=["tag", "date", "commit"],
		default="tag",
		help="Mode for selecting commits (default: tag)",
	)
	parser.add_argument("value",
		nargs="?",
		help="Value for the mode (tag name, date, or commit SHA). If not provided with 'tag' mode, uses latest tag.",
	)
	parser.add_argument("--remote", "-r",
		help="Remote for commit and comparison URLs (e.g. 'origin' or 'private'). Without it, commits show only a short SHA.",
	)
	parser.add_argument("--output", "-o",
		help="Output file path. If not specified, prints to stdout.",
	)

	args = parser.parse_args()

	# Generate the changelog
	changelog = generate_local_changelog(
		mode=args.mode,
		value=args.value,
		remote=args.remote,
	)

	# Output the changelog
	if args.output:
		with super_open(args.output, "w") as f:
			f.write(changelog)
		info(f"Changelog written to '{args.output}'")
	else:
		print(changelog)


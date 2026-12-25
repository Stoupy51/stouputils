""" 📦 This module contains utilities for continuous delivery on GitHub.

- upload_to_github: Upload the project to GitHub using the credentials and the configuration
  (make a release and upload the assets, handle existing tag, generate changelog, etc.)

.. image:: https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/assets/continuous_delivery/github_module.gif
  :alt: stouputils upload_to_github examples
"""

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import os
import sys
import time
from typing import Any

from ..config import StouputilsConfig as Cfg
from ..decorators import measure_time
from ..print.message import error, info, progress, warning
from .cd_utils import handle_response
from .git import get_commits_since_tag, get_latest_tag, parse_commit_log, run_git_command
from .release_common import (
	PlatformConfig,
	create_release,
	delete_resource_unconditional,
	generate_changelog,
	handle_existing_tag,
	log_success,
	paginate_api,
	publish_release,
	upload_files,
	validate_required_keys,
)

# Constants
GITHUB_API_URL: str = "https://api.github.com"
UPLOAD_ATTEMPTS: int = 4
""" How many times an asset upload is tried before the release is given up on. """
UPLOAD_RETRY_DELAY: float = 2.0
""" Seconds before the first retry, doubled after every failed attempt. """


def validate_github_credentials(credentials: dict[str, dict[str, str]]) -> tuple[str, dict[str, str]]:
	""" Get and validate GitHub credentials.

	Args:
		credentials: Credentials dictionary with 'github' key containing 'api_key' and 'username'
	Returns:
		(owner username, headers dict)
	Raises:
		ValueError: If required keys are missing
	"""
	if "github" not in credentials:
		raise ValueError(
			"The credentials file must contain a 'github' key, which is a dictionary containing:\n"
			"- 'api_key': a PAT for the GitHub API (https://github.com/settings/tokens)\n"
			"- 'username': the username of the account to use"
		)
	validate_required_keys(credentials["github"], ["api_key", "username"], "github credentials")

	api_key: str = credentials["github"]["api_key"]
	owner: str = credentials["github"]["username"]
	headers: dict[str, str] = {"Authorization": f"Bearer {api_key}"}
	return owner, headers


def validate_github_config(github_config: dict[str, Any]) -> tuple[str, str, str, list[str]]:
	""" Validate GitHub configuration.

	Args:
		github_config: Configuration dictionary
	Returns:
		(project_name, version, build_folder, endswith list)
	Raises:
		ValueError: If required keys are missing
	"""
	validate_required_keys(github_config, ["project_name", "version", "build_folder"], "github_config")
	missing_files: list[str] = [path for path in github_config.get("files", []) if not os.path.isfile(path)]
	if missing_files:
		raise FileNotFoundError(f"Configured release assets do not exist: {', '.join(missing_files)}")

	return (
		github_config["project_name"].replace(" ", ""),
		github_config["version"],
		github_config["build_folder"],
		github_config.get("endswith", []),
	)


def build_github_config(
	owner: str,
	headers: dict[str, str],
	project_name: str,
	version: str,
	build_folder: str,
	endswith: list[str],
	api_url: str,
) -> PlatformConfig:
	""" Build a PlatformConfig for GitHub.

	Args:
		owner:        GitHub username
		headers:      HTTP headers with authorization
		project_name: Name of the repository
		version:      Version to release
		build_folder: Path to build assets
		endswith:     File suffixes to upload
		api_url:      GitHub API URL
	Returns:
		Configuration for GitHub release
	"""
	project_identifier = f"{owner}/{project_name}"
	return PlatformConfig(
		base_url=api_url,
		project_identifier=project_identifier,
		headers=headers,
		version=version,
		build_folder=build_folder,
		endswith=endswith,
		project_api_url=f"{api_url}/repos/{project_identifier}",
		web_url="https://github.com",
		tag_api_path="/tags",
		commit_api_path="/commits",
		release_api_path="/releases",
		commit_url_path="/commit/",
		compare_url_path="/compare/",
		platform_name="GitHub",
	)


def delete_github_release(config: PlatformConfig) -> None:
	""" Delete every existing GitHub release for the configured version, drafts included. """
	import requests

	# A draft is not reachable through /releases/tags/{tag}, so the tag is matched over the whole list instead
	releases: list[dict[str, Any]] = paginate_api(f"{config.project_api_url}/releases", config.headers, {})
	for release in [r for r in releases if r.get("tag_name") == f"v{config.version}"]:
		delete_url: str = f"{config.project_api_url}/releases/{release['id']}"
		delete_response: requests.Response = requests.delete(delete_url, headers=config.headers, timeout=Cfg.HTTP_TIMEOUT)
		handle_response(delete_response, "Failed to delete existing release")
		info(f"Deleted existing release for v{config.version}")


def delete_github_tag(config: PlatformConfig) -> None:
	""" Delete existing GitHub tag for the configured version. """
	tag_url: str = f"{config.project_api_url}/git/refs/tags/v{config.version}"
	delete_resource_unconditional(config, tag_url, "tag")


def get_github_sha(tag: dict[str, Any]) -> str:
	""" Extract SHA from a GitHub tag response. """
	return tag["commit"]["sha"]


def get_github_commit_date(commit: dict[str, Any]) -> str:
	""" Extract date from a GitHub commit response. """
	return str(commit["commit"]["committer"]["date"])


def extract_github_commit_data(commits: list[dict[str, Any]]) -> list[tuple[str, str]]:
	""" Extract (sha, message) tuples from GitHub commits. """
	return [(commit["sha"], commit["commit"]["message"]) for commit in commits]


def get_pushed_head_sha(config: PlatformConfig) -> str:
	""" SHA of the local HEAD commit, which the release is tagged on.

	GitHub can only tag a commit it already has, so the upload stops when HEAD is not pushed yet.
	It exits instead of raising, since upload_to_github swallows exceptions and the next platforms would still upload.
	"""
	import requests
	commit_sha: str = run_git_command(["rev-parse", "HEAD"])
	commit_url: str = f"{config.project_api_url}/commits/{commit_sha}"
	response: requests.Response = requests.get(commit_url, headers=config.headers, timeout=Cfg.HTTP_TIMEOUT)
	if response.status_code != 200:
		error(f"Local commit {commit_sha[:7]} is not on GitHub, push it before uploading v{config.version}")
		sys.exit(1)
	return commit_sha


def create_github_tag(config: PlatformConfig, commit_sha: str) -> None:
	""" Create a new tag on GitHub, pointing to the given commit. """
	import requests
	progress(f"Creating tag v{config.version} on {commit_sha[:7]}")
	create_tag_url: str = f"{config.project_api_url}/git/refs"

	tag_data: dict[str, str] = {
		"ref": f"refs/tags/v{config.version}",
		"sha": commit_sha
	}
	response: requests.Response = requests.post(create_tag_url, headers=config.headers, json=tag_data, timeout=Cfg.HTTP_TIMEOUT)
	handle_response(response, "Failed to create tag")


def create_github_release(config: PlatformConfig, changelog: str) -> int:
	""" Create a new GitHub release and return its ID.

	Args:
		config:    Platform configuration
		changelog: Changelog text for the release body
	Returns:
		Release ID for asset uploads
	"""
	project_name = config.project_identifier.split("/")[-1]
	release_data: dict[str, str | bool] = {
		"tag_name": f"v{config.version}",
		"name": f"{project_name} [v{config.version}]",
		"body": changelog,
		# A draft first makes sure the tag exists before the assets upload, and it is published afterwards
		"draft": True,
		"prerelease": False
	}
	response = create_release(config, release_data)
	return response["id"]


def upload_github_assets(config: PlatformConfig, release_id: int) -> None:
	""" Upload release assets to GitHub.

	Args:
		config:     Platform configuration
		release_id: ID of the release to upload assets to
	"""
	import requests

	# Get upload URL template
	release_url: str = f"{config.project_api_url}/releases/{release_id}"
	response: requests.Response = requests.get(release_url, headers=config.headers, timeout=Cfg.HTTP_TIMEOUT)
	handle_response(response, "Failed to get release details")
	upload_url_template: str = response.json()["upload_url"]
	upload_url_base: str = upload_url_template.split("{", maxsplit=1)[0]

	def asset_exists(file_name: str) -> bool:
		""" Whether the release already holds a finished asset under that name. """
		existing: requests.Response = requests.get(release_url, headers=config.headers, timeout=Cfg.HTTP_TIMEOUT)
		handle_response(existing, "Failed to get release details")
		return any(a["name"] == file_name and a["state"] == "uploaded" for a in existing.json()["assets"])

	def upload_file(file_path: str, file_name: str) -> None:
		headers_with_content: dict[str, str] = {**config.headers, "Content-Type": "application/zip"}
		params: dict[str, str] = {"name": file_name}
		delay: float = UPLOAD_RETRY_DELAY

		# GitHub answers 5xx on a transient upload failure, which otherwise aborts the release and leaves an empty draft
		for attempt in range(1, UPLOAD_ATTEMPTS + 1):
			# The file is sent as it is read, since the timeout would count for the whole of a content held in memory
			with open(file_path, "rb") as f:
				resp: requests.Response = requests.post(
					upload_url_base, headers=headers_with_content, params=params, data=f, timeout=Cfg.HTTP_TIMEOUT,
				)
			if resp.status_code < 500 or attempt == UPLOAD_ATTEMPTS:
				handle_response(resp, f"Failed to upload {file_name}")
				return
			if asset_exists(file_name):
				info(f"{file_name} reached the release despite answer {resp.status_code}")
				return
			warning(f"GitHub answered {resp.status_code} while uploading {file_name}, retrying in {delay:.0f}s")
			time.sleep(delay)
			delay *= 2

	upload_files(config, upload_file)


@measure_time(message="Uploading to GitHub took")
def upload_to_github(
	credentials: dict[str, Any],
	github_config: dict[str, Any],
	api_url: str = GITHUB_API_URL,
) -> str:
	""" Upload the project to GitHub using the credentials and the configuration.

	Args:
		credentials:   Credentials for the GitHub API
		github_config: Configuration for the GitHub project
		api_url:       GitHub API URL (default: https://api.github.com)
	Returns:
		Generated changelog text

	.. code-block:: python

		> upload_to_github(
			credentials={
				"github": {
					"api_key": "ghp_...",
					"username": "Stoupy"
				}
			},
			github_config={
				"project_name": "stouputils",
				"version": "1.0.0",
				"build_folder": "build",
				"endswith": [".zip"]
			}
		)
	"""
	import requests  # pyright: ignore[reportUnusedImport]  # noqa: F401

	# Validate inputs
	owner, headers = validate_github_credentials(credentials)
	project_name, version, build_folder, endswith = validate_github_config(github_config)

	# Build configuration
	config = build_github_config(owner, headers, project_name, version, build_folder, endswith, api_url)
	config.files = github_config.get("files")
	commit_sha: str = get_pushed_head_sha(config)

	# Handle existing tag
	tag_url: str = f"{config.project_api_url}/git/refs/tags/v{version}"
	can_create: bool = handle_existing_tag(config, tag_url, delete_github_tag, delete_github_release)

	# Generate the changelog from the local history since the previous tag
	latest_tag, _ = get_latest_tag(exclude_version=version)
	commits: list[tuple[str, str]] = (
		get_commits_since_tag(latest_tag) if latest_tag
		else parse_commit_log(run_git_command(["log", "--format=%H%x00%s%x00%b%x1E"]))
	)
	changelog: str = generate_changelog(commits, config, latest_tag.removeprefix("v") if latest_tag else None)

	# Create release
	if can_create:
		create_github_tag(config, commit_sha)
		release_id: int = create_github_release(config, changelog)
		upload_github_assets(config, release_id)
		publish_release(config, release_id)
		log_success(config)

	return changelog


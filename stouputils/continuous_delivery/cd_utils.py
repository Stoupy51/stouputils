""" 🔧 This module contains utilities for continuous delivery, such as loading credentials from a file.
It is mainly used by the :py:mod:`~.github` module.
"""

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import os
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from ..config import StouputilsConfig as Cfg
from ..decorators import handle_error
from ..io.json import json_load
from ..io.path import clean_path
from ..print.message import warning

if TYPE_CHECKING:
	import requests

# Constants
COMMIT_TITLE: re.Pattern[str] = re.compile(r"[^\w:]*([\w/-]+)\s*!?\s*(?:\(([^)]*)\))?\s*!?\s*:(?!//)(.*)")
""" A conventional commit title: a type in one word, an optional scope in parentheses, then a description after the colon. """


# Functions
def parse_commit_message(message: str) -> tuple[str, str, str | None, bool]:
	""" Parse a commit message following the conventional commits convention.

	Convention format: <type>: <description> or <type>(<sub-category>): <description>

	Args:
		message: The commit message to parse (first line only)
	Returns:
		The commit type (e.g. "Features" or "Bug Fixes"), its description, its sub-category or None (e.g. "Project"),
		and whether it is a breaking change, marked by ``!``.
	Source:
		https://www.conventionalcommits.org/en/v1.0.0/

	>>> parse_commit_message("feat: Add new feature")
	('Features', 'Add new feature', None, False)
	>>> parse_commit_message("fix(API): Fix bug in endpoint")
	('Bug Fixes', 'Fix bug in endpoint', 'API', False)
	>>> parse_commit_message("feat!: Breaking change")
	('Features', 'Breaking change', None, True)
	>>> parse_commit_message("docs(README): Update documentation")
	('Documentation', 'Update documentation', 'README', False)
	>>> parse_commit_message("chore: Cleanup code")
	('Chores', 'Cleanup code', None, False)
	>>> parse_commit_message("refactor(core): Refactor module")
	('Code Refactoring', 'Refactor module', 'core', False)
	>>> parse_commit_message("No conventional format")
	('Other', 'No conventional format', None, False)
	>>> parse_commit_message("build!: Major build change")
	('Build System', 'Major build change', None, True)
	>>> parse_commit_message("wip: Work in progress")
	('Work in Progress', 'Work in progress', None, False)
	>>> parse_commit_message("unknown_type: Some description")
	('Unknowntype', 'Some description', None, False)
	>>> parse_commit_message("Merge branch 'main' of https://github.com/user/repo")
	('Other', "Merge branch 'main' of https://github.com/user/repo", None, False)
	>>> parse_commit_message("Update the README: Fix two typos")
	('Other', 'Update the README: Fix two typos', None, False)
	"""
	title: re.Match[str] | None = COMMIT_TITLE.match(message)
	if title is None:
		return "Other", message.strip(), None, False

	# Only the letters of the first type count, as in "feat/fix"
	commit_type: str = "".join(c for c in title[1].lower().split("/")[0] if c.isalpha())
	is_breaking: bool = "!" in message[:title.start(3)]
	return Cfg.COMMIT_TYPES.get(commit_type, commit_type.title()), title[3].strip(), title[2], is_breaking


def format_changelog(
	commits: list[tuple[str, str]],
	url_formatter: Callable[[str], str] | None = None,
	latest_tag_version: str | None = None,
	current_version: str | None = None,
	compare_url_formatter: Callable[[str, str], str] | None = None,
) -> str:
	""" Generate a changelog from a list of commits.

	Args:
		commits:               List of (sha, message) tuples
		url_formatter:         Function to format commit URLs.
			Takes a SHA and returns a URL string. If None, commits show only short SHA.
		latest_tag_version:    Start of the comparison link, passed as is to compare_url_formatter
		current_version:       End of the comparison link, passed as is to compare_url_formatter
		compare_url_formatter: Function to format comparison URL.
			Takes (old_version, new_version) and returns a URL string.
	Returns:
		Generated changelog in Markdown format
	"""
	# Group the lines of the commits by type, then by sub-category, keeping their order within each group
	groups: dict[str, dict[str | None, list[str]]] = {}
	for sha, message in commits:
		commit_type, desc, sub_category, is_breaking = parse_commit_message(message.split("\n")[0])
		link: str = f"[{sha[:7]}]({url_formatter(sha)})" if url_formatter else f"({sha[:7]})"
		groups.setdefault(commit_type, {}).setdefault(sub_category, []).append(f"{'[🚨] ' if is_breaking else ''}{desc} {link}\n")

	# Types follow COMMIT_TYPES with unknown ones after them, and scopes go alphabetically with the commits without one last
	ranks: dict[str, int] = {name: rank for rank, name in enumerate(Cfg.COMMIT_TYPES.values())}
	changelog: str = "## Changelog\n\n"
	for commit_type in sorted(groups, key=lambda x: (ranks.get(x, len(Cfg.COMMIT_TYPES)), x)):
		changelog += f"### {commit_type}\n"
		for sub_category in sorted(groups[commit_type], key=lambda x: (x is None, x or "")):
			prefix: str = f"- [{format_sub_category(sub_category)}] " if sub_category else "- "
			changelog += "".join(prefix + line for line in reversed(groups[commit_type][sub_category]))
		changelog += "\n"

	# Add the full changelog link if there is a latest tag and comparison URL formatter
	if latest_tag_version and current_version and compare_url_formatter:
		changelog += f"**Full Changelog**: {compare_url_formatter(latest_tag_version, current_version)}\n"
	return changelog


def format_sub_category(sub_category: str) -> str:
	""" A commit scope as the changelog shows it, every word capitalized without lowering any other letter.

	>>> format_sub_category("cd_utils"), format_sub_category("mlFlow")
	('Cd Utils', 'MlFlow')
	"""
	return " ".join(word[0].upper() + word[1:] for word in sub_category.replace("_", " ").split())


# Load credentials from file
@handle_error
def load_credentials(credentials_path: str) -> dict[str, Any]:
	""" Load credentials from a JSON or YAML file into a dictionary.

	Loads credentials from either a JSON or YAML file and returns them as a dictionary.
	The file must contain the required credentials in the appropriate format.

	Args:
		credentials_path: Path to the credentials file (.json or .yml)
	Returns:
		Dictionary containing the credentials

	Example JSON format:

	.. code-block:: json

		{
			"github": {
				"username": "Stoupy51",
				"api_key": "ghp_XXXXXXXXXXXXXXXXXXXXXXXXXX"
			},
			"gitlab": {
				"api_key": "glpat-XXXXXXXXXXXXXXXXXXXXXXXXXX",
				"url": "https://gitlab.com"  // Optional: can also be passed as parameter to upload_to_gitlab()
			}
		}

	Example YAML format:

	.. code-block:: yaml

		github:
			username: "Stoupy51"
			api_key: "ghp_XXXXXXXXXXXXXXXXXXXXXXXXXX"
		gitlab:
			api_key: "glpat-XXXXXXXXXXXXXXXXXXXXXXXXXX"
			url: "https://gitlab.com"  # Optional: can also be passed as parameter to upload_to_gitlab()
	"""
	# Get the absolute path of the credentials file
	warning(
		"Be cautious when loading credentials from external sources like this, "
		"as they might contain malicious code that could compromise your credentials without your knowledge"
	)
	credentials_path = clean_path(credentials_path)

	# Check if the file exists
	if not os.path.exists(credentials_path):
		raise FileNotFoundError(f"Credentials file not found at '{credentials_path}'")

	# Load the file if it's a JSON file
	if credentials_path.endswith(".json"):
		return json_load(credentials_path)

	# Else, load the file if it's a YAML file
	if credentials_path.endswith((".yml", ".yaml")):
		from msgspec import yaml
		with open(credentials_path) as f:
			return yaml.decode(f.read())

	# Else, raise an error
	else:
		raise ValueError("Credentials file must be .json or .yml format")

# Handle a response
def handle_response(response: "requests.Response", error_message: str) -> None:
	""" Handle a response from the API by raising an error if the response is not successful (status code not in 200-299).

	Args:
		response:      The response from the API
		error_message: The error message to raise if the response is not successful
	"""
	if response.status_code < 200 or response.status_code >= 300:
		import requests
		try:
			raise ValueError(f"{error_message}, response code {response.status_code} with response {response.json()}")
		except requests.exceptions.JSONDecodeError as e:
			raise ValueError(
				f"{error_message}, response code {response.status_code} with response {response.text!r}, headers {response.headers}"
			) from e

# Clean a version string
def clean_version(version: str, keep: str = "") -> str:
	""" Clean a version string

	Args:
		version: The version string to clean
		keep:    The characters to keep in the version string
	Returns:
		The cleaned version string

	>>> clean_version("v1.e0.zfezf0.1.2.3zefz")
	'1.0.0.1.2.3'
	>>> clean_version("v1.e0.zfezf0.1.2.3zefz", keep="v")
	'v1.0.0.1.2.3'
	>>> clean_version("v1.2.3b", keep="ab")
	'1.2.3b'
	"""
	return "".join(c for c in version if c in "0123456789." + keep)

# Convert a version string to a float
def version_to_float(version: str, *, error: bool = True) -> Any:
	""" Converts a version string into a float for comparison purposes.
	The version string is expected to follow the format of major.minor.patch.something_else....,
	where each part is separated by a dot and can be extended indefinitely.
	Supports pre-release suffixes with numbers: devN/dN (dev), aN (alpha), bN (beta), rcN/cN (release candidate).
	Ordering: 1.0.0 > 1.0.0rc2 > 1.0.0rc1 > 1.0.0b2 > 1.0.0b1 > 1.0.0a2 > 1.0.0a1 > 1.0.0dev1

	Args:
		version: The version string to convert. (e.g. "v1.0.0.1.2.3", "v2.0.0b2", "v1.0.0rc1")
		error:   Return None on error instead of raising an exception
	Returns:
		The float representation of the version. (e.g. 0)

	>>> version_to_float("v1.0.0")
	1.0
	>>> version_to_float("v1.0.0.1")
	1.000000001
	>>> version_to_float("v2.3.7")
	2.003007
	>>> version_to_float("v1.0.0.1.2.3")
	1.0000000010020031
	>>> version_to_float("v2.0") > version_to_float("v1.0.0.1")
	True
	>>> version_to_float("v2.0.0") > version_to_float("v2.0.0rc") > version_to_float("v2.0.0b")
	True
	>>> version_to_float("v2.0.0b") > version_to_float("v2.0.0a") > version_to_float("v2.0.0dev")
	True
	>>> version_to_float("v1.0.0b") > version_to_float("v1.0.0a")
	True
	>>> version_to_float("v1.0.0") > version_to_float("v1.0.0b")
	True
	>>> version_to_float("v3.0.0a") > version_to_float("v2.9.9")
	True
	>>> version_to_float("v1.2.3b") < version_to_float("v1.2.3")
	True
	>>> version_to_float("1.0.0") == version_to_float("v1.0.0")
	True
	>>> version_to_float("2.0.0.0.0.0.1b") > version_to_float("2.0.0.0.0.0.1a")
	True
	>>> version_to_float("2.0.0.0.0.0.1") > version_to_float("2.0.0.0.0.0.1b")
	True
	>>> version_to_float("v1.0.0rc") == version_to_float("v1.0.0c")
	True
	>>> version_to_float("v1.0.0c") > version_to_float("v1.0.0b")
	True
	>>> version_to_float("v1.0.0d") < version_to_float("v1.0.0a")
	True
	>>> version_to_float("v1.0.0dev") < version_to_float("v1.0.0a")
	True
	>>> version_to_float("v1.0.0dev") == version_to_float("v1.0.0d")
	True
	>>> version_to_float("v1.0.0rc2") > version_to_float("v1.0.0rc1")
	True
	>>> version_to_float("v1.0.0b2") > version_to_float("v1.0.0b1")
	True
	>>> version_to_float("v1.0.0a2") > version_to_float("v1.0.0a1")
	True
	>>> version_to_float("v1.0.0dev2") > version_to_float("v1.0.0dev1")
	True
	>>> version_to_float("v1.0.0") > version_to_float("v1.0.0rc2") > version_to_float("v1.0.0rc1")
	True
	>>> version_to_float("v1.0.0rc1") > version_to_float("v1.0.0b2")
	True
	>>> version_to_float("v1.0.0b1") > version_to_float("v1.0.0a2")
	True
	>>> version_to_float("v1.0.0a1") > version_to_float("v1.0.0dev2")
	True
	>>> version_to_float("5.9.2-SNAPSHOT+1006") > version_to_float("5.9.2-SNAPSHOT+1005")
	True
	>>> version_to_float("5.10.1-SNAPSHOT+1010") > version_to_float("5.9.2-SNAPSHOT+1005")
	True
	>>> versions = ["v1.0.0", "v1.0.0rc2", "v1.0.0rc1", "v1.0.0b2", "v1.0.0b1", "v1.0.0a2", "v1.0.0a1", "v1.0.0dev2", "v1.0.0dev1"]
	>>> sorted_versions = sorted(versions, key=version_to_float, reverse=True)
	>>> sorted_versions == versions
	True
	>>> version_to_float("v1.0.1") > version_to_float("v1.0.1rc1") > version_to_float("v1.0.1dev20260105") > version_to_float("v1.0.0")
	True
	"""
	try:
		# Check for pre-release suffixes and calculate suffix modifier
		# Suffixes are ordered from longest to shortest to avoid partial matches
		suffix_modifiers: dict[str, int] = {
			"dev": 4,  # dev is lowest
			"d": 4,    # d (dev) is lowest
			"a": 3,    # alpha
			"b": 2,    # beta
			"rc": 1,   # rc is highest pre-release
			"c": 1,    # c (release candidate)
		}
		suffix_type: int = 0  # 0 = no suffix, 1-4 = rc/c, b, a, dev/d
		suffix_number: int = 0

		# Check for suffixes with optional numbers
		for suffix, modifier in suffix_modifiers.items():
			if suffix in version:
				# Find the suffix position
				suffix_pos: int = version.rfind(suffix)
				after_suffix: str = version[suffix_pos + len(suffix):]

				# Check if there's a number after the suffix
				if after_suffix.isdigit():
					suffix_number = int(after_suffix)
					version = version[:suffix_pos]
				elif after_suffix == "":
					# Suffix at the end without number
					version = version[:suffix_pos]
				else:
					# Not a valid suffix match, continue searching
					continue

				# Found a valid suffix, set the type and break
				suffix_type = modifier
				break

		# Any run of non-digits separates two parts, so build metadata like "+1010" stays a lesser-weighted part of its own
		version_parts: list[str] = [part for part in re.split(r"[^0-9]+", version) if part]
		total: float = 0.0
		multiplier: float = 1.0

		# Iterate over the parts and add lesser and lesser weight to each part
		for part in version_parts:
			total += int(part) * multiplier
			multiplier /= 1_000

		# A pre-release sits between the version before its base and its base, rc=1 closest to the base and dev=4 furthest
		# So 1.0.1 > 1.0.1rc2 > 1.0.1rc1 > 1.0.1b2 > 1.0.1a2 > 1.0.1dev2 > 1.0.0
		if suffix_type > 0:
			last_part_weight: float = min(1e-6, max(multiplier * 1000, 1e-9))
			total -= (suffix_type * 1000 - min(suffix_number, 999)) / 5000 * last_part_weight

		return total
	except Exception as e:
		if error:
			raise ValueError(f"Invalid version string: '{version}'") from e
		return None

def tag_sort_key(tag: str) -> tuple[bool, float]:
	""" Key sorting tags by version, before which come the ones that do not start like a version.

	>>> sorted(["v1.10.0", "backup-2025", "v1.9.0"], key=tag_sort_key)
	['backup-2025', 'v1.9.0', 'v1.10.0']
	"""
	return re.match(r"v?\d", tag) is not None, version_to_float(tag)


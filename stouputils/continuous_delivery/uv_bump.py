""" ⬆️ Raise the minimum versions of a pyproject.toml to the latest ones every Python it supports can install. """

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import argparse
import re
import subprocess
import tomllib
from collections import defaultdict
from pathlib import Path

from ..config import StouputilsConfig as Cfg
from ..print.message import info
from .cd_utils import version_to_float

# Constants
MINIMUM_VERSION: re.Pattern[str] = re.compile(r"""(?<=["'])([\w.-]+)([^"';]*?>=\s*)([\w.!]+)""")
""" A quoted requirement up to its minimum version: the package, what stands between, the version. """


# Functions
def uv_bump_cli() -> None:
	""" Main entry point for command line usage, on the project of the current folder.

	.. code-block:: bash

		stouputils uv_bump
	"""
	argparse.ArgumentParser(
		prog="stouputils uv_bump",
		description="Raise every '>=' of pyproject.toml to the latest version that all the Pythons of 'requires-python' can install.",
	).parse_args()
	path: Path = Path("pyproject.toml")
	before: str = path.read_bytes().decode()

	subprocess.run(["uv", "lock", "--upgrade", "--quiet"], check=True)
	after: str = raise_minimums(before, path.with_name("uv.lock").read_text(encoding="utf-8"))
	if after == before:
		return info("Every minimum version is already the latest one possible")
	path.write_bytes(after.encode())

	# The lock file also holds the minimum versions
	subprocess.run(["uv", "lock", "--quiet"], check=True)
	pairs = zip(MINIMUM_VERSION.finditer(before), MINIMUM_VERSION.finditer(after), strict=True)
	changes: list[tuple[str, str, str]] = list(dict.fromkeys((old[1], old[3], new[3]) for old, new in pairs if old[3] != new[3]))
	name_width, old_width = (max(len(change[column]) for change in changes) for column in (0, 1))
	rows: list[str] = [
		f"  {Cfg.RESET}{name:<{name_width}}  {Cfg.GRAY}{old:>{old_width}}  ->  {highlight_change(old, new)}"
		for name, old, new in changes
	]
	return info("\n".join([f"Minimum versions raised: {len(changes)}", *rows]))


def highlight_change(old: str, new: str) -> str:
	""" Color a version from its first number that changed: red for the major one, yellow for the minor one, green after.

	>>> [highlight_change("1.9.1", new).replace("\\x1b", "") for new in ("2.0.0", "1.10.0", "1.9.2")]
	['[0m[91m2.0.0', '[0m1.[93m10.0', '[0m1.9.[92m2']
	"""
	numbers: list[str] = new.split(".")
	pairs = enumerate(zip(old.split("."), numbers, strict=False))
	kept: int = next((index for index, (before, after) in pairs if before != after), old.count(".") + 1)
	color: str = {0: Cfg.RED, 1: Cfg.YELLOW}.get(kept, Cfg.GREEN)
	return Cfg.RESET + "".join(f"{number}." for number in numbers[:kept]) + color + ".".join(numbers[kept:])


def raise_minimums(pyproject: str, lock: str) -> str:
	""" Raise each ``>=`` of a pyproject.toml to the version its uv.lock holds, every other character staying as it is.

	A package locked at several versions, one per range of Pythons, takes the lowest that is not under its current minimum.

	>>> lock = '''
	... package = [
	...     {name = "sphinx", version = "9.1.1"}, {name = "sphinx", version = "9.2.0"},
	...     {name = "myst-parser", version = "5.2.1"}, {name = "torch", version = "2.9.0+cu128"},
	... ]'''
	>>> raise_minimums('["sphinx>=9.0", "sphinx[lint] >= 9.1.5", "myst_parser>=5.1,<6", "torch>=2.8; os_name>=\\'nt\\'"]', lock)
	'["sphinx>=9.1.1", "sphinx[lint] >= 9.2.0", "myst_parser>=5.2.1,<6", "torch>=2.9.0; os_name>=\\'nt\\'"]'
	>>> raise_minimums('["myst-parser==5.1", "unknown>=1.0", "torch"]', lock)
	'["myst-parser==5.1", "unknown>=1.0", "torch"]'
	"""
	locked: dict[str, list[str]] = defaultdict(list)
	for package in tomllib.loads(lock)["package"]:
		# A minimum version takes no local part, such as the "+cu128" of PyTorch
		locked[package["name"]].append(package.get("version", "0").partition("+")[0])

	def raised(requirement: re.Match[str]) -> str:
		name, between, minimum = requirement.groups()
		versions: list[str] = locked[re.sub(r"[-_.]+", "-", name).lower()]
		allowed: list[str] = [version for version in versions if version_to_float(version) >= version_to_float(minimum)]
		return f"{name}{between}{min(allowed, key=version_to_float, default=minimum)}"

	return MINIMUM_VERSION.sub(raised, pyproject)


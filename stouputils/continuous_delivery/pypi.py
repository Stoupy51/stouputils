""" 📦 This module contains utilities for PyPI.
(Using build and twine packages)

- pypi_full_routine: Upload the most recent file(s) to PyPI after updating pip and building the package (using build and twine)
- pypi_full_routine_using_uv: Full build and publish routine using 'uv' command line tool

.. image:: https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/assets/continuous_delivery/pypi_module.gif
  :alt: stouputils pypi examples
"""

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import os
import subprocess
import sys
from collections.abc import Callable

from ..decorators import LogLevels, handle_error

# Constants
BUILD_ARGUMENTS: frozenset[str] = frozenset({
	"patch", "minor", "major", "none", "--no_bump", "--no-bump", "--publish", "--upload", "--help", "-h", "help"
})
""" Arguments ``stouputils build`` knows. """


def run_module(*command: str) -> int:
	""" Run a module of the current Python, such as ``run_module("pip", "--version")``, and give back its return code. """
	return subprocess.run([sys.executable, "-m", *command], check=False).returncode

def update_pip_and_required_packages() -> int:
	""" Update pip and required packages.
	Returns:
		Return code of the subprocess.run call.
	"""
	return run_module("pip", "install", "--upgrade", "pip", "setuptools", "build", "twine", "pkginfo", "packaging")

def build_package() -> int:
	""" Build the package.
	Returns:
		Return code of the subprocess.run call.
	"""
	return run_module("build")

def upload_package(repository: str, filepath: str) -> int:
	""" Upload the package to PyPI.

	Args:
		repository: Repository to upload to.
		filepath:   Path to the file to upload.
	Returns:
		Return code of the subprocess.run call.
	"""
	return run_module("twine", "upload", "--verbose", "-r", repository, filepath)

@handle_error(message="Error while doing the pypi full routine", error_log=LogLevels.ERROR_TRACEBACK)
def pypi_full_routine(
	repository: str,
	dist_directory: str,
	last_files: int = 1,
	endswith: str = ".tar.gz",

	update_all_function: Callable[[], int] = update_pip_and_required_packages,
	build_package_function: Callable[[], int] = build_package,
	upload_package_function: Callable[[str, str], int] = upload_package,
) -> None:
	""" Upload the most recent file(s) to PyPI after updating pip and required packages and building the package.

	Args:
		repository:              Repository to upload to.
		dist_directory:          Directory to upload from.
		last_files:              Number of most recent files to upload. Defaults to 1.
		endswith:                End of the file name to upload. Defaults to ".tar.gz".
		update_all_function:     Function to update pip and required packages.
			Defaults to :func:`update_pip_and_required_packages`.
		build_package_function:  Function to build the package.
			Defaults to :func:`build_package`.
		upload_package_function: Function to upload the package.
			Defaults to :func:`upload_package`.
	Returns:
		Return code of the command.
	"""
	if update_all_function() != 0:
		raise Exception("Error while updating pip and required packages")

	if build_package_function() != 0:
		raise Exception("Error while building the package")

	# Get list of tar.gz files in dist directory sorted by modification time
	files: list[str] = sorted(
		[x for x in os.listdir(dist_directory) if x.endswith(endswith)],    # Get list of tar.gz files in dist directory
		key=lambda x: os.path.getmtime(f"{dist_directory}/{x}"),            # Sort by modification time
		reverse=True                                                        # Sort in reverse order
	)

	# Upload the most recent file(s)
	for file in files[:last_files]:
		if upload_package_function(repository, f"{dist_directory}/{file}") != 0:
			raise Exception(f"Error while uploading '{file}'")

def pypi_full_routine_using_uv() -> None:
	""" Full build and publish routine using 'uv' command line tool.

	Steps:
		1. Increment version in pyproject.toml (patch by default, or 'minor' or 'major' when passed as last argument)
		2. Build the package using 'uv build'
		3. Upload the most recent file to PyPI using 'uv publish', only when '--publish' is passed
	"""
	# Show help message if '--help', '-h', or 'help' is passed
	if any(arg in sys.argv for arg in ("--help", "-h", "help")):
		from ..config import StouputilsConfig as Cfg
		separator: str = "─" * 60
		print(f"""
{Cfg.CYAN}{separator}{Cfg.RESET}
{Cfg.CYAN}stouputils {Cfg.GREEN}build{Cfg.RESET} - Build and publish package to PyPI using 'uv'
{Cfg.CYAN}{separator}{Cfg.RESET}
{Cfg.CYAN}Usage:{Cfg.RESET} stouputils build [options] [patch|minor|major]

{Cfg.CYAN}Options:{Cfg.RESET}
  {Cfg.GREEN}patch|minor|major|none {Cfg.RESET} Version increment type (default: patch)
  {Cfg.GREEN}--no_bump              {Cfg.RESET} Skip version increment
  {Cfg.GREEN}--publish              {Cfg.RESET} Upload to PyPI
  {Cfg.GREEN}--help, -h, help       {Cfg.RESET} Show this help message
{Cfg.CYAN}{separator}{Cfg.RESET}
""".strip())
		return

	# Increment version in pyproject.toml
	if "--no-bump" not in sys.argv and "--no_bump" not in sys.argv:
		increment: str = next((arg for arg in reversed(sys.argv) if arg in ("patch", "minor", "major", "none")), "patch")
		if increment != "none" and run_module("uv", "version", "--bump", increment, "--frozen") != 0:
			raise Exception("Error while incrementing version using 'uv version'")

	# Build the package using 'uv build'
	import shutil
	shutil.rmtree("dist", ignore_errors=True)
	if run_module("uv", "build") != 0:
		raise Exception("Error while building the package using 'uv build'")

	# Upload the most recent file to PyPI using 'uv publish'
	if ("--upload" in sys.argv or "--publish" in sys.argv) and run_module("uv", "publish") != 0:
		raise Exception("Error while publishing the package using 'uv publish'")


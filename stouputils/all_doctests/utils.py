"""
This module is used to run all the doctests for all the modules in a given directory.

- :py:func:`.launch_tests` - Main function to launch tests for all modules in the given directory.
- :py:func:`test_module_with_progress` - Test a module with testmod and measure the time taken with progress printing.

.. image:: https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/assets/all_doctests_module.svg
  :alt: stouputils all_doctests examples
"""

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import re
from typing import TYPE_CHECKING

from ..ctx.measure_time import MeasureTime
from ..print.message import progress

if TYPE_CHECKING:
	from doctest import TestResults
	from types import ModuleType

# Constants
SHELL_BLOCK: re.Pattern[str] = re.compile(
	r"^([ \t]*)\.\. code-block:: (?:bash|console|sh|shell)\n(?:\1[ \t]+.*\n|[ \t]*\n)*", re.MULTILINE,
)
""" Shell commands shown in a docstring, up to the first line that is not indented under their directive. """


# Functions
def without_shell_blocks(docstring: str) -> str:
	""" The docstring with blank lines for its shell commands, since a ``>>>`` in them belongs to a file they write.

	>>> without_shell_blocks(".. code-block:: bash\\n\\n\\t>>> f(\\n\\n>>> 1 + 1\\n2\\n")
	'\\n\\n\\n\\n>>> 1 + 1\\n2\\n'
	"""
	return SHELL_BLOCK.sub(lambda block: "\n" * block.group().count("\n"), docstring)


# Main program
def test_module_with_progress(module: "ModuleType", separator: str) -> "TestResults":
	""" Test a module with testmod and measure the time taken with progress printing.

	Args:
		module:    Module to test
		separator: Separator string for alignment in output
	Returns:
		The results of the tests
	"""
	# Imported here, as doctest brings pdb and asyncio, a third of the time the whole package takes to import
	from doctest import DocTestFinder, DocTestParser, DocTestRunner, Example

	class PythonOnlyParser(DocTestParser):
		def parse(self, string: str, name: str = "<string>") -> list[str | Example]:
			return super().parse(without_shell_blocks(string), name)

	runner = DocTestRunner()
	with MeasureTime(print_func=progress, message=f"Testing module '{module.__name__}' {separator}took"):
		for test in DocTestFinder(parser=PythonOnlyParser(), exclude_empty=False).find(module, module.__name__):
			runner.run(test)
	return runner.summarize()


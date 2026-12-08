""" Rules on the text of a file: the length of a Python source. """

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
from collections.abc import Iterator

from .rules import CheckConfig, Violation


# Functions
def text_errors(suffix: str, text: str, config: CheckConfig) -> Iterator[Violation]:
	""" Violations of the rules on the text of a file, by its suffix: the length of a ``.py``.

	>>> config = CheckConfig(file_max_lines=3)
	>>> [(v.line, v.rule) for v in text_errors(".py", "a = 1\\n" * 4, config)]
	[(1, 'long-file')]
	>>> [(v.line, v.rule) for v in text_errors(".py", "a = 1\\n" * 3, config)], list(text_errors(".json", "{}\\n" * 4, config))
	([], [])
	"""
	if suffix == ".py" and (lines := len(text.rstrip("\r\n").splitlines())) > config.file_max_lines:
		yield Violation(1, "long-file", f"{lines} lines, the limit is {config.file_max_lines}, split it by what each part does")


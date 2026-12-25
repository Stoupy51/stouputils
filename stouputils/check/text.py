""" Rules on the text of a file: the length of a Python source and the words that tell the history of the code. """

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import re
from collections.abc import Iterable, Iterator
from io import StringIO

from .rules import CheckConfig, Violation

# Constants
NARRATIVE_WORDS: re.Pattern[str] = re.compile(
	r"\b(?:no\s+longer|previously|formerly|anymore|used\s+to\s+be|nowadays|was\s+changed|has\s+been\s+changed)\b", re.IGNORECASE,
)
""" Words that tell how the code came to be instead of what it is, as whole words and whatever their case. """

CODE_FENCE: re.Pattern[str] = re.compile(r"\s*(?:```|~~~)")
""" Line opening or closing a fenced code block of a Markdown file. """

# Functions
def file_lines(text: str) -> list[str]:
	""" The lines of a file as Python and editors number them, while ``str.splitlines`` also counts what follows a form feed.

	>>> file_lines("a\\r\\nb\\x0cc\\n"), "a\\r\\nb\\x0cc\\n".splitlines()
	(['a', 'b\\x0cc'], ['a', 'b', 'c'])
	"""
	return [line.removesuffix("\n") for line in StringIO(text, newline=None)]


def text_errors(suffix: str, text: str, config: CheckConfig) -> Iterator[Violation]:
	""" Violations of the rules on the text of a file, by its suffix: the length of a ``.py``, the history words of a ``.md``.

	>>> config = CheckConfig(file_max_lines=3)
	>>> [(v.line, v.rule) for v in text_errors(".py", "a = 1\\n" * 4, config)]
	[(1, 'long-file')]
	>>> [(v.line, v.rule) for v in text_errors(".py", "a = 1\\n" * 3, config)], list(text_errors(".json", "{}\\n" * 4, config))
	([], [])
	>>> [(v.line, v.rule) for v in text_errors(".md", "# Title\\n\\nIt is no longer used.\\n", config)]
	[(3, 'narrative-words')]
	"""
	if suffix == ".py" and (lines := len(file_lines(text.rstrip("\r\n")))) > config.file_max_lines:
		yield Violation(1, "long-file", f"{lines} lines, the limit is {config.file_max_lines}, split it by what each part does")
	if suffix == ".md":
		yield from narrative_errors(markdown_prose(text))


def markdown_prose(text: str) -> Iterator[tuple[int, str]]:
	""" Every line of a Markdown file outside its fenced code blocks, with its number.

	>>> list(markdown_prose("one\\n```\\ncode\\n```\\ntwo\\n~~~\\nmore\\n"))
	[(1, 'one'), (5, 'two')]
	"""
	fenced: bool = False
	for number, line in enumerate(file_lines(text), start=1):
		if CODE_FENCE.match(line):
			fenced = not fenced
		elif not fenced:
			yield number, line


def narrative_errors(lines: Iterable[tuple[int, str]]) -> Iterator[Violation]:
	""" Words telling the history of the code, reported at their line.

	>>> found = narrative_errors([(1, "Wraps a socket."), (2, "It NO LONGER retries, and used to be slow.")])
	>>> [(v.line, v.message.split(" tells")[0]) for v in found]
	[(2, "'NO LONGER'"), (2, "'used to be'")]
	>>> list(narrative_errors([(1, "A helper used to parse, a previous value, the state formerly kept")]))[0].line
	1
	>>> list(narrative_errors([(1, "A helper used to parse input, with preview and anymorex.")]))
	[]
	"""
	for number, text in lines:
		for found in NARRATIVE_WORDS.finditer(text):
			yield Violation(number, "narrative-words", f"{found.group()!r} tells the history of the code, write what it is")


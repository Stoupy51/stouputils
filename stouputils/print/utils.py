
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import re
import time
from typing import Any

from .common import PrintMemory


# Utility functions
def remove_colors(text: str) -> str:
	r""" Remove the colors from a text.
	See :py:func:`remove_ansi` to remove all ANSI escape sequences

	>>> remove_colors("\x1b[91mHello\x1b[0m")
	'Hello'
	>>> remove_colors("\x1b[1m\x1b[95mBold Magenta Text\x1b[0m")
	'Bold Magenta Text'
	>>> remove_colors("No colors here")
	'No colors here'
	>>> remove_colors("\x1b[91mRed\x1b[0m and \x1b[92mGreen\x1b[0m")
	'Red and Green'

	Other ANSI escape codes (e.g., cursor movement) are not removed since they are not colors:
	>>> remove_colors("Line 1\x1b[1ALine 2 \x1b[31mRed Text\x1b[0m")
	'Line 1\x1b[1ALine 2 Red Text'
	"""
	return remove_ansi(text, pattern=r'\x1b\[[0-9;]*m')


def remove_ansi(text: str, pattern: str = r'\x1b\[[0-?]*[ -/]*[@-~]') -> str:
	r""" Remove all ANSI escape sequences from a text.
	See :py:func:`remove_colors` to remove only color codes.

	>>> remove_ansi("\x1b[91mHello\x1b[0m")
	'Hello'
	>>> remove_ansi("\x1b[1m\x1b[95mBold Magenta Text\x1b[0m")
	'Bold Magenta Text'
	>>> remove_ansi("No ANSI here")
	'No ANSI here'
	>>> remove_ansi("\x1b[91mRed\x1b[0m and \x1b[92mGreen\x1b[0m")
	'Red and Green'
	>>> remove_ansi("Line 1\x1b[1ALine 2")
	'Line 1Line 2'
	>>> remove_ansi("Hello\x1b[2JWorld")
	'HelloWorld'
	"""
	return re.sub(pattern, '', text)

def is_same_print(*args: Any, **kwargs: Any) -> bool:
	""" Checks if the current print call shows the same text as the previous one.

	>>> values = [1]
	>>> is_same_print(values), is_same_print(values), values.append(2), is_same_print(values)
	(False, True, None, False)
	"""
	shown: tuple[str, ...] = (*map(str, args), str(kwargs))
	if shown == PrintMemory.previous_args_kwards:
		PrintMemory.nb_values += 1
		return True
	PrintMemory.previous_args_kwards = shown
	PrintMemory.nb_values = 1
	return False

def current_time() -> str:
	""" Get the current time as "HH:MM:SS" if less than 24 hours since import, else "YYYY-MM-DD HH:MM:SS" """
	# If the import time is more than 24 hours, return the full datetime
	if (time.time() - PrintMemory.import_time) > (24 * 60 * 60):
		return time.strftime("%Y-%m-%d %H:%M:%S")
	return time.strftime("%H:%M:%S")


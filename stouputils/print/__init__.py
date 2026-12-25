"""
🖨️ This module provides utility functions for printing messages with different levels of importance.

If a message is printed multiple times, it will be displayed as "(xN) message"
where N is the number of times the message has been printed.

The module also includes a :py:func:`~color_formatting.colored` function, which colors text in the Python 3.14 style:
file paths, line numbers and function names in magenta, and exception names in bold magenta.
All functions have their colored counterparts with a 'c' suffix (e.g., :py:func:`infoc`, :py:func:`debugc`, etc.)

.. code-block:: python

	import stouputils as stp

	# The same message several times in a row shows once, with (x3)
	for _ in range(3):
		stp.info("Downloading", "dataset.zip")

	# One function per level, each with its own color
	stp.debug("Cache hit for", "model.pt")
	stp.suggestion("Pass num_workers=8 to load faster")
	stp.progress("Epoch 3/10 done")
	stp.warning("Learning rate looks high")
	# exit=True would also stop the program
	stp.error("Checkpoint not found", exit=False)

	# Describe any value: its type, its size and its content
	stp.whatisit({"lr": 0.1})

	# The "c" versions highlight exception names, line numbers and file paths
	stp.infoc("ValueError raised in load_data() at line 42 of ./train.py")

.. image:: https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/assets/print_module.svg
  :alt: Terminal output of the example, each level in its own color
"""

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
from .color_formatting import (
	colored as colored,
	format_colored as format_colored,
)
from .colorizer import (
	WordColorizer as WordColorizer,
)
from .common import (
	BAR_FORMAT as BAR_FORMAT,
	BLUE as BLUE,
	BOLD as BOLD,
	CYAN as CYAN,
	GREEN as GREEN,
	LINE_UP as LINE_UP,
	MAGENTA as MAGENTA,
	RED as RED,
	RESET as RESET,
	YELLOW as YELLOW,
	PrintMemory as PrintMemory,
	enable_terminal_colors as enable_terminal_colors,
)
from .debugging import (
	breakpoint as breakpoint,
	breakpointc as breakpointc,
	describe_value as describe_value,
	first_attribute_entry as first_attribute_entry,
	value_metadata as value_metadata,
	whatisit as whatisit,
	whatisitc as whatisitc,
)
from .message import (
	alt_debug as alt_debug,
	alt_debugc as alt_debugc,
	debug as debug,
	debugc as debugc,
	error as error,
	errorc as errorc,
	info as info,
	infoc as infoc,
	progress as progress,
	progressc as progressc,
	suggestion as suggestion,
	suggestionc as suggestionc,
	warning as warning,
	warningc as warningc,
)
from .output_stream import (
	LINE_TOKENS_RE as LINE_TOKENS_RE,
	LINEUP_RE as LINEUP_RE,
	REDRAW_CHECKPOINT_SECONDS as REDRAW_CHECKPOINT_SECONDS,
	LineState as LineState,
	TeeMultiOutput as TeeMultiOutput,
	TeeTarget as TeeTarget,
)
from .progress_tqdm import (
	bars_aside as bars_aside,
	bytes_progress as bytes_progress,
	progress_bar as progress_bar,
)
from .utils import (
	current_time as current_time,
	is_same_print as is_same_print,
	remove_ansi as remove_ansi,
	remove_colors as remove_colors,
)

# Test the print functions
if __name__ == "__main__":
	import time

	from ..config import StouputilsConfig as Cfg

	info("Hello", "World")
	time.sleep(0.5)
	info("Hello", "World")
	time.sleep(0.5)
	info("Hello", "World")
	time.sleep(0.5)
	info("Not Hello World !")
	time.sleep(0.5)
	info("Hello", "World")
	time.sleep(0.5)
	info("Hello", "World")

	# All remaining print functions
	alt_debug("Hello", "World")
	debug("Hello", "World")
	suggestion("Hello", "World")
	progress("Hello", "World")
	warning("Hello", "World")
	error("Hello", "World", exit=False)
	whatisit("Hello")
	whatisit("Hello", "World")
	info("Test gray", color=Cfg.GRAY)
	info("Test light gray", color=Cfg.LIGHT_GRAY)
	info("Test reset", color=Cfg.RESET)
	info("Test bold", color=Cfg.BOLD)
	info("Test black", color=Cfg.BLACK)
	info("Test white", color=Cfg.WHITE)

	# Test whatisit with different types
	import numpy as np
	print()
	whatisitc(
		123,
		"Hello World",
		[1, 2, 3, 4, 5],
		np.array([[1, 2, 3], [4, 5, 6]]),
		{"a": 1, "b": 2},
	)


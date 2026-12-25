
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import sys
import time

from ..config import StouputilsConfig as Cfg

# Backwards compatibility for constants
RESET: str      = Cfg.RESET
RED: str        = Cfg.RED
GREEN: str      = Cfg.GREEN
YELLOW: str     = Cfg.YELLOW
BLUE: str       = Cfg.BLUE
MAGENTA: str    = Cfg.MAGENTA
CYAN: str       = Cfg.CYAN
LINE_UP: str    = Cfg.LINE_UP
BOLD: str       = Cfg.BOLD
BAR_FORMAT: str = Cfg.BAR_FORMAT

# Enable colors on Windows 10 terminal if applicable
def enable_terminal_colors() -> None:
	""" Make the Windows console read color codes, which every other terminal does by itself. """
	if sys.platform == "win32" and any(stream and stream.isatty() for stream in (sys.stdout, sys.stderr)):
		import ctypes
		from ctypes import wintypes
		enable_virtual_terminal_processing: int = 0x4
		kernel32 = ctypes.WinDLL("kernel32")
		kernel32.GetStdHandle.restype = wintypes.HANDLE
		for stdout_or_stderr in (-11, -12):
			handle = wintypes.HANDLE(kernel32.GetStdHandle(stdout_or_stderr))
			mode = wintypes.DWORD()
			if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
				kernel32.SetConsoleMode(handle, mode.value | enable_virtual_terminal_processing)
enable_terminal_colors()

# Shared memory for print functions
class PrintMemory:
	""" Class to store shared variables for print functions. """
	previous_args_kwards: tuple[str, ...] = ()
	""" Store the text of the previous print call's args and kwargs for comparison in is_same_print() """
	nb_values: int = 1
	""" Count how many times the same value has been printed in a row for is_same_print() """
	import_time: float = time.time()
	""" Store the import time to determine how to format timestamps in current_time() """



# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import sys
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, NoReturn, TextIO

from ..config import StouputilsConfig as Cfg

if TYPE_CHECKING:
	from tqdm import tqdm


# Bar of a work that is not a loop over items
@contextmanager
def bytes_progress(total: int, desc: str) -> "Generator[tqdm[NoReturn]]":
	""" Progress bar of a work counted in bytes, which tells at what time it ends and is moved by its ``update`` method.

	It goes away at the end, and where the output is not a terminal, such as a log, it prints its state once a minute.
	"""
	from tqdm.auto import tqdm
	terminal: bool = sys.stderr.isatty()
	with tqdm(
		total=total, desc=Cfg.MAGENTA + desc, bar_format=Cfg.BAR_FORMAT.replace("{remaining}", "{remaining}, ends at {eta:%H:%M}"),
		unit="B", unit_scale=True, unit_divisor=1024, leave=False, miniters=1, mininterval=0.1 if terminal else 60.0,
		# On a terminal, the least delay is enough to skip the first drawing, whose end time is not known yet
		delay=1e-9 if terminal else 60.0,
	) as bar:
		yield bar

	# A bar drawn under another one leaves the cursor at the end of its line, where the next message would start
	if terminal:
		with tqdm.get_lock():  # pyright: ignore[reportUnknownMemberType]
			sys.stderr.write("\r")

# Room for a message among the bars
@contextmanager
def bars_aside(file: TextIO) -> Generator[None]:
	""" Take the bars of every thread off the terminal while something is written to it, then draw them again below. """
	# Only looked up, as a program without any bar must not wait for tqdm to be imported
	tqdm_module = sys.modules.get("tqdm.std")
	if tqdm_module is None or not (hasattr(file, "isatty") and file.isatty()):
		yield
		return
	with tqdm_module.tqdm.external_write_mode(file=file):
		yield

# Colored for loop function
def progress_bar[T](
	iterable: Iterable[T],
	desc: str = "Processing",
	color: str = Cfg.MAGENTA,
	bar_format: str = Cfg.BAR_FORMAT,
	*,
	ascii: bool = False,
	smooth_tqdm: bool = True,
	**kwargs: Any
) -> Iterator[T]:
	""" Function to iterate over a list with a colored TQDM progress bar like the other functions in this module.

	Args:
		iterable:    List to iterate over
		desc:        Description of the function execution displayed in the progress bar
		color:       Color of the progress bar (Defaults to ::attr::MAGENTA)
		bar_format:  Format of the progress bar (Defaults to ::attr::BAR_FORMAT)
		ascii:       Whether to use ASCII or Unicode characters for the progress bar (Defaults to False)
		smooth_tqdm: Whether to enable smooth progress bar updates by setting miniters=1 and mininterval=0.0 (Defaults to True)
		**kwargs:    Additional arguments to pass to the TQDM progress bar

	Yields:
		Each item of the iterable
	>>> import time
	>>> for i in progress_bar(range(10), desc="Time sleeping loop"):
	...     time.sleep(0.01)  # doctest: +SKIP
	>>> # Time sleeping loop: 100%|██████████████████| 10/10 [ 95.72it/s, 00:00<00:00]
	"""
	if bar_format == Cfg.BAR_FORMAT:
		bar_format = bar_format.replace(Cfg.MAGENTA, color)
	desc = color + desc

	if smooth_tqdm:
		kwargs.setdefault("mininterval", 0.0)
		try:
			total = len(iterable) # pyright: ignore[reportArgumentType]
			import shutil
			width = shutil.get_terminal_size().columns
			kwargs.setdefault("miniters", max(1, total // width))
		except (TypeError, OSError):
			kwargs.setdefault("miniters", 1)

	from tqdm.auto import tqdm
	yield from tqdm(iterable, desc=desc, bar_format=bar_format, ascii=ascii, **kwargs)


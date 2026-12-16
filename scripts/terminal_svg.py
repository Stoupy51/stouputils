""" Run the Python or bash code block right above each demo image and render the code with what the terminal shows as an animated SVG.

Run it with ``uv run --with pyte --with pygments --with "fonttools[woff]" scripts/terminal_svg.py [name]...``
when a demo or the log format changes, adding ``--with "pywinpty; sys_platform == 'win32'"`` on Windows.
The mlflow demo also needs ``--with mlflow`` and ``MLFLOW_DISABLE_AGENT_HINT=1``, which keeps MLflow's install hint out of the image.
Naming SVGs (``print_module``) rewrites only those, the others keep their bytes.
"""

# winpty and the pygments lexer submodules ship no type stubs
# pyright: reportMissingTypeStubs=false

# Imports
import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from xml.sax.saxutils import escape, unescape

import pyte
from demos import DEMOS, gallery_html
from pygments import highlight
from pygments.formatters import TerminalTrueColorFormatter
from pygments.lexer import Lexer
from pygments.lexers.python import PythonLexer
from pygments.lexers.shell import BashLexer

from stouputils.applications.automatic_docs.sphinx.highlighting import VSCodeDarkPlusStyle, VSCodeSemanticFilter

# Constants
ROOT: Path = Path(__file__).resolve().parent.parent
COLUMNS: int = 120
ROWS: int = 200
""" Tall enough that a demo never scrolls, the SVG is cropped to the rows actually used. """
FONT_URL: str = "https://cdnjs.cloudflare.com/ajax/libs/firacode/6.2.0/woff2/FiraCode-Regular.woff2"
FONT_SIZE: float = 14
CHAR_WIDTH: float = FONT_SIZE * 0.6
LINE_HEIGHT: float = FONT_SIZE * 1.45
BASELINE: float = FONT_SIZE * 1.05
PADDING: float = 12
TITLE_BAR: float = 32
MIN_LOG_LINE_SECONDS: float = 0.35
""" Least delay between a log line (``[INFO 12:00:00] ...``) and the frame before it, so a burst of logs reads one by one. """
MIN_FRAME_SECONDS: float = 0.05
""" Other output closer than this to the frame before it joins that frame, so a report or a fast progress bar shows at once. """
PAUSE_SECONDS: float = 2.5
""" Time the written code stays alone on screen before the output of its run. """
ANSI_ESCAPE: re.Pattern[bytes] = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
TEMP_PATH: re.Pattern[bytes] = re.compile(rb"[A-Za-z]:[^\s'\"]*?tmp[a-z0-9_]{8}")
""" Absolute path of a folder made by tempfile, from its drive to its random name. """
HEREDOC: re.Pattern[str] = re.compile(r"^cat > (?P<name>\S+) <<'EOF'\n(?P<body>.*?)^EOF\n", re.M | re.S)
""" A file the demo writes with a heredoc, shown as already written rather than typed. """
RULE_CELL: str = ""
""" Placeholder of a whole row, drawn by render_row as the rule between the files and the terminal. """
RULE_COLOR: str = "#3c3c3c"
RULE_Y: float = LINE_HEIGHT / 2 - BASELINE
MUTED_SGR: str = "\x1b[38;2;133;133;133m"
PROMPT_SGR: str = "\x1b[38;2;13;188;121m"
DEFAULT_SGR: str = "\x1b[39m"
CODE_BLOCK: re.Pattern[str] = re.compile(
	r"^```(?P<markdown_language>python|bash)\n(?P<markdown>.*?)^```"
	r"|^(?P<indent>[ \t]*)\.\. code-block:: (?P<rst_language>python|bash)\n\n(?P<rst>(?:(?P=indent)[ \t]+[^\n]*\n|[ \t]*\n)+)",
	re.M | re.S,
)
BACKGROUND: str = "#1e1e1e"
FOREGROUND: str = "#cccccc"
PALETTE: dict[str, str] = {
	"black": "#000000", "red": "#cd3131", "green": "#0dbc79", "brown": "#e5e510",
	"blue": "#2472c8", "magenta": "#bc3fbc", "cyan": "#11a8cd", "white": "#e5e5e5",
	"brightblack": "#666666", "brightred": "#f14c4c", "brightgreen": "#23d18b", "brightbrown": "#f5f543",
	"brightblue": "#3b8eea", "brightmagenta": "#d670d6", "brightcyan": "#29b8db", "brightwhite": "#e5e5e5",
}
""" VS Code's default dark terminal theme, keyed by pyte color names. """
README: Path = ROOT / "README.md"
GALLERY_PATTERN: re.Pattern[str] = re.compile(r"<!-- gallery:start -->.*?<!-- gallery:end -->", re.S)
""" Gallery block of the README, between two HTML comments that GitHub and Sphinx both hide. """

# Classes
@dataclass(frozen=True)
class Frame:
	start: float
	lines: tuple[str, ...]
	""" SVG markup of each screen row down to the last non-empty one. """

# Functions
def main() -> None:
	with tempfile.TemporaryDirectory() as folder:
		font: Path = Path(folder) / "FiraCode-Regular.woff2"
		urllib.request.urlretrieve(FONT_URL, font)
		for demo in [demo for demo in DEMOS if any(name in demo.svg for name in sys.argv[1:] or [""])]:
			text: str = (ROOT / demo.source).read_text(encoding="utf-8")
			*_, block = CODE_BLOCK.finditer(text[:text.index(demo.svg)])
			language: str = block["markdown_language"] or block["rst_language"]
			code: str = block["markdown"] or textwrap.dedent(block["rst"])
			frames: list[Frame] = to_frames(demo_chunks(code, language))
			(ROOT / demo.svg).write_text(render(frames, demo.title, font), encoding="utf-8")
			print(f"{demo.svg}: {len(frames)} frames")
	update_readme()

def update_readme() -> None:
	""" Rewrite the gallery block of the README from DEMOS, the rest of the file stays as it is. """
	block: str = f"<!-- gallery:start -->\n{gallery_html()}\n<!-- gallery:end -->"
	README.write_text(GALLERY_PATTERN.sub(block, README.read_text(encoding="utf-8")), encoding="utf-8")

def demo_chunks(code: str, language: str) -> list[tuple[float, bytes]]:
	""" The files and commands of the demo as already written, then the output of running them after a pause. """
	output: list[tuple[float, bytes]] = record(code, language)
	return [(0.0, show_demo(code, language).encode())] + [(PAUSE_SECONDS + at, data) for at, data in output]

def split_demo(code: str, language: str) -> tuple[list[tuple[str, str]], list[str]]:
	""" Files the demo shows as already written, and the terminal lines that run them, comments left out. """
	if language == "python":
		return [("example.py", code)], ["python example.py"]
	files: list[tuple[str, str]] = [(match["name"], match["body"]) for match in HEREDOC.finditer(code)]
	commands: list[str] = [line for line in HEREDOC.sub("", code).splitlines() if line.strip() and not line.startswith("#")]
	return files, commands

def show_demo(code: str, language: str) -> str:
	""" Each file in Python colours with its line numbers under its name, a rule, then each command after a prompt. """
	files, commands = split_demo(code, language)
	python_lexer: Lexer = PythonLexer(stripnl=False, filters=[VSCodeSemanticFilter()])
	shell_lexer: Lexer = BashLexer()
	formatter: TerminalTrueColorFormatter[str] = TerminalTrueColorFormatter(style=VSCodeDarkPlusStyle)
	lines: list[str] = []
	for name, body in files:
		lines += [name, numbered(body, python_lexer, formatter), ""]
	lines.append(RULE_CELL * COLUMNS)
	lines += [f"{PROMPT_SGR}${DEFAULT_SGR} " + highlight(command, shell_lexer, formatter).rstrip("\n") for command in commands]
	return "\r\n".join(lines).replace("\n", "\r\n") + "\r\n"

def numbered(body: str, lexer: Lexer, formatter: TerminalTrueColorFormatter[str]) -> str:
	""" Highlighted lines of a file, each one preceded by its line number in muted colour. """
	code_lines: list[str] = highlight(body.expandtabs(4), lexer, formatter).rstrip("\n").split("\n")
	width: int = len(str(len(code_lines)))
	return "\r\n".join(f"{MUTED_SGR}{number:>{width}}{DEFAULT_SGR}  {text}" for number, text in enumerate(code_lines, start=1))

def record(code: str, language: str) -> list[tuple[float, bytes]]:
	""" Run the code in a terminal and return its output chunks with their time since launch, in seconds. """
	with tempfile.TemporaryDirectory() as folder:
		script: Path = Path(folder) / ("example.py" if language == "python" else "demo.sh")
		script.write_text(code, encoding="utf-8")
		interpreter: str = sys.executable if language == "python" else shutil.which(language) or language
		command: list[str] = [interpreter, str(script)]
		chunks, status = read_windows(command, folder) if sys.platform == "win32" else read_posix(command, folder)
		if status:
			print(f"Exit code {status}, check the SVG shows what the demo means to")
		return [(at, anonymise(data)) for at, data in chunks]

def anonymise(data: bytes) -> bytes:
	""" Replaces the temporary folders and the home folder of the machine, which a public image must not show. """
	home: str = str(Path.home())
	data = TEMP_PATH.sub(b"demo", data)
	return data.replace(home.encode(), b"~").replace(home.replace("\\", "/").encode(), b"~")

def read_posix(command: list[str], folder: str) -> tuple[list[tuple[float, bytes]], int | None]:
	""" Run the command in a POSIX pseudo-terminal, the only kind the standard library offers. """
	if sys.platform == "win32":
		raise OSError("POSIX pseudo-terminals do not exist on Windows")
	import fcntl
	import pty
	import struct
	import termios

	master, slave = pty.openpty()
	fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLUMNS, 0, 0))
	process = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave, cwd=folder)
	os.close(slave)
	start: float = time.monotonic()
	chunks: list[tuple[float, bytes]] = []
	while True:
		try:
			data: bytes = os.read(master, 65536)
		except OSError:  # EIO once every process holding the terminal has exited
			break
		chunks.append((time.monotonic() - start, data))
	os.close(master)
	return chunks, process.wait()

def read_windows(command: list[str], folder: str) -> tuple[list[tuple[float, bytes]], int | None]:
	""" Run the command in a Windows pseudo-console (ConPTY) through pywinpty, the Windows counterpart of a POSIX pty. """
	from winpty import PtyProcess  # Windows only, the package is not installed elsewhere

	process = PtyProcess.spawn(command, cwd=folder, dimensions=(ROWS, COLUMNS), env={**os.environ, "PYTHONUTF8": "1"})  # pyright: ignore[reportUnknownMemberType]
	start: float = time.monotonic()
	chunks: list[tuple[float, bytes]] = []
	while True:
		try:
			data: str = process.read(65536)
		except EOFError:
			break
		chunks.append((time.monotonic() - start, data.encode()))
	return chunks, process.wait()

def to_frames(chunks: list[tuple[float, bytes]]) -> list[Frame]:
	""" Replay the output in a terminal emulator, one frame per chunk and per log line, paced by MIN_LOG_LINE_SECONDS. """
	screen = pyte.Screen(COLUMNS, ROWS)
	stream = pyte.ByteStream(screen)
	frames: list[Frame] = []
	for start, data in chunks:
		for piece in data.splitlines(keepends=True):
			stream.feed(piece)
			lines: tuple[str, ...] = screen_lines(screen)
			if frames and lines == frames[-1].lines:
				continue
			is_log_line: bool = ANSI_ESCAPE.sub(b"", piece).lstrip(b"\r").startswith(b"[")
			add_frame(frames, start, lines, is_log_line=is_log_line)
	return frames

def add_frame(frames: list[Frame], start: float, lines: tuple[str, ...], *, is_log_line: bool) -> None:
	""" Append a frame, or replace the last one when this output comes too soon after it to be read apart. """
	if frames and not is_log_line and start < frames[-1].start + MIN_FRAME_SECONDS:
		frames[-1] = replace(frames[-1], lines=lines)
		return
	least: float = MIN_LOG_LINE_SECONDS if is_log_line else 0
	frames.append(Frame(start=max(start, frames[-1].start + least) if frames else start, lines=lines))

def screen_lines(screen: pyte.Screen) -> tuple[str, ...]:
	rows: list[str] = [render_row(screen.buffer[y]) for y in range(screen.cursor.y + 1)]
	while rows and not rows[-1]:
		rows.pop()
	return tuple(rows)

def render_row(row: dict[int, pyte.screens.Char]) -> str:
	""" SVG text elements of one screen row, one per run of characters sharing a style. """
	cells: list[pyte.screens.Char] = [row[x] for x in range(COLUMNS)]
	if all(cell.data == RULE_CELL for cell in cells):
		return f'<rect y="{RULE_Y:.1f}" width="{COLUMNS * CHAR_WIDTH:.1f}" height="1" fill="{RULE_COLOR}"/>'
	return text_row(cells)

def text_row(cells: list[pyte.screens.Char]) -> str:
	""" SVG text elements of one screen row, one per run of characters sharing a style. """
	while cells and cells[-1].data == " ":
		cells.pop()
	elements: list[str] = []
	x: int = 0
	while x < len(cells):
		end: int = x + 1
		while end < len(cells) and (cells[end].fg, cells[end].bold) == (cells[x].fg, cells[x].bold):
			end += 1
		text: str = "".join(cell.data for cell in cells[x:end]).replace(" ", "\N{NO-BREAK SPACE}")
		fill: str = PALETTE.get(cells[x].fg, FOREGROUND if cells[x].fg == "default" else f"#{cells[x].fg}")
		weight: str = ' font-weight="bold"' if cells[x].bold else ""
		elements.append(
			f'<text x="{x * CHAR_WIDTH:.1f}" textLength="{(end - x) * CHAR_WIDTH:.1f}" fill="{fill}"{weight}>{escape(text)}</text>'
		)
		x = end
	return "".join(elements)

def render(frames: list[Frame], title: str, font: Path) -> str:
	""" One SVG where every frame sits below the previous one and a stepped animation slides them through the window once. """
	frame_height: float = max(len(frame.lines) for frame in frames) * LINE_HEIGHT
	width: float = COLUMNS * CHAR_WIDTH + 2 * PADDING
	height: float = TITLE_BAR + frame_height + PADDING
	duration: float = frames[-1].start

	symbols: dict[str, str] = {}
	film: list[str] = []
	for index, frame in enumerate(frames):
		for y, line in enumerate(frame.lines):
			if line:
				symbol: str = symbols.setdefault(line, f"l{len(symbols)}")
				film.append(f'<use href="#{symbol}" y="{index * frame_height + y * LINE_HEIGHT + BASELINE:.1f}"/>')
	keyframes: str = "".join(
		f"{100 * frame.start / duration:.3f}%{{transform:translateY({-index * frame_height:.1f}px)}}"
		for index, frame in enumerate(frames)
	)
	shown: str = title + "".join(unescape(re.sub(r"<[^>]+>", "", line)) for line in symbols)
	return "".join([
		f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.1f} {height:.1f}"',
		f' font-family="Fira Code, monospace" font-size="{FONT_SIZE}"><style>',
		f"@font-face{{font-family:'Fira Code';src:url(data:font/woff2;base64,{subset_font(font, shown)}) format('woff2')}}",
		f".film{{animation:play {duration:.2f}s step-end forwards}}@keyframes play{{{keyframes}}}",
		"@media (prefers-reduced-motion:reduce){",
		f".film{{animation:none;transform:translateY({-(len(frames) - 1) * frame_height:.1f}px)}}}}</style><defs>",
		*(f'<g id="{symbol}">{line}</g>' for line, symbol in symbols.items()),
		f'<clipPath id="screen"><rect width="{width - 2 * PADDING:.1f}" height="{frame_height:.1f}"/></clipPath></defs>',
		f'<rect width="{width:.1f}" height="{height:.1f}" rx="8" fill="{BACKGROUND}" stroke="#ffffff30"/>',
		'<circle cx="20" cy="16" r="6" fill="#ff5f57"/>',
		'<circle cx="40" cy="16" r="6" fill="#febc2e"/>',
		'<circle cx="60" cy="16" r="6" fill="#28c840"/>',
		f'<text x="{width / 2:.1f}" y="21" fill="#999999" text-anchor="middle">{escape(title)}</text>',
		f'<g transform="translate({PADDING} {TITLE_BAR})" clip-path="url(#screen)"><g class="film">{"".join(film)}</g></g>',
		"</svg>\n",
	])

def subset_font(font: Path, text: str) -> str:
	""" Base64 WOFF2 of the font reduced to the characters of the text, without the ligatures that turn ``...`` into one glyph. """
	output: Path = font.with_suffix(".subset.woff2")
	subprocess.run(
		[
			sys.executable, "-m", "fontTools.subset", font, f"--text={text}",
			"--layout-features=", "--flavor=woff2", f"--output-file={output}",
		],
		check=True,
	)
	return base64.b64encode(output.read_bytes()).decode()


if __name__ == "__main__":
	main()


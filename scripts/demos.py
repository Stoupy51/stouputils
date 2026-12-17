""" Terminal demos of the documentation, grouped by the question a visitor comes with, read by the README and the docs. """

# Imports
import re
from dataclasses import dataclass
from pathlib import Path


# Classes
@dataclass(frozen=True)
class Theme:
	name: str
	intro: str
	""" Tab label of the gallery, and what the tab is about. """

@dataclass(frozen=True)
class Demo:
	source: str
	svg: str
	title: str
	summary: str
	""" What the visitor learns from the picture, in one sentence under it. """
	theme: Theme
	tab: str
	""" Label of its sub-tab in the docs index, short enough to fit in a tab bar. """

# Constants
DOCS_URL: str = "https://stoupy51.github.io/stouputils/latest/"
RAW_URL: str = "https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/"
GALLERY_PATTERN: re.Pattern[str] = re.compile(r"<!-- gallery:start -->.*?<!-- gallery:end -->", re.S)
""" Gallery block of the README, between two HTML comments that GitHub and Sphinx both hide. """
QUICK_START: Theme = Theme(
	name="Quick start",
	intro=(
		"Most scripts print to a terminal and hope for the best. The picture below is one script with the output "
		"this library gives it: colors, timings and a progress bar, with nothing to configure first."
	),
)
LOGS: Theme = Theme(
	name="Logs",
	intro=(
		"When a run goes wrong, the logs are the only witness. Make them readable at a glance: colors, timestamps, "
		"repeated lines folded into a counter, and a copy in a file when the run has to be kept."
	),
)
FILES: Theme = Theme(
	name="Files",
	intro=(
		"Scripts that move files tend to fail halfway, and nobody notices until later. The helpers report"
		"progress as they go, keep backups small and bounded, and move folders without breaking the programs that "
		"expect them in the old place."
	),
)
SPEED: Theme = Theme(
	name="Speed",
	intro=(
		"Your machine has more cores than your script uses, and one hanging call can take the whole run with it. "
		"These calls spread the work across the cores, isolate risky code in its own process, and report what the "
		"machine really gives you."
	),
)
RELIABILITY: Theme = Theme(
	name="Reliability",
	intro=(
		"Long runs fail on the one call nobody tested. Retries and warnings keep the run alive through a bad minute, "
		"and locks stop two processes from overwriting each other's work."
	),
)
DATA: Theme = Theme(
	name="Data",
	intro=(
		"Most data work is the same few chores, repeated in every project. These helpers cover the ones that keep "
		"coming back: removing duplicates, thinning metric curves, cropping images, and tracking what a training run costs."
	),
)
QUALITY: Theme = Theme(
	name="Quality",
	intro=(
		"Code quality slips quietly, one merge at a time. Each check makes a slip loud: style rules ruff cannot "
		"express, every doctest, types checked at runtime, and the exact versions a bug report needs."
	),
)
SHIP: Theme = Theme(
	name="Ship",
	intro=(
		"A release is a dozen small steps, and nobody runs them in the same order twice. These tools run them in "
		"order, and the last step puts the program on a user's machine."
	),
)
THEMES: tuple[Theme, ...] = (QUICK_START, LOGS, FILES, SPEED, RELIABILITY, DATA, QUALITY, SHIP)
DEMOS: list[Demo] = [
	Demo(
		source="README.md",
		svg="assets/quick_start.svg",
		title="Quick start",
		summary=(
			"Your script explains itself as it runs: each step timed, "
			"each warning in yellow, each long loop with a bar that moves."
		),
		theme=QUICK_START,
		tab="Quick start",
	),
	Demo(
		source="stouputils/print/__init__.py",
		svg="assets/print_module.svg",
		title="stouputils.print",
		summary=(
			"A run that fails at 3 a.m. should say where and why. "
			"Each call prints its level and time, and whatisit shows what a value holds."
		),
		theme=LOGS,
		tab="Print",
	),
	Demo(
		source="stouputils/print/color_formatting.py",
		svg="assets/colored.svg",
		title="stp.colored()",
		summary="Your eye should land on the line that matters. Numbers and file paths light up, and the rest stays quiet.",
		theme=LOGS,
		tab="Colored",
	),
	Demo(
		source="stouputils/ctx/__init__.py",
		svg="assets/ctx_module.svg",
		title="stouputils.ctx",
		summary=(
			"Keep the noise where it belongs: one block's logs go to a file, "
			"a chatty library goes silent, and a suspect block gets timed."
		),
		theme=LOGS,
		tab="Context",
	),
	Demo(
		source="stouputils/io/redirect.py",
		svg="assets/copytree_with_progress.svg",
		title="stp.copytree_with_progress()",
		summary=(
			"Copying in silence leaves you guessing whether it froze. "
			"A progress bar follows each file, so you always know how far along it is."
		),
		theme=FILES,
		tab="Copy",
	),
	Demo(
		source="stouputils/io/redirect.py",
		svg="assets/redirect_folder.svg",
		title="stp.redirect_folder()",
		summary=(
			"Out of space on your system drive? Move the folder to another disk, "
			"and the programs that expect it in the old place keep working."
		),
		theme=FILES,
		tab="Redirect",
	),
	Demo(
		source="stouputils/backup/__init__.py",
		svg="assets/backup_module.svg",
		title="stouputils.backup",
		summary=(
			"Back up every night without filling the disk. Each backup keeps only what changed, "
			"and the oldest ones are merged or removed past your limit."
		),
		theme=FILES,
		tab="Backup",
	),
	Demo(
		source="stouputils/archive/__init__.py",
		svg="assets/archive_module.svg",
		title="stouputils.archive",
		summary=(
			"A zip that refuses to open is a lost afternoon. "
			"Zip a folder, or recover what can still be read from a damaged archive."
		),
		theme=FILES,
		tab="Archive",
	),
	Demo(
		source="stouputils/io/__init__.py",
		svg="assets/io_module.svg",
		title="stouputils.io",
		summary="Load a config or a dataset in one line, and write it back just as easily.",
		theme=FILES,
		tab="JSON, CSV",
	),
	Demo(
		source="stouputils/parallel/__init__.py",
		svg="assets/parallel_module.svg",
		title="stouputils.parallel",
		summary=(
			"Your loop runs one item at a time while the other cores sit idle. "
			"Map it over threads or processes, with a progress bar that says how long to wait."
		),
		theme=SPEED,
		tab="Parallel",
	),
	Demo(
		source="stouputils/parallel/subprocess.py",
		svg="assets/run_in_subprocess.svg",
		title="stp.run_in_subprocess()",
		summary=(
			"Some code crashes, leaks memory or hangs. Run it in a child process, "
			"and your program gets the result or the error back and carries on."
		),
		theme=SPEED,
		tab="Subprocess",
	),
	Demo(
		source="stouputils/system.py",
		svg="assets/system_module.svg",
		title="stouputils.system",
		summary=(
			"A container can hand you 2 CPUs on a machine with 32. "
			"Ask for the limit that applies to this process, not the one the hardware advertises."
		),
		theme=SPEED,
		tab="System",
	),
	Demo(
		source="stouputils/decorators/__init__.py",
		svg="assets/decorators_module.svg",
		title="stouputils.decorators",
		summary="Add one line to a flaky call and it retries itself. Add another and a crash becomes a warning, so the run survives.",
		theme=RELIABILITY,
		tab="Decorators",
	),
	Demo(
		source="stouputils/lock/__init__.py",
		svg="assets/lock_module.svg",
		title="stouputils.lock",
		summary="Two jobs writing the same file is how data gets lost. A lock makes them wait their turn, first come, first served.",
		theme=RELIABILITY,
		tab="Lock",
	),
	Demo(
		source="stouputils/image/__init__.py",
		svg="assets/image_module.svg",
		title="stouputils.image",
		summary="Crop the empty border off an image, or turn a stack of frames into a GIF in one call.",
		theme=DATA,
		tab="Images",
	),
	Demo(
		source="stouputils/collections/__init__.py",
		svg="assets/collections_module.svg",
		title="stouputils.collections",
		summary="The chores you rewrite in every project: removing duplicates, building a registry, upserting rows into a dataframe.",
		theme=DATA,
		tab="Collections",
	),
	Demo(
		source="stouputils/compression/__init__.py",
		svg="assets/compression_module.svg",
		title="stouputils.compression",
		summary=(
			"A metric logged at every step can reach millions of points. "
			"Thinning keeps the shape of the curve and drops the points that add nothing."
		),
		theme=DATA,
		tab="Curves",
	),
	Demo(
		source="stouputils/mlflow/__init__.py",
		svg="assets/mlflow_module.svg",
		title="stouputils.mlflow",
		summary=(
			"A training run slows down with no clear cause. "
			"Log the CPU, memory and I/O of the process and its children next to your metrics, "
			"so the slowdown has numbers beside it."
		),
		theme=DATA,
		tab="MLflow",
	),
	Demo(
		source="stouputils/check/__init__.py",
		svg="assets/check_module.svg",
		title="stouputils.check",
		summary=(
			"A style rule nobody remembers gets broken in the next merge. "
			"Enforce the rules ruff cannot express, and see the line of each violation."
		),
		theme=QUALITY,
		tab="Check",
	),
	Demo(
		source="stouputils/typing/__init__.py",
		svg="assets/typing_module.svg",
		title="stouputils.typing",
		summary=(
			"Type hints do not check themselves at runtime. "
			"Check generic types when it matters, and turn your objects into JSON without writing the converter."
		),
		theme=QUALITY,
		tab="Typing",
	),
	Demo(
		source="stouputils/all_doctests/__init__.py",
		svg="assets/all_doctests_module.svg",
		title="stouputils.all_doctests",
		summary="Examples in docstrings go stale without a warning. Run every doctest of the project in one go, module after module.",
		theme=QUALITY,
		tab="Doctests",
	),
	Demo(
		source="stouputils/version_pkg.py",
		svg="assets/version_pkg_module.svg",
		title="stouputils.version_pkg",
		summary="A bug report without versions is half a report. Print your package and its dependencies as a tree, ready to paste.",
		theme=QUALITY,
		tab="Versions",
	),
	Demo(
		source="stouputils/continuous_delivery/__init__.py",
		svg="assets/continuous_delivery_module.svg",
		title="stouputils.continuous_delivery",
		summary="The changelog you never wrote, built from the commits you did. Then the release goes to GitHub, GitLab or PyPI.",
		theme=SHIP,
		tab="Release",
	),
	Demo(
		source="stouputils/continuous_delivery/pyproject.py",
		svg="assets/increment_version_from_pyproject.svg",
		title="stp.increment_version_from_pyproject()",
		summary="Bump the version in pyproject.toml in one call, so the release never ships the old number.",
		theme=SHIP,
		tab="Version",
	),
	Demo(
		source="stouputils/installer/__init__.py",
		svg="assets/installer_module.svg",
		title="stouputils.installer",
		summary=(
			"Your users should not need a README to install your tool. "
			"Point it at a URL, and the program lands on the PATH, "
			"on Windows or Linux."
		),
		theme=SHIP,
		tab="Install",
	),
]

# Functions
def join_last_words(text: str) -> str:
	""" Keeps the last two words together, so a wrapped line never ends on a lone word. """
	head, _, last = text.rpartition(" ")
	return f"{head}\N{NO-BREAK SPACE}{last}" if head else text

def doc_url(source: str) -> str:
	""" Reference page of the module a demo comes from, the README demo links to the home page. """
	if source == "README.md":
		return DOCS_URL
	*package, name = Path(source).with_suffix("").parts
	anchor: str = "" if name == "__init__" else f"#module-{'.'.join([*package, name])}"
	return f"{DOCS_URL}modules/{'.'.join(package)}.html{anchor}"

def gallery_readme() -> str:
	""" One lead demo per theme at its natural width, then a link to the documentation for every demo. """
	leads: list[Demo] = [next(demo for demo in DEMOS if demo.theme == theme) for theme in THEMES]
	blocks: list[str] = [
		"\n\n".join([
			f"### {lead.theme.name}",
			join_last_words(lead.theme.intro),
			f"[![{lead.title}]({RAW_URL}{lead.svg})]({doc_url(lead.source)})",
			f"**`{lead.title}`**\n\n{join_last_words(lead.summary)}",
		])
		for lead in leads
	]
	return "\n\n".join([*blocks, f"All {len(DEMOS)} demos are in the [documentation]({DOCS_URL})."])

def gallery_markdown() -> str:
	""" Tabs of the docs index: a tab per theme, with a sub-tab per demo when a theme has several. """
	themes: list[str] = []
	for theme in THEMES:
		demos: list[Demo] = [demo for demo in DEMOS if demo.theme == theme]
		entries: list[str] = [
			"\n\n".join([
				f"**`{demo.title}`**\n\n{join_last_words(demo.summary)}",
				f'```{{raw}} html\n<div style="overflow-x: auto"><a href="{doc_url(demo.source)}">'
				f'<img src="{RAW_URL}{demo.svg}" alt="{demo.title}" style="max-width: none"></a></div>\n```',
			])
			for demo in demos
		]
		sub_tabs: list[str] = [
			"\n\n".join([f":::{{tab-item}} {demo.tab}", entry, ":::"]) for demo, entry in zip(demos, entries, strict=True)
		]
		body: list[str] = entries if len(demos) == 1 else ["::::{tab-set}", *sub_tabs, "::::"]
		themes.append("\n\n".join([f":::::{{tab-item}} {theme.name}", join_last_words(theme.intro), *body, ":::::"]))
	return "\n\n".join(["::::::{tab-set}", *themes, "::::::", ""])


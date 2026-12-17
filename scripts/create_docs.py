
# Imports
import re
import sys
from pathlib import Path

from demos import GALLERY_PATTERN, gallery_markdown

import stouputils.applications.automatic_docs as app
from stouputils.applications.automatic_docs.sphinx.index_page import generate_index_md
from stouputils.io.path import get_root_path

# Constants
QUICK_START: re.Pattern[str] = re.compile(r"^## 🚀 Quick start\n.*?(?=^### 💻 From the command line)", re.M | re.S)
""" The README Quick start, whose first gallery tab shows the same script and output. """
FEATURES: re.Pattern[str] = re.compile(r"^## 🎬 Features in action\n.*?(?=^## )", re.M | re.S)
""" The gallery section of the README, moved above the command line section. """
COMMANDS: str = "### 💻 From the command line"

# Functions
def generate_index(readme_path: str, index_path: str, project: str) -> None:
	""" The README home page, with its gallery as tabs above the command line section. """
	generate_index_md(readme_path=readme_path, index_path=index_path, project=project)
	index: Path = Path(index_path)
	text: str = GALLERY_PATTERN.sub(gallery_markdown(), index.read_text(encoding="utf-8"))
	gallery: list[str] = FEATURES.findall(text)
	text = QUICK_START.sub("", FEATURES.sub("", text)).replace("(#-quick-start)", "(#-features-in-action)")
	index.write_text(text.replace(COMMANDS, gallery[0] + "## 💻 From the command line"), encoding="utf-8")

# Update documentation
if __name__ == "__main__":

	version: str | None = None
	if len(sys.argv) == 2:
		version = sys.argv[1]
	elif len(sys.argv) == 1:
		pass
	else:
		raise ValueError("Usage: python create_docs.py [version]")

	# Update documentation
	app.sphinx_docs(
		root_path=get_root_path(__file__, go_up=1),
		project="stouputils",
		author="Stoupy",
		copyright="2027, Stoupy",
		html_logo="https://avatars.githubusercontent.com/u/35665974",
		html_favicon="https://avatars.githubusercontent.com/u/35665974",
		github_user="Stoupy51",
		github_repo="stouputils",
		html_theme="breeze",
		autodoc_mock_imports=["mlflow", "polars", "mypy", "uv"],
		version=version,
		skip_undocumented=True,
		external_links=["https://discord.gg/anxzu6rA9F", "https://pypi.org/project/stouputils/"],
		generate_index_function=generate_index,
	)


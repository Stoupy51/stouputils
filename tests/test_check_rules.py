""" The rules of ``stouputils check`` on files: long files, history words and mutable dataclasses, and how a project silences them. """
# Imports
import subprocess
from pathlib import Path

import pytest

import stouputils as stp


# Functions
def found(path: Path, content: str, **settings: object) -> list[tuple[int, str]]:
	path.write_text(content, encoding="utf-8")
	return [(violation.line, violation.rule) for violation in stp.check_file(path, stp.CheckConfig(**settings))]  # pyright: ignore[reportArgumentType]


def test_a_file_over_the_limit_is_reported_once_at_line_1(tmp_path: Path) -> None:
	assert found(tmp_path / "big.py", "x = 1\n" * 7 + "\n", file_max_lines=5) == [(1, "long-file")]
	assert found(tmp_path / "ok.py", "x = 1\n" * 5 + "\n", file_max_lines=5) == []


def test_lines_are_numbered_as_editors_do(tmp_path: Path) -> None:
	""" A byte order mark comes before the first one, and a form feed is part of its line. """
	source: str = 'x = 1\n\x0c\n\x0c\ny = """\n    text\n"""\nz = 1\n  # Indented\n\n'
	assert found(tmp_path / "a.py", source) == [(8, "tab-indentation")]
	(tmp_path / "bom.py").write_text("x = 1\n\n", encoding="utf-8-sig")
	assert stp.check_file(tmp_path / "bom.py", stp.CheckConfig()) == []


def test_a_folder_gives_its_files_with_and_without_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	for name in ("é.py", "ignored.py", ".gitignore"):
		(tmp_path / name).write_text("ignored.py\n")
	subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
	assert {path.name for path in stp.expand_paths([tmp_path])} == {"é.py", ".gitignore"}
	monkeypatch.setenv("PATH", str(tmp_path))
	assert {path.name for path in stp.expand_paths([tmp_path])} == {"é.py", "ignored.py"}


def test_a_long_file_is_frozen_by_a_comment_or_per_file_ignores(tmp_path: Path) -> None:
	body: str = "x = 1\n" * 7 + "\n"
	assert found(tmp_path / "a.py", "# stouputils: ignore[long-file]\n" + body, file_max_lines=5) == []
	assert found(tmp_path / "b.py", "x = 1  # stp: ignore[long-file]\n" + body, file_max_lines=5) == []
	assert found(tmp_path / "c.py", body, file_max_lines=5, per_file_ignores={"c.py": ["long-file"]}) == []


def test_the_comment_freezing_a_long_file_is_reported_once_the_file_is_short(tmp_path: Path) -> None:
	short: str = "# stouputils: ignore[long-file]\nx = 1\n\n"
	assert found(tmp_path / "short.py", short, file_max_lines=5) == [(1, "unused-ignore")]


def test_history_words_are_found_in_comments_and_docstrings(tmp_path: Path) -> None:
	source: str = (
		"# It is no longer needed\n"
		"def f() -> None:\n"
		"\t''' Previously a loop, formerly two. '''\n"
		"\tx = 1  # Nowadays a constant\n"
		"\ty = 'anymore'\n\n"
	)
	assert found(tmp_path / "a.py", source) == [(line, "narrative-words") for line in (1, 3, 3, 4)]


def test_plain_used_to_and_run_time_states_are_left_alone_or_silenced(tmp_path: Path) -> None:
	assert found(tmp_path / "a.py", "# A helper used to parse input, with a preview\nx = 1\n\n") == []
	silenced: str = "# The parent is no longer listening  # stp: ignore[narrative-words]\nx = 1\n\n"
	assert found(tmp_path / "b.py", silenced) == []
	docstring: str = "def f() -> None:\n\t''' It no longer waits.\n\t'''  # stp: ignore[narrative-words]\n\n"
	assert found(tmp_path / "c.py", docstring) == []


def test_markdown_lines_are_checked_outside_code_fences(tmp_path: Path) -> None:
	text: str = "\nIt was changed last year.\n\n```python\n# no longer here\n```\n\nIt is NOWADAYS fine.\n\n"
	assert found(tmp_path / "a.md", text) == [(2, "narrative-words"), (8, "narrative-words")]
	assert found(tmp_path / "b.md", text, per_file_ignores={"*.md": ["narrative-words"]}) == []


def test_a_dataclass_is_frozen_or_says_what_changes_its_fields(tmp_path: Path) -> None:
	bare: str = "from dataclasses import dataclass\n\n@dataclass\nclass A:\n\tx: int\n\n"
	assert found(tmp_path / "a.py", bare) == [(3, "mutable-dataclass")]
	assert found(tmp_path / "b.py", bare.replace("@dataclass\n", "@dataclass(frozen=True)\n")) == []
	assert found(tmp_path / "c.py", bare.replace("@dataclass\n", "# Counted up by every call\n@dataclass(slots=True)\n")) == []
	assert found(tmp_path / "d.py", bare.replace("@dataclass\n", "@dataclass(frozen=False)\n")) == [(3, "mutable-dataclass")]


def test_a_mutable_dataclass_is_silenced_on_its_decorator(tmp_path: Path) -> None:
	source: str = "from dataclasses import dataclass\n\n@dataclass  # stp: ignore[mutable-dataclass]\nclass A:\n\tx: int\n\n"
	assert found(tmp_path / "a.py", source) == []
	whole_file: str = "# stouputils: ignore[mutable-dataclass]\n" + source.replace("  # stp: ignore[mutable-dataclass]", "")
	assert found(tmp_path / "b.py", whole_file) == []


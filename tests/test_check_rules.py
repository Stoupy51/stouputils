""" The rules of ``stouputils check`` on files: long files, history words and mutable dataclasses, and how a project silences them. """
# Imports
from pathlib import Path

import stouputils as stp


# Functions
def found(path: Path, content: str, **settings: object) -> list[tuple[int, str]]:
	path.write_text(content, encoding="utf-8")
	return [(violation.line, violation.rule) for violation in stp.check_file(path, stp.CheckConfig(**settings))]  # pyright: ignore[reportArgumentType]


def test_a_file_over_the_limit_is_reported_once_at_line_1(tmp_path: Path) -> None:
	assert found(tmp_path / "big.py", "x = 1\n" * 7 + "\n", file_max_lines=5) == [(1, "long-file")]
	assert found(tmp_path / "ok.py", "x = 1\n" * 5 + "\n", file_max_lines=5) == []


def test_a_long_file_is_frozen_by_a_comment_or_per_file_ignores(tmp_path: Path) -> None:
	body: str = "x = 1\n" * 7 + "\n"
	assert found(tmp_path / "a.py", "# stouputils: ignore[long-file]\n" + body, file_max_lines=5) == []
	assert found(tmp_path / "b.py", "x = 1  # stp: ignore[long-file]\n" + body, file_max_lines=5) == []
	assert found(tmp_path / "c.py", body, file_max_lines=5, per_file_ignores={"c.py": ["long-file"]}) == []


def test_the_comment_freezing_a_long_file_is_reported_once_the_file_is_short(tmp_path: Path) -> None:
	short: str = "# stouputils: ignore[long-file]\nx = 1\n\n"
	assert found(tmp_path / "short.py", short, file_max_lines=5) == [(1, "unused-ignore")]


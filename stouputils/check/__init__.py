''' 🧹 Style rules that ruff cannot express, checked on text files and Python sources.

Each rule of :data:`~rules.RULES` can be left out with ``ignore``, and the limits tuned, in ``pyproject.toml``:

.. code-block:: toml

	[tool.stouputils.check]
	ignore = ["tab-indentation", "space-alignment"]
	final-newlines = { ".py" = 1, ".json" = 1 }
	initial-newlines = { ".md" = 1, ".mcfunction" = 1 }
	docstring-max-lines = 20
	per-file-ignores = { "tests/**" = ["long-comment"] }

In a Python file, ``# stp: ignore[rule]`` silences its own line, or the multi-line string it closes,
and ``# stouputils: ignore[rule]`` the whole file.

.. code-block:: bash

	# Write a Python file with a few style problems
	cat > area.py <<'EOF'
	# Rounded to 5 decimals
	PI = 3.14159

	def area(radius: float) -> float:
		""" Area of a disk, radius in metres. """
		# Area of a disk,
		# in square metres,
		# rounded to 2 places
		return round(PI * radius ** 2, 2)
	EOF

	# List what the style rules find in it
	stouputils check area.py

.. image:: https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/assets/check_module.svg
  :alt: Terminal output of the example, each violation with its line
'''

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
from .cli import (
	BANNED_CHARACTERS as BANNED_CHARACTERS,
	check_cli as check_cli,
	check_file as check_file,
	expand_paths as expand_paths,
)
from .python import (
	CLAUSE_BOUNDARY as CLAUSE_BOUNDARY,
	CLAUSE_ENDINGS as CLAUSE_ENDINGS,
	CONTROL_FLOW as CONTROL_FLOW,
	EXAMPLES_HEADER as EXAMPLES_HEADER,
	LAYOUT_TOKENS as LAYOUT_TOKENS,
	NEW_ITEM as NEW_ITEM,
	SPAN_DELIMITERS as SPAN_DELIMITERS,
	STRANDED_FRAGMENT as STRANDED_FRAGMENT,
	SUPPRESSION as SUPPRESSION,
	TYPED_ARGUMENT as TYPED_ARGUMENT,
	bound_names as bound_names,
	code_block_indent as code_block_indent,
	comment_errors as comment_errors,
	constant_errors as constant_errors,
	directive_lines as directive_lines,
	docstring_errors as docstring_errors,
	docstring_layout_errors as docstring_layout_errors,
	indentation_errors as indentation_errors,
	is_docstring as is_docstring,
	is_mutable_dataclass as is_mutable_dataclass,
	mutable_dataclass_errors as mutable_dataclass_errors,
	paragraph_errors as paragraph_errors,
	paragraphs as paragraphs,
	python_errors as python_errors,
	split_spans as split_spans,
	statement_blocks as statement_blocks,
	statements as statements,
	strands_fragment as strands_fragment,
	string_content_lines as string_content_lines,
	suppression_from_comment as suppression_from_comment,
	suppressions as suppressions,
	tab_aligned_lines as tab_aligned_lines,
)
from .rules import (
	RULES as RULES,
	CheckConfig as CheckConfig,
	Suppression as Suppression,
	Violation as Violation,
)
from .text import (
	CODE_FENCE as CODE_FENCE,
	NARRATIVE_WORDS as NARRATIVE_WORDS,
	file_lines as file_lines,
	markdown_prose as markdown_prose,
	narrative_errors as narrative_errors,
	text_errors as text_errors,
)


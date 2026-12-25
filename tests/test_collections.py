""" Tables updated row by row, and registries that refuse a name. """
# Imports
from typing import Any

import pytest

import stouputils as stp


# Functions
def test_an_entry_without_its_key_replaces_no_row() -> None:
	polars: Any = pytest.importorskip("polars")
	table = stp.upsert_in_dataframe(polars.DataFrame({"id": [1, 2], "value": ["a", "b"]}), {"value": "c"}, primary_keys=["id"])
	assert table["value"].to_list() == ["a", "b", "c"]


def test_an_empty_table_keeps_its_columns() -> None:
	polars: Any = pytest.importorskip("polars")
	empty = polars.DataFrame(schema={"id": polars.Int64, "value": polars.String})
	assert stp.upsert_in_dataframe(empty, {"id": 1}, primary_keys=["id"]).columns == ["id", "value"]


def test_a_refused_registration_leaves_nothing_behind() -> None:
	registry = stp.Registry[int](taken=0)
	with pytest.raises(KeyError):
		registry.register(name="new", aliases=["taken"])(1)
	assert registry == {"taken": 0}


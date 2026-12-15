"""Broken input: a clear LoadError, never a crash with a raw traceback type."""

import pytest

from plotlab.loaders import LoadError, load_file


@pytest.mark.parametrize(
    "name, message",
    [
        ("broken_empty.dat", "is empty"),
        ("broken_binary.dat", "binary file"),
        ("broken_not_parquet.parquet", "as a Parquet file"),
        ("broken_no_numbers.txt", "Could not find a table of numbers"),
        ("does_not_exist.csv", "File not found"),
    ],
)
def test_broken_file_message(fx, name, message):
    with pytest.raises(LoadError, match=message):
        load_file(fx(name))


def test_missing_parquet(fx):
    with pytest.raises(LoadError, match="File not found"):
        load_file(fx("nope.parquet"))


def test_folder_instead_of_file(fx):
    with pytest.raises(LoadError, match="folder"):
        load_file(fx(""))

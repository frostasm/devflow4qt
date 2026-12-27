"""What gersemi has to know about the CMake commands of Qt."""

from collections.abc import Collection
from pathlib import Path


def write_definitions(file: Path, without: Collection[str] = ()) -> None:
    """Write the definitions of the commands of Qt for gersemi.

    Args:
        file: The file of CMake code that is written.
        without: The commands that are left out, because the project defines them itself.
    """
    raise NotImplementedError

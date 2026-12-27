"""What gersemi has to know about the CMake commands of Qt."""

import json
from collections.abc import Collection
from importlib import resources
from pathlib import Path
from typing import Final

# gersemi reads these two calls and nothing else. An argument in front of the first
# keyword needs no name.
_DEFINITION: Final = """\
function({name})
    cmake_parse_arguments(PARSE_ARGV 0 arg "{flags}" "{one_value}" "{several_values}")
endfunction()
"""


def write_definitions(file: Path, without: Collection[str] = ()) -> None:
    """Write the definitions of the commands of Qt for gersemi.

    Each command has two names there, such as `qt_add_executable` and
    `qt6_add_executable`.

    Args:
        file: The file of CMake code that is written.
        without: The names that are left out, because the project defines them itself.

    Raises:
        OSError: The file cannot be written.
    """
    data = resources.files("devflow4qt").joinpath("data", "qt_commands.json")
    commands = json.loads(data.read_text(encoding="utf-8"))["commands"]
    file.write_text(
        "".join(
            _DEFINITION.format(
                name=name, **{kind: ";".join(words) for kind, words in keywords.items()}
            )
            for command, keywords in commands.items()
            for name in (command, f"qt6_{command.removeprefix('qt_')}")
            if name not in without
        ),
        encoding="utf-8",
    )

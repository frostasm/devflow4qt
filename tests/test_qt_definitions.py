"""What gersemi gets to know about the CMake commands of Qt."""

import json
import re
import subprocess
from collections.abc import Collection, Iterator
from importlib import resources
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.programs import Program, gersemi_command
from devflow4qt.qt_definitions import write_definitions

COMMANDS: Final = json.loads(
    resources.files("devflow4qt")
    .joinpath("data", "qt_commands.json")
    .read_text(encoding="utf-8")
)["commands"]
KINDS: Final = ("flags", "one_value", "several_values")
# Each command as projects write it: with the version of Qt and without.
NAMES: Final = [
    name for command in COMMANDS for name in (command, command.replace("qt", "qt6", 1))
]


def formatted(
    gersemi: Program, code: str, folder: Path, without: Collection[str] = ()
) -> tuple[str, str]:
    """Return what gersemi makes of a code with the definitions, and what it reports."""
    write_definitions(folder / "qt.cmake", without)
    file = folder / "a.cmake"
    file.write_text(code, encoding="utf-8")
    arguments = ("--definitions", "qt.cmake", "--", "a.cmake")
    command = gersemi_command(gersemi, arguments, folder)
    answer = subprocess.run(
        command.args,
        cwd=folder,
        env=command.environment({"HOME": str(folder)}),
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return answer.stdout, answer.stderr


def arguments_of(name: str) -> Iterator[str]:
    """Yield the lines of a call with every keyword that a command has."""
    keywords = COMMANDS[re.sub("^qt6", "qt", name)]
    yield "a_name_that_makes_the_call_too_long_for_a_single_line_of_eighty_characters"
    yield from keywords["flags"]
    yield from (f"{keyword} one" for keyword in keywords["one_value"])
    yield from (f"{keyword} first second" for keyword in keywords["several_values"])


def test_each_keyword_begins_a_line_with_its_values(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    code = "".join(f"{name}({' '.join(arguments_of(name))})\n" for name in NAMES)
    expected = "".join(
        "\n    ".join([f"{name}(", *arguments_of(name)]) + "\n)\n" for name in NAMES
    )
    assert formatted(programs["gersemi"], code, tmp_path) == (expected, "")


def test_a_command_without_keywords(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    """It fits into one line, or has a line for each argument."""
    code = (
        "qt_finalize_target( app )\n"
        "qt_finalize_project()\n"
        "qt_add_dbus_adaptor(sources  org.demo.xml\n    demo.h Demo)\n"
        "qt_add_dbus_interfaces(sources org.freedesktop.UDisks2.Manager.xml"
        " org.freedesktop.Notifications.xml)\n"
        "qt_wrap_cpp(sources a_file_with_a_long_name.h b_file_with_a_long_name.h"
        " TARGET app OPTIONS --include x.h DEPENDS y.h)\n"
    )
    expected = """\
qt_finalize_target(app)
qt_finalize_project()
qt_add_dbus_adaptor(sources org.demo.xml demo.h Demo)
qt_add_dbus_interfaces(
    sources
    org.freedesktop.UDisks2.Manager.xml
    org.freedesktop.Notifications.xml
)
qt_wrap_cpp(
    sources
    a_file_with_a_long_name.h
    b_file_with_a_long_name.h
    TARGET app
    OPTIONS --include x.h
    DEPENDS y.h
)
"""
    assert formatted(programs["gersemi"], code, tmp_path) == (expected, "")


def test_commands_that_are_left_out(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    """Only the names that are given: the other one of the same command stays."""
    code = "qt_add_qml_module(a  b)\nqt6_add_qml_module(a  b)\n"
    without = ("qt_add_qml_module", "another_command")
    out, err = formatted(programs["gersemi"], code, tmp_path, without)
    assert out == "qt_add_qml_module(a  b)\nqt6_add_qml_module(a b)\n"
    assert re.findall("unknown command '(.+?)'", err) == ["qt_add_qml_module"]


@pytest.mark.parametrize("command", COMMANDS)
def test_the_data_of_a_command(command: str) -> None:
    keywords = COMMANDS[command]
    assert command.startswith("qt_")
    assert tuple(keywords) == KINDS
    every = [keyword for kind in KINDS for keyword in keywords[kind]]
    assert len(set(every)) == len(every)  # no keyword is of two kinds
    assert all(re.fullmatch("[A-Z][A-Z0-9_]*", keyword) for keyword in every)

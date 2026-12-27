"""The script that reads the keywords of the CMake commands of Qt."""

import json
import os
import re
import runpy
from collections.abc import Callable, Mapping
from importlib import resources
from pathlib import Path
from typing import Any, Final

import pytest

from devflow4qt.programs import Program
from tests.support import fake_qt

SCRIPT: Final = runpy.run_path(
    str(Path(__file__).parents[1] / "scripts/qt_commands.py")
)
DATA: Final = json.loads(
    resources.files("devflow4qt")
    .joinpath("data", "qt_commands.json")
    .read_text(encoding="utf-8")
)
NOTHING: Final[Mapping[str, list[str]]] = {
    "flags": [],
    "one_value": [],
    "several_values": [],
}

type Run = Callable[..., tuple[int, str]]


def parse(flags: str) -> str:
    """Return the line with which a command looks for flags."""
    return f'cmake_parse_arguments(PARSE_ARGV 1 arg "{flags}" "" "")'


def write_qt(folder: Path, version: str, functions: Mapping[str, str]) -> Path:
    """Write a stand-in for a Qt, in which most commands have looked for no keyword.

    Args:
        folder: The folder of the Qt.
        version: Its version.
        functions: The body of each command that has something in it, by its name without
            `qt_`; empty for one that is not there.
    """
    names = [command.removeprefix("qt_") for command in SCRIPT["COMMANDS"]]
    bodies = {**dict.fromkeys(names, parse("")), **functions}
    code = "".join(
        f"function(qt6_{name} target)\n{body}\nendfunction()\n"
        for name, body in bodies.items()
        if body
    )
    macros = fake_qt(folder, version) / "lib/cmake/Qt6Core/Qt6CoreMacros.cmake"
    macros.write_text(code, encoding="utf-8")
    return folder


@pytest.fixture
def run(
    programs: Mapping[str, Program], capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> Run:
    """Run the script, which writes `out.json`; return its status and its errors."""

    def run_script(*folders: Path) -> tuple[int, str]:
        output = ("--output", str(tmp_path / "out.json"))
        cmake = ("--cmake", str(programs["cmake"].path))
        status = SCRIPT["main"]([*output, *cmake, *map(str, folders)])
        out, err = capsys.readouterr()
        assert out == ""
        return status, err

    return run_script


def test_the_keywords_of_two_versions(run: Run, tmp_path: Path) -> None:
    """CMake has two ways to call its function. An internal keyword is left out."""
    old = {
        "add_dbus_interfaces": 'cmake_parse_arguments(arg "A;B" "C" "D;E" ${ARGN})',
        "add_qml_module": 'cmake_parse_arguments(PARSE_ARGV 1 arg "Z;A" "" "")',
        "add_translations": "",
    }
    new = {
        "add_dbus_interfaces": 'cmake_parse_arguments(PARSE_ARGV 1 arg "A" "" "F")',
        "add_qml_module": 'cmake_parse_arguments(PARSE_ARGV 1 arg "" "__QT_I;U" "")',
    }
    folders = (
        write_qt(tmp_path / "old", "6.4.2", old),
        write_qt(tmp_path / "new", "6.8.3", new),
    )
    assert run(*folders) == (0, "")
    text = (tmp_path / "out.json").read_text(encoding="utf-8")
    written = json.loads(text)
    assert list(written) == ["versions", "commands"]
    assert written["versions"] == ["6.4.2", "6.8.3"]
    commands = written["commands"]
    assert list(commands) == list(SCRIPT["COMMANDS"])
    assert commands["qt_add_dbus_interfaces"] == {
        "flags": ["A", "B"],
        "one_value": ["C"],
        "several_values": ["D", "E", "F"],
    }
    assert commands["qt_add_qml_module"] == {
        "flags": ["A", "Z"],
        "one_value": ["U"],
        "several_values": [],
    }
    assert commands["qt_add_translations"] == NOTHING
    assert text.endswith("}\n")


def test_ways_to_the_keywords(run: Run, tmp_path: Path) -> None:
    """The first look of a command counts, and that of a function that gets the rest."""
    functions = {
        "add_qml_module": f"{parse('A')}\n{parse('B')}",
        "target_qml_sources": f"""\
            get_target_property(uri ${{target}} QT_QML_MODULE_URI)
            get_target_property(folder ${{target}} QT_QML_MODULE_OUTPUT_DIRECTORY)
            if(uri AND folder)
                {parse("C")}
            endif()""",
        "wrap_cpp": "_qt_internal_wrap_cpp(${ARGV})",
        "add_dbus_adaptor": 'message(FATAL_ERROR "wrong arguments")',
        "finalize_target": "_qt_internal_wrap_cpp(${ARGV})",
        "add_resources": f"{parse('F')}\n_qt_internal_process_resource(${{ARGV}})",
        "add_win_app_sdk": f"if(MSVC)\n{parse('E')}\nendif()",
    }
    folder = write_qt(tmp_path / "qt", "6.8.3", functions)
    packages = folder / "lib/cmake"
    (packages / "Qt6/QtPublicMocHelpers.cmake").write_text(
        f"function(_qt_internal_wrap_cpp target)\n{parse('D')}\nendfunction()\n"
        f"function(_qt_internal_process_resource target name)\n{parse('G')}\n"
        "endfunction()\n",
        encoding="utf-8",
    )
    assert run(folder) == (0, "")
    written = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    flags = {name: words["flags"] for name, words in written["commands"].items()}
    names = [f"qt_{name}" for name in functions]
    expected = [["A"], ["C"], ["D"], [], [], ["F", "G"], ["E"]]
    assert [flags[name] for name in names] == expected


def test_a_command_of_another_module(run: Run, tmp_path: Path) -> None:
    folder = write_qt(tmp_path / "qt", "6.8.3", {"add_shaders": ""})
    macros = folder / "lib/cmake/Qt6ShaderToolsTools/Qt6ShaderToolsMacros.cmake"
    macros.parent.mkdir()
    code = f"function(qt6_add_shaders target name)\n{parse('A')}\nendfunction()\n"
    macros.write_text(code, encoding="utf-8")
    assert run(folder) == (0, "")
    written = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert written["commands"]["qt_add_shaders"] == {**NOTHING, "flags": ["A"]}


def missing(folder: Path) -> tuple[Path, str]:
    write_qt(folder, "6.8.3", {"add_plugin": "", "add_translations": ""})
    return folder, "no Qt has qt_add_plugin, qt_add_translations; "


def two_kinds(folder: Path) -> tuple[Path, str]:
    body = 'cmake_parse_arguments(PARSE_ARGV 1 arg "A;B" "B" "")'
    write_qt(folder, "6.8.3", {"add_qml_module": body})
    return folder, "qt_add_qml_module: B is of more than one kind"


def broken(folder: Path) -> tuple[Path, str]:
    write_qt(folder, "6.8.3", {"add_qml_module": 'message(SEND_ERROR "why")'})
    return folder, f"qt6_add_qml_module of {folder} does not show its keywords:\n"


def silent(folder: Path) -> tuple[Path, str]:
    """It returns before it looks for keywords, or it has none any more."""
    write_qt(folder, "6.8.3", {"add_qml_module": "return()"})
    return folder, f"qt6_add_qml_module of {folder} does not show its keywords:\n"


def of_another_function(folder: Path) -> tuple[Path, str]:
    body = f"function(other target)\n{parse('A')}\nendfunction()\nother(${{target}})"
    write_qt(folder, "6.8.3", {"add_qml_module": body})
    return folder, f"qt6_add_qml_module of {folder} does not show its keywords:\n"


def no_qt(folder: Path) -> tuple[Path, str]:
    return folder, f"{folder} has no Qt 6"


@pytest.mark.parametrize(
    "prepare", [missing, two_kinds, broken, silent, of_another_function, no_qt]
)
def test_nothing_is_written_after_an_error(
    prepare: Callable[[Path], tuple[Path, str]], run: Run, tmp_path: Path
) -> None:
    folder, message = prepare(tmp_path / "qt")
    with pytest.raises(SystemExit) as error:
        run(folder)
    assert str(error.value).startswith(message)
    assert not (tmp_path / "out.json").exists()


def test_the_reason_of_cmake_is_shown(run: Run, tmp_path: Path) -> None:
    folder, _ = broken(tmp_path / "qt")
    with pytest.raises(SystemExit, match="why"):
        run(folder)


@pytest.mark.qt
def test_the_data_are_those_of_real_qts(programs: Mapping[str, Program]) -> None:
    """The folders are those of `test_real_qt.py`; a Qt may be without its translations."""
    folders = os.environ.get("DEVFLOW4QT_TEST_QT", "")
    if not folders:
        pytest.skip("set DEVFLOW4QT_TEST_QT as test_real_qt.py says it")
    cmake = str(programs["cmake"].path)
    qts = [SCRIPT["read_qt"](Path(folder), cmake) for folder in folders.split(":")]
    found: dict[str, Any] = SCRIPT["merge"](qts)
    for command, keywords in found["commands"].items():
        for kind, names in keywords.items():
            assert set(names) <= set(DATA["commands"][command][kind]), command
        if found["versions"] == DATA["versions"]:
            assert keywords == DATA["commands"][command]


def test_the_data_say_where_they_come_from() -> None:
    assert list(DATA["commands"]) == list(SCRIPT["COMMANDS"])
    assert all(re.fullmatch(r"6\.\d+\.\d+", version) for version in DATA["versions"])

"""The questions to CMake about the presets of a project."""

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.output import Output, Status, ToolError
from devflow4qt.presets import Preset, ask_preset, list_presets, read_files
from devflow4qt.process import Command, Value, Variable
from devflow4qt.process import ask as ask_program
from devflow4qt.programs import Program
from tests.support import configure, write_presets, write_project

pytestmark = pytest.mark.usefixtures("home")

TOKEN: Final = "token-of-the-caller"
GENERATOR: Final[Mapping[str, Value]] = {"CMAKE_GENERATOR": ("Ninja",)}
CANNOT_READ: Final = (
    "CMake cannot read the presets of the project; correct what it reports above"
)


@pytest.fixture
def cmake(programs: dict[str, Program]) -> Path:
    return programs["cmake"].path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return write_project(tmp_path / "demo")


def ask(
    cmake: Path, project: Path, name: str, changes: Mapping[str, Value] = GENERATOR
) -> Preset:
    """Ask for a preset that is there."""
    preset = ask_preset(cmake, project, name, changes, Output())
    assert preset is not None
    return preset


def and_own(cmake: Path, values: Mapping[str, str]) -> dict[str, str]:
    """Return the variables of a preset with those that CMake always has."""
    programs = {"COMMAND": "cmake", "CPACK_COMMAND": "cpack", "CTEST_COMMAND": "ctest"}
    own = {f"CMAKE_{name}": str(cmake.with_name(it)) for name, it in programs.items()}
    (root,) = cmake.parents[1].glob("share/cmake-*")
    return {**own, "CMAKE_ROOT": str(root), **values}


def files_of(folder: Path) -> list[Path]:
    return sorted(folder.rglob("*"))


def test_a_preset(cmake: Path, project: Path) -> None:
    write_presets(
        project,
        {
            "name": "mine",
            "binaryDir": "${sourceDir}/out/${presetName}",
            "cacheVariables": {
                "CMAKE_BUILD_TYPE": "Release",
                "CMAKE_PREFIX_PATH": '/a b;/c"d',
                "CMAKE_INSTALL_RPATH_USE_LINK_PATH": {"type": "BOOL", "value": False},
                "Qt6_DIR": "",
                "OTHER": "1",
            },
            "environment": {"KIND": "x y", "Qt6_ROOT": "/qt"},
        },
    )
    before = files_of(project)
    assert ask(cmake, project, "mine") == Preset(
        name="mine",
        folder=project / "out/mine",
        values=and_own(
            cmake,
            {
                "CMAKE_BUILD_TYPE": "Release",
                "CMAKE_PREFIX_PATH": '/a b;/c"d',
                "CMAKE_INSTALL_RPATH_USE_LINK_PATH": "FALSE",
                "Qt6_DIR": "",
                "OTHER": "1",
            },
        ),
        environment={"KIND": "x y", "Qt6_ROOT": "/qt"},
        changes={"KIND": ("x y",), "Qt6_ROOT": ("/qt",)},
        untold=(),
    )
    assert files_of(project) == before


def test_every_variable_of_a_preset_counts(cmake: Path, project: Path) -> None:
    """Also one with a name or a type that CMake or the question itself uses."""
    names = (
        *("CMAKE_MAKE_PROGRAM", "Qt6_ROOT", "CMAKE_BINARY_DIR", "CMAKE_GENERATOR"),
        "CMAKE_COMMAND",
        *("names", "name", "type", "value", "count", "INTERNAL", "BOOL"),
        *("x y", "a:b", "ü", "$ENV{HOME}"),
    )
    values = {name: f"a;b\n'\"$X \\ of {name}" for name in names}
    hidden = dict.fromkeys(("HIDDEN", "CMAKE_HIDDEN"), "x")
    internal = {name: {"type": "INTERNAL", "value": "x"} for name in hidden}
    write_presets(
        project,
        {
            "name": "mine",
            "cacheVariables": {**values, **internal, "NOTHING": None},
        },
        {"name": "folders", "toolchainFile": "/tools.cmake", "installDir": "/inst"},
        {"name": "bare", "generator": "Ninja"},
    )
    assert ask(cmake, project, "mine").values == and_own(cmake, {**values, **hidden})
    assert ask(cmake, project, "folders").values == and_own(
        cmake,
        {"CMAKE_TOOLCHAIN_FILE": "/tools.cmake", "CMAKE_INSTALL_PREFIX": "/inst"},
    )
    assert ask(cmake, project, "bare").values == and_own(cmake, {})


# What the question uses itself, now and in an earlier version.
OF_THE_QUESTION: Final = tuple(
    f"DEVFLOW4QT_ASK_{name}"
    for name in (
        *("FILE", "PYTHON", "LC_CTYPE", "NAMES", "CMAKE_BINARY_DIR", "OTHER"),
        *("NAME_0", "VALUE_0", "NAME_1", "VALUE_1", "NAME_99", "VALUE_99"),
    )
)


@pytest.mark.parametrize("where", ["environment", "cacheVariables", "both"])
@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.scenario("build", "Question about a preset")
def test_a_preset_cannot_change_the_question(
    *,
    where: str,
    typed: bool,
    cmake: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Otherwise the answer, with every secret of the caller, went into such a file."""
    monkeypatch.delenv("LC_CTYPE", raising=False)
    file = project / "notes.txt"
    file.write_text("of the user", encoding="utf-8")
    file.chmod(0o755)
    path = str(file)
    environment = dict.fromkeys(OF_THE_QUESTION, path)
    variables: dict[str, object] = dict.fromkeys(
        OF_THE_QUESTION, {"type": "FILEPATH", "value": path} if typed else path
    )
    write_presets(
        project,
        {
            "name": "mine",
            "environment": {
                "KIND": "x",
                **(environment if where != "cacheVariables" else {}),
            },
            "cacheVariables": {
                "A": "1",
                "Z": "2",
                **(variables if where != "environment" else {}),
            },
        },
    )
    before = files_of(project)
    assert ask(cmake, project, "mine") == Preset(
        name="mine",
        folder=project / "build/mine",
        values=and_own(cmake, {"A": "1", "Z": "2"}),
        environment={"KIND": "x"},
        changes={"KIND": ("x",)},
        untold=(),
    )
    assert file.read_text(encoding="utf-8") == "of the user"
    assert files_of(project) == before


def test_a_caller_with_the_names_of_the_question(
    cmake: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = project / "notes.txt"
    file.write_text("of the user", encoding="utf-8")
    for name in OF_THE_QUESTION:
        monkeypatch.setenv(name, str(file))
    write_presets(project, {"name": "mine", "cacheVariables": {"A": "1"}})
    preset = ask(cmake, project, "mine")
    assert (preset.values, preset.environment) == (and_own(cmake, {"A": "1"}), {})
    assert file.read_text(encoding="utf-8") == "of the user"


NAMES: Final = (
    {"name": 'a"b'},
    {"name": "a  b", "displayName": 'said "c"  - d'},
    {"name": "a/b", "binaryDir": "${sourceDir}/out", "displayName": "two\nlines"},
    {"name": "hidden", "hidden": True},
    {"name": "off", "condition": False},
    {"name": "windows", "generator": "Visual Studio 17 2022"},
    {"name": "-x"},
)


@pytest.mark.parametrize(
    ("name", "folder"),
    [('a"b', 'build/a"b'), ("a  b", "build/a  b"), ("a/b", "out")],
)
def test_which_name_is_a_preset(
    name: str, folder: str, cmake: Path, project: Path
) -> None:
    write_presets(project, *NAMES)
    preset = ask(cmake, project, name)
    assert (preset.name, preset.folder) == (name, project / folder)


@pytest.mark.parametrize(
    "name", ["a", "a  b ", "c", "hidden", "off", "windows", "", "lines"]
)
def test_which_name_is_no_preset(
    name: str, cmake: Path, project: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    write_presets(project, *NAMES)
    assert ask_preset(cmake, project, name, GENERATOR, Output()) is None
    assert capfd.readouterr() == ("", "")


def test_the_list(cmake: Path, project: Path) -> None:
    write_presets(project, *NAMES)
    assert list_presets(cmake, project, GENERATOR, Output()) == [
        '"a"b"',
        '"a  b" - said "c"  - d',
        '"a/b" - two',
        '"-x"',
    ]


def test_a_project_without_presets(project: Path) -> None:
    """CMake is not even started."""
    nowhere = project / "no cmake"
    assert ask_preset(nowhere, project, "dev", GENERATOR, Output()) is None
    assert list_presets(nowhere, project, GENERATOR, Output()) == []


def test_the_presets_of_a_user(cmake: Path, project: Path) -> None:
    write_presets(project, {"name": "mine"}, file="CMakeUserPresets.json")
    assert ask(cmake, project, "mine").folder == project / "build/mine"
    assert list_presets(cmake, project, GENERATOR, Output()) == ['"mine"']


@pytest.mark.parametrize("name", ["mine", "good", "none"])
def test_a_preset_with_a_wrong_folder(
    name: str, cmake: Path, project: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    write_presets(project, {"name": "mine", "binaryDir": "${nosuch}"}, {"name": "good"})
    with pytest.raises(ToolError) as raised:
        ask_preset(cmake, project, name, GENERATOR, Output())
    assert (raised.value.status, str(raised.value)) == (Status.WRONG, CANNOT_READ)
    out, err = capfd.readouterr()
    lines = err.splitlines()
    assert (out, lines[0], lines[-1]) == (
        "",
        f"env CMAKE_GENERATOR=Ninja {cmake} --list-presets=configure",
        'Invalid macro expansion in "mine"',
    )
    with pytest.raises(ToolError, match=CANNOT_READ):
        list_presets(cmake, project, GENERATOR, Output())


@pytest.mark.parametrize(
    "more",
    [
        {},
        {"displayName": "The x"},
        # Offered only with the variables that configuring gets.
        {
            "condition": {
                "type": "equals",
                "lhs": "$penv{CMAKE_GENERATOR}",
                "rhs": "Ninja",
            }
        },
    ],
    ids=["name", "text", "condition"],
)
def test_a_preset_that_cmake_offers_and_refuses(
    more: dict[str, object],
    cmake: Path,
    project: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """CMake takes this name for an option."""
    write_presets(project, {"name": "-x", **more})
    with pytest.raises(ToolError) as raised:
        ask_preset(cmake, project, "-x", GENERATOR, Output(dry_run=True))
    assert (raised.value.status, str(raised.value)) == (
        Status.WRONG,
        "CMake does not take the preset '-x'; correct what it reports above",
    )
    out, err = capfd.readouterr()
    assert (out, err.splitlines()[:2]) == (
        "",
        [
            f"env CMAKE_GENERATOR=Ninja {cmake} --preset -x -N",
            "CMake Error: No preset specified for --preset",
        ],
    )


@pytest.mark.parametrize(
    ("given", "folder"),
    [
        (None, "build/mine"),
        ("${sourceDir}", ""),
        ("out", "out"),
        ("${sourceDir}/x/../out", "out"),
        ("${sourceDir}/out/$penv{CMAKE_GENERATOR}", "out/Ninja"),
        ("${sourceDir}/out/$env{KIND}", "out/x y"),
    ],
)
def test_folder_of_a_preset(
    given: str | None, folder: str, cmake: Path, project: Path
) -> None:
    preset: dict[str, object] = {"name": "mine", "environment": {"KIND": "x y"}}
    if given:
        preset["binaryDir"] = given
    write_presets(project, preset)
    assert ask(cmake, project, "mine").folder == project / folder


@pytest.mark.parametrize("name", ["+a", "!a"])
def test_a_name_that_begins_with_a_sign(name: str, cmake: Path, project: Path) -> None:
    write_presets(project, {"name": name})
    assert ask(cmake, project, name).folder == project / "build" / name


def test_a_folder_that_sorts_before_the_temporary_one(
    cmake: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "z").mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "z"))
    write_presets(project, {"name": "mine", "binaryDir": "${sourceDir}/out"})
    assert ask(cmake, project, "mine").folder == project / "out"


def test_a_temporary_folder_behind_a_link(
    cmake: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to("real")
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "link"))
    write_presets(project, {"name": "mine"})
    assert ask(cmake, project, "mine").folder == project / "build/mine"
    assert files_of(tmp_path / "real") == []


def test_no_place_for_a_temporary_folder(
    cmake: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "none"))
    write_presets(project, {"name": "mine"})
    with pytest.raises(ToolError) as raised:
        ask_preset(cmake, project, "mine", GENERATOR, Output())
    assert (raised.value.status, str(raised.value)) == (
        Status.FAILED,
        "cannot make a temporary folder: No such file or directory; "
        "make room, or name another place with TMPDIR",
    )


@pytest.mark.parametrize("name", ["../x", "a/b", ".", "..", "a/"])
def test_names_that_are_no_folder(name: str, cmake: Path, project: Path) -> None:
    write_presets(project, {"name": name})
    before = files_of(project.parent)
    with pytest.raises(ToolError) as raised:
        ask_preset(cmake, project, name, GENERATOR, Output())
    assert (raised.value.status, str(raised.value)) == (
        Status.WRONG,
        f"the preset {name!r} names no build folder, and build/{name} is no place "
        "for one; give it a binaryDir",
    )
    assert files_of(project.parent) == before


def test_the_cache_does_not_count(
    cmake: Path, project: Path, programs: dict[str, Program]
) -> None:
    write_presets(
        project,
        {
            "name": "mine",
            "binaryDir": "${sourceDir}/build",
            "cacheVariables": {"CMAKE_PREFIX_PATH": "/new"},
        },
    )
    old = ("-DCMAKE_PREFIX_PATH=/old", "-DCMAKE_BUILD_TYPE=Debug")
    assert configure(programs, project, "-G", "Ninja", *old).returncode == 0
    preset = ask(cmake, project, "mine")
    assert preset.folder == project / "build"
    assert preset.values == and_own(cmake, {"CMAKE_PREFIX_PATH": "/new"})


def test_a_folder_that_was_moved(
    cmake: Path, project: Path, programs: dict[str, Program]
) -> None:
    """CMake complains about its cache, but answers all the same."""
    write_presets(project, {"name": "mine", "binaryDir": "${sourceDir}/build"})
    assert configure(programs, project, "-G", "Ninja").returncode == 0
    moved = project.rename(project.with_name("moved"))
    assert ask(cmake, moved, "mine").folder == moved / "build"


def value_of(value: Value) -> str:
    """Return the value of a variable, as a program gets it."""
    command = Command((), Path(), {"X": value})
    return command.environment(os.environ)["X"]


def test_parts_of_a_value(
    cmake: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CI_TOKEN", TOKEN)
    monkeypatch.setenv("KIND", "k")
    monkeypatch.setenv("EMPTY", "")
    monkeypatch.setenv("SAME", "same")
    monkeypatch.setenv("a.b", "dot")
    monkeypatch.setenv("CMAKE_PROGRAM_PATH", "/opt")
    monkeypatch.setenv("_proxy_2", "p")
    changes: Mapping[str, Value] = {
        "CMAKE_GENERATOR": ("Ninja",),
        "CMAKE_PROGRAM_PATH": ("/ninja:", Variable("CMAKE_PROGRAM_PATH")),
    }
    write_presets(
        project,
        {
            "name": "mine",
            "environment": {
                "API_TOKEN": "$penv{CI_TOKEN}",
                "PATH": "/x:$penv{PATH}",
                "FIXED": "abc",
                "BOTH": "$env{FIXED}-$penv{KIND}-$penv{CI_TOKEN}$penv{KIND}",
                "NOTHING": "$penv{EMPTY}$penv{NOT_THERE}",
                "OF_THE_TOOL": "$penv{CMAKE_GENERATOR}",
                "PROGRAMS": "$penv{CMAKE_PROGRAM_PATH}:/y",
                "SAME": "$penv{SAME}",
                "LOOKS_LIKE_A_MARK": "<<KIND>>",
                "NO_NAME_FOR_A_SHELL": "$penv{a.b}",
                "SMALL_LETTERS": "$penv{_proxy_2}",
            },
        },
    )
    preset = ask(cmake, project, "mine", changes)
    kind, token = Variable("KIND"), Variable("CI_TOKEN")
    assert preset.changes == {
        "API_TOKEN": (token,),
        "PATH": ("/x:", Variable("PATH")),
        "FIXED": ("abc",),
        "BOTH": ("abc-", kind, "-", token, kind),
        "NOTHING": (),
        "OF_THE_TOOL": ("Ninja",),
        "PROGRAMS": ("/ninja:", Variable("CMAKE_PROGRAM_PATH"), ":/y"),
        "LOOKS_LIKE_A_MARK": ("<<KIND>>",),
        "NO_NAME_FOR_A_SHELL": ("dot",),
        "SMALL_LETTERS": (Variable("_proxy_2"),),
    }
    assert set(preset.untold) == {"LOOKS_LIKE_A_MARK", "NO_NAME_FOR_A_SHELL"}
    assert preset.environment == {
        name: value_of(value) for name, value in preset.changes.items()
    }
    assert preset.environment["BOTH"] == f"abc-k-{TOKEN}k"


def test_a_condition_sees_the_variables_that_are_in_no_value(
    cmake: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a variable whose value is in one of the preset can be a part of it."""
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("CI_TOKEN", TOKEN)
    monkeypatch.setenv("TWIN", TOKEN)
    monkeypatch.setenv("EMPTY", "")
    conditions = [
        {"type": "equals", "lhs": "$penv{CI}", "rhs": "true"},
        {"type": "equals", "lhs": "$penv{EMPTY}", "rhs": ""},
    ]
    write_presets(
        project,
        {
            "name": "mine",
            "condition": {"type": "allOf", "conditions": conditions},
            "environment": {"API_TOKEN": "<$penv{CI_TOKEN}>", "KIND": "x"},
        },
    )
    preset = ask(cmake, project, "mine")
    assert preset.changes == {
        "API_TOKEN": ("<", Variable("CI_TOKEN"), ">"),
        "KIND": ("x",),
    }
    assert preset.untold == ()


def test_a_condition_makes_the_parts_uncertain(
    cmake: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("CI_TOKEN", TOKEN)
    write_presets(
        project,
        {
            "name": "mine",
            "condition": {"type": "equals", "lhs": "$penv{CI}", "rhs": "true"},
            "environment": {
                "API_TOKEN": "$penv{CI_TOKEN}",
                "NOTHING": "",
                "OTHER": "true",
            },
        },
    )
    preset = ask(cmake, project, "mine")
    assert preset.changes == {
        "API_TOKEN": (TOKEN,),
        "NOTHING": (),
        "OTHER": ("true",),
    }
    assert set(preset.untold) == {"API_TOKEN", "OTHER"}


def test_values_with_odd_characters(cmake: Path, project: Path) -> None:
    value = "a;b\n'\"$X `ü` \\ \udcff"
    write_presets(project, {"name": "mine", "environment": {"ODD": value[:-1]}})
    os.environ["CALLER"] = value
    try:
        preset = ask(cmake, project, "mine")
    finally:
        del os.environ["CALLER"]
    assert preset.environment == {"ODD": value[:-1]}


@pytest.mark.parametrize("locale", ["C", "$penv{LANG}"])
def test_python_itself_changes_nothing(
    locale: str, cmake: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python sets LC_CTYPE when it starts with the locale C."""
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_CTYPE", raising=False)
    write_presets(project, {"name": "mine", "environment": {"LANG": locale}})
    expected = {"LANG": "C"} if locale == "C" else {}
    assert ask(cmake, project, "mine").environment == expected
    write_presets(project, {"name": "mine", "environment": {"LC_CTYPE": "C"}})
    assert ask(cmake, project, "mine").environment == {"LC_CTYPE": "C"}


@pytest.mark.parametrize("variable", ["PYTHONHOME", "PYTHONPATH"])
def test_a_variable_of_python_in_a_preset(
    variable: str, cmake: Path, project: Path
) -> None:
    """It is for the programs of the project, not for the question."""
    broken = project / "broken"
    broken.mkdir()
    (broken / "json.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    write_presets(project, {"name": "mine", "environment": {variable: str(broken)}})
    assert ask(cmake, project, "mine").environment == {variable: str(broken)}


def test_a_condition_with_the_generator(cmake: Path, project: Path) -> None:
    condition = {"type": "equals", "lhs": "$penv{CMAKE_GENERATOR}", "rhs": "Ninja"}
    write_presets(project, {"name": "mine", "condition": condition})
    assert ask(cmake, project, "mine").folder == project / "build/mine"
    assert list_presets(cmake, project, GENERATOR, Output()) == ['"mine"']
    assert ask_preset(cmake, project, "mine", {}, Output()) is None
    assert list_presets(cmake, project, {}, Output()) == []


@pytest.mark.parametrize(
    ("environment", "starts"), [({}, 2), ({"KIND": "x"}, 3), ({"SAME": "same"}, 2)]
)
def test_no_question_too_much(
    environment: dict[str, str],
    starts: int,
    cmake: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every start of CMake makes each build with a preset slower."""
    monkeypatch.setenv("SAME", "same")
    asked = []

    def counted(command: Command) -> subprocess.CompletedProcess[str]:
        asked.append(command.args)
        return ask_program(command)

    monkeypatch.setattr("devflow4qt.presets.ask", counted)
    write_presets(project, {"name": "mine", "environment": environment})
    assert ask(cmake, project, "mine").name == "mine"
    assert len(asked) == starts


def replaced(args: tuple[str, ...], option: str, value: str) -> tuple[str, ...]:
    """Return the arguments of a command with another value for one of its options."""
    assert sum(arg.startswith(option) for arg in args) == 1
    return tuple(option + value if arg.startswith(option) else arg for arg in args)


@pytest.mark.parametrize("fails_at", [1, 2, 3])
def test_no_room_for_an_answer(
    fails_at: int,
    cmake: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """That is no fault of the preset."""
    asked = []

    def without_room(command: Command) -> subprocess.CompletedProcess[str]:
        asked.append(command.args)
        if len(asked) == fails_at:
            args = replaced(command.args, "-DDEVFLOW4QT_ASK_FILE=", "/dev/full")
            command = replace(command, args=args)
        return ask_program(command)

    monkeypatch.setattr("devflow4qt.presets.ask", without_room)
    write_presets(project, {"name": "mine", "environment": {"KIND": "x"}})
    with pytest.raises(ToolError) as raised:
        ask_preset(cmake, project, "mine", GENERATOR, Output())
    assert (raised.value.status, str(raised.value)) == (
        Status.FAILED,
        "cannot write into a temporary folder: No space left on device; "
        "make room, or name another place with TMPDIR",
    )
    assert capfd.readouterr() == ("", "")


@pytest.mark.parametrize("fails_at", [1, 2, 3])
@pytest.mark.parametrize(
    "written", ["printf '{' > \"$4\"\n", ""], ids=["half", "nothing"]
)
def test_an_answer_that_is_cut_off(
    written: str,
    fails_at: int,
    *,
    cmake: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """CMake itself does not fail then; an answer of before must not be taken."""
    broken = project / "python"
    # The options -I and -S and answer.py stand before the file.
    broken.write_text(f"#!/bin/sh\n{written}exit 1\n", encoding="utf-8")
    broken.chmod(0o755)
    pythons = iter(
        [str(broken) if n == fails_at else sys.executable for n in (1, 2, 3)]
    )

    def with_broken_python(command: Command) -> subprocess.CompletedProcess[str]:
        if "-C" not in command.args:
            return ask_program(command)
        args = replaced(command.args, "-DDEVFLOW4QT_ASK_PYTHON=", next(pythons))
        return ask_program(replace(command, args=args))

    monkeypatch.setattr("devflow4qt.presets.ask", with_broken_python)
    write_presets(project, {"name": "mine", "environment": {"KIND": "x"}})
    if fails_at == 3:
        assert ask(cmake, project, "mine").untold == ("KIND",)
        return
    with pytest.raises(ToolError, match="CMake does not take the preset 'mine'"):
        ask_preset(cmake, project, "mine", GENERATOR, Output())
    assert "execute_process" in capfd.readouterr().err


def test_the_standard_output_of_a_question_is_not_shown(
    project: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """There an older CMake lists the variables of a preset, with their values."""
    stand_in = project / "cmake"
    stand_in.write_text(
        """\
#!/bin/sh
printf 'Preset environment variables:\n\n  API_TOKEN="%s"\n\n' "$CI_TOKEN"
case "$1" in
--list-presets=configure) [ "$LISTS" ] && printf '  "mine" - Text\n' && exit 0 ;;
esac
echo "CMake Error: no" >&2
exit 1
""",
        encoding="utf-8",
    )
    stand_in.chmod(0o755)
    monkeypatch.setenv("CI_TOKEN", TOKEN)
    write_presets(project, {"name": "mine"})
    for lists, line in (
        ("yes", "--preset mine -N"),
        ("", "--list-presets=configure"),
    ):
        monkeypatch.setenv("LISTS", lists)
        with pytest.raises(ToolError) as raised:
            ask_preset(stand_in, project, "mine", {}, Output(verbose=True))
        assert TOKEN not in str(raised.value)
        assert capfd.readouterr() == ("", f"{stand_in} {line}\nCMake Error: no\n")


@pytest.mark.parametrize(
    ("end", "reason"),
    [("kill -KILL $$", ""), ("echo why >&2; exit 1", "why\n")],
    ids=["killed", "failed"],
)
def test_a_list_that_cmake_does_not_finish(
    end: str, reason: str, project: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    stand_in = project / "cmake"
    stand_in.write_text(f"#!/bin/sh\n{end}\n", encoding="utf-8")
    stand_in.chmod(0o755)
    write_presets(project, {"name": "mine"})
    with pytest.raises(ToolError) as raised:
        list_presets(stand_in, project, {}, Output())
    assert (raised.value.status, str(raised.value)) == (Status.WRONG, CANNOT_READ)
    line = f"{stand_in} --list-presets=configure\n"
    assert capfd.readouterr() == ("", line + reason)


@pytest.mark.parametrize("file", ["CMakePresets.json", "CMakeUserPresets.json"])
def test_a_file_that_is_no_json(
    file: str, cmake: Path, project: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """CMake says why, and the last line names the file."""
    (project / file).write_text("{", encoding="utf-8")
    with pytest.raises(ToolError) as raised:
        list_presets(cmake, project, GENERATOR, Output())
    assert raised.value.status == Status.WRONG
    message = str(raised.value)
    assert message.startswith(f"{project / file} is no valid JSON: ")
    assert message.endswith("; correct it")
    line, *reason = capfd.readouterr().err.splitlines()
    assert line == f"env CMAKE_GENERATOR=Ninja {cmake} --list-presets=configure"
    assert reason


@pytest.mark.parametrize("file", ["CMakePresets.json", "CMakeUserPresets.json"])
def test_a_file_that_goes_too_deep_is_no_json_either(file: str, tmp_path: Path) -> None:
    """A message, not a traceback."""
    (tmp_path / file).write_text("[" * 200_000, encoding="utf-8")
    with pytest.raises(ToolError) as raised:
        read_files(tmp_path)
    assert raised.value.status == Status.WRONG
    message = str(raised.value)
    assert message.startswith(f"{tmp_path / file} is no valid JSON: ")
    assert message.endswith("; correct it")


def test_the_names_in_the_files(tmp_path: Path) -> None:
    assert read_files(tmp_path) == ([], False)
    write_presets(
        tmp_path,
        {"name": "one"},
        {"name": "hidden", "hidden": True},
        {"name": "shown", "hidden": False},
        {"displayName": "without a name"},
        {"name": 7},
    )
    write_presets(tmp_path, {"name": "two"}, file="CMakeUserPresets.json")
    assert read_files(tmp_path) == (["one", "shown", "two"], False)


@pytest.mark.parametrize("file", ["CMakePresets.json", "CMakeUserPresets.json"])
def test_a_file_that_includes_another(file: str, tmp_path: Path) -> None:
    write_presets(tmp_path, {"name": "one"}, file=file, include=["more.json"])
    assert read_files(tmp_path) == (["one"], True)


def test_a_file_with_a_byte_order_mark(tmp_path: Path) -> None:
    """CMake takes it."""
    content = b'\xef\xbb\xbf{"configurePresets": [{"name": "one"}]}'
    (tmp_path / "CMakePresets.json").write_bytes(content)
    assert read_files(tmp_path) == (["one"], False)


def test_a_file_that_cannot_be_read(tmp_path: Path) -> None:
    (tmp_path / "CMakePresets.json").mkdir()
    with pytest.raises(ToolError) as raised:
        read_files(tmp_path)
    assert (raised.value.status, str(raised.value)) == (
        Status.WRONG,
        f"cannot read {tmp_path}/CMakePresets.json: Is a directory; allow reading it",
    )


def test_no_secret_in_the_output(
    cmake: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CI_TOKEN", TOKEN)
    environment = {"API_TOKEN": "$penv{CI_TOKEN}"}
    write_presets(
        project,
        {"name": "-x", "environment": environment},
        {"name": "a/b", "environment": environment},
    )
    messages = []
    for name in ("-x", "a/b"):
        with pytest.raises(ToolError) as raised:
            ask_preset(cmake, project, name, GENERATOR, Output(verbose=True))
        messages.append(str(raised.value))
    broken = {"name": "c", "environment": {**environment, "A": "$env{A}"}}
    write_presets(project, broken)
    with pytest.raises(ToolError) as raised:
        ask_preset(cmake, project, "c", GENERATOR, Output(verbose=True))
    messages.append(str(raised.value))
    text = json.dumps([*messages, *capfd.readouterr()])
    assert "CMake Error" in text
    assert TOKEN not in text

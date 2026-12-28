"""The commands that a message offers, pasted by the user who reads it."""

import argparse
import os
import pty
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.build_choice import Build
from devflow4qt.cli import build_parser
from devflow4qt.cmake import CACHE, read_cache
from devflow4qt.programs import Program
from devflow4qt.record import Record, write_record
from devflow4qt.suggest import Arguments, remove_and, suggest
from tests.support import (
    BUILT,
    ISOLATED,
    STEP,
    Result,
    end,
    fake_qt,
    plain_cmake,
    removes,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

SCRIPTS: Final = Path(sys.executable).parent  # there is the command `devflow4qt`
# How the line begins when the shell of the user does not know this command.
BY_PYTHON: Final = f"{shlex.quote(sys.executable)} -P -m devflow4qt"
CORE: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"

# A value for every option of `build` that an offered command repeats.
SAMPLES: Final = {
    "--project": "../a b",
    "--jobs": "2",
    "--verbose": None,
    "--preset": "-release",
    "-D": "A=x y",
    "--qt-path": "-c d",
}
SAMPLES_OF_TEST: Final = {**SAMPLES, "--label": "-x"}
# What prek and pre-commit set for a hook, beside the folder of its environment in PATH.
IN_A_HOOK: Final = {"PRE_COMMIT": "1"}
# Whoever pastes a line wants the build.
NOT_REPEATED: Final = {"--dry-run", "--help"}


@pytest.fixture(autouse=True)
def home(home: Path) -> Path:
    """The user of all tests here."""
    return home


@pytest.mark.parametrize(
    ("given", "text"),
    [
        ([], ""),
        (["--preset", "dev", "--dry-run"], ""),
        # Its value is a string of its own, not the object of the default.
        (["--preset=dev"], ""),
        (
            [
                *("--project", "../a b", "--preset", "release", "-j2", "--verbose"),
                *("-D", "A=x y", "-DB:BOOL=ON", "--qt-path", "../c d"),
            ],
            " --project '../a b' --preset release --qt-path '../c d' '-DA=x y'"
            " -DB:BOOL=ON --jobs 2 --verbose",
        ),
        (["--project=-a", "--qt-path=-b"], " --project=-a --qt-path=-b"),
        # As the value of an option, a word can begin as the one for the help.
        (["--preset=-host"], " --preset=-host"),
    ],
)
def test_a_suggested_command(given: list[str], text: str) -> None:
    arguments = Arguments.of(build_parser().parse_args(["build", *given]))
    assert suggest(arguments) == f"devflow4qt build{text}"


@pytest.mark.parametrize(
    ("command", "samples"),
    [("build", SAMPLES), ("test", SAMPLES_OF_TEST), ("run", SAMPLES)],
)
def test_every_option_is_repeated(
    command: str, samples: Mapping[str, str | None]
) -> None:
    """A new option of a command needs its place in the offered commands."""
    parser = build_parser()
    options = {
        next((name for name in action.option_strings if name.startswith("--")), "-D")
        for action in parser.commands[command]._actions
        if action.option_strings
    }
    assert options - NOT_REPEATED == set(samples)
    for name, value in samples.items():
        short = name if value is None else f"{name}={value}"
        words = [command, f"-D{value}" if name == "-D" else short]
        run = parser.parse_args(words)
        line = shlex.split(suggest(Arguments.of(run)))
        assert line[0] == "devflow4qt"
        assert parser.parse_args(line[1:]) == run, name
        assert run != parser.parse_args([command]), name


@pytest.mark.parametrize(
    ("arguments", "text"),
    [
        (Arguments("test", names=["io", "a b", "io"]), " io 'a b' io"),
        (Arguments("test", names=["io", "-x"]), " -- io -x"),
        (Arguments("test", names=["--"]), " -- --"),
        (Arguments("test", names=["-"], labels=["quick"]), " --label quick -- -"),
        (
            Arguments(
                *("test", None, "release"),
                defines=["A=1"],
                jobs=2,
                verbose=True,
                names=["io"],
                labels=["x y", "-z"],
            ),
            " --preset release -DA=1 --jobs 2 --verbose --label 'x y' --label=-z io",
        ),
    ],
)
def test_names_and_labels_are_repeated(arguments: Arguments, text: str) -> None:
    assert suggest(arguments) == f"devflow4qt test{text}"


@pytest.mark.parametrize(
    ("arguments", "text"),
    [
        (Arguments("run", names=["app"]), " app"),
        (Arguments("run", behind=["notes.txt"]), " -- notes.txt"),
        (
            Arguments("run", names=["app"], behind=["--", "a b", ""]),
            " app -- -- 'a b' ''",
        ),
        (
            Arguments(
                *("run", None, "release"),
                jobs=2,
                verbose=True,
                names=["app"],
                behind=["--verbose", "app"],
            ),
            " --preset release --jobs 2 --verbose app -- --verbose app",
        ),
    ],
)
def test_the_arguments_of_a_program_are_repeated(
    arguments: Arguments, text: str
) -> None:
    assert suggest(arguments) == f"devflow4qt run{text}"


def test_a_command_without_the_options_of_build() -> None:
    options = argparse.Namespace(command="format", jobs=2, dry_run=False)
    assert suggest(Arguments.of(options)) == "devflow4qt format --jobs 2"


# How the line begins.


@pytest.mark.parametrize(
    ("path", "env", "name"),
    [
        pytest.param("{scripts}", {}, True, id="environment that is active"),
        pytest.param("{scripts}", {"UV": "uv"}, False, id="uv run"),
        pytest.param("{linked_scripts}", {"UV": "uv"}, False, id="uv run below a link"),
        pytest.param("{link}", {"UV": "uv"}, True, id="uv run, and also installed"),
        pytest.param(
            "{scripts}:{link}", {"UV": "uv"}, True, id="uv run in PATH, and installed"
        ),
        pytest.param("{folders}:{link}", {"UV": "uv"}, True, id="other folders"),
        pytest.param("{other}:{link}", {}, False, id="another installation first"),
        pytest.param("{link}:{other}", {}, True, id="another installation behind"),
        pytest.param("{scripts}:/usr/bin", IN_A_HOOK, False, id="hook"),
        pytest.param("{linked_scripts}", IN_A_HOOK, False, id="hook below a link"),
        pytest.param("{scripts}:{link}", IN_A_HOOK, True, id="hook, and installed"),
        pytest.param("{scripts}:{other}", IN_A_HOOK, False, id="hook, another behind"),
        pytest.param("{other}:{link}", IN_A_HOOK, False, id="hook, another first"),
        pytest.param(
            "{scripts}:{linked_scripts}:/usr/bin",
            {**IN_A_HOOK, "UV": "uv"},
            False,
            id="hook of a runner below uv run",
        ),
        pytest.param("", {}, False, id="an empty PATH"),
        pytest.param(".", {}, False, id="only from the current folder"),
        pytest.param(":/usr/bin", {}, False, id="only an empty entry"),
    ],
)
def test_the_beginning_of_the_line(
    *,
    path: str,
    env: dict[str, str],
    name: bool,
    tool_in_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    (other / "devflow4qt").write_text("#!/bin/sh\n", encoding="utf-8")
    (other / "devflow4qt").chmod(0o755)
    linked = tmp_path / "linked"
    linked.symlink_to(SCRIPTS)
    folders = {
        "scripts": SCRIPTS,
        "linked_scripts": linked,
        "link": tool_in_path,
        "other": other,
        "folders": "/nowhere:/usr/bin",
    }
    monkeypatch.setenv("PATH", path.format(**folders))
    for variable in ("UV", *IN_A_HOOK):  # the tests can run in a hook too
        monkeypatch.delenv(variable, raising=False)
    for variable, value in env.items():
        monkeypatch.setenv(variable, value)
    monkeypatch.chdir(tool_in_path)
    begin = "devflow4qt" if name else BY_PYTHON
    assert suggest(Arguments("build")) == f"{begin} build"


def test_an_installation_in_a_folder_that_sorts_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`uv run` puts `z/bin` into PATH; `a` is where the user has linked the tool."""
    own = tmp_path / "z/bin"
    own.mkdir(parents=True)
    (own / "devflow4qt").write_text("#!/bin/sh\n", encoding="utf-8")
    (own / "devflow4qt").chmod(0o755)
    (tmp_path / "a").mkdir()
    (tmp_path / "a/devflow4qt").symlink_to(own / "devflow4qt")
    monkeypatch.setattr(sys, "executable", str(own / "python"))
    monkeypatch.setenv("PATH", f"{own}:{tmp_path / 'a'}")
    monkeypatch.setenv("UV", "uv")
    assert suggest(Arguments("build")) == "devflow4qt build"


def test_the_beginning_without_a_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PATH")
    assert suggest(Arguments("build")) == f"{BY_PYTHON} build"


def test_a_python_whose_path_has_a_space(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = tmp_path / "a b/bin/python"
    monkeypatch.setattr(sys, "executable", str(python))
    assert suggest(Arguments("build")) == f"'{python}' -P -m devflow4qt build"


def test_an_environment_that_is_gone_after_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`uv run --with` and `--isolated` make one, and nobody can start the tool again.

    So nothing may be removed; the name of the tool at least tells what to run.
    """
    project = write_project(tmp_path / "demo")
    (project / "build").mkdir()
    write_record(project / "build", Record(project, accepted=False))
    chosen, arguments = Build(project, Path("build")), Arguments("build")
    python = tmp_path / "cache/builds-v0/.tmpFQsPpx/bin/python"
    monkeypatch.setattr(sys, "executable", str(python))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert suggest(arguments) == "devflow4qt build"
    assert remove_and(chosen, arguments) is None
    monkeypatch.setattr(sys, "executable", str(tmp_path / "archive-v0/x/bin/python"))
    assert remove_and(chosen, arguments)


# The pasted line.


def paste(
    line: str, here: Path, env: Mapping[str, str], stdin: int = subprocess.DEVNULL
) -> tuple[int, str]:
    """Run a line as a user pastes it; return its status and its last line."""
    pasted = subprocess.run(
        ["sh", "-c", line],
        cwd=here,
        env={**os.environ, **env},
        stdin=stdin,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return pasted.returncode, pasted.stderr.splitlines()[-1]


def moved_project(tool: Tool, tmp_path: Path) -> Path:
    """Build a project and give its folder another name."""
    old = write_project(tmp_path / "old", STEP)
    assert end(tool("build", cwd=old)) == (0, BUILT)
    return old.rename(tmp_path / "demo")


def offered(result: Result) -> str:
    """Return the line that a message offers to remove a build folder."""
    assert result.status == 2, result.err
    before, mark, line = result.last.partition(f"; build anew, {removes()}: ")
    assert mark, before
    return line


@pytest.mark.scenario("cli", "Offered command")
def test_a_line_for_a_user_of_uv_run(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    """`uv run` and `uvx` let the tool find a command that the shell does not know."""
    project = moved_project(tool, tmp_path)
    # It would hide the module of Python with this name.
    (project / "json.py").write_text("raise SystemExit(7)\n", encoding="utf-8")
    shell = "/usr/bin:/bin"
    run = {"UV": "/usr/bin/uv", "PATH": f"{SCRIPTS}:{shell}"}
    line = offered(tool("build", "-DDEMO=a b", cwd=project, env=run))
    assert line == f"rm -rf build/dev && {BY_PYTHON} build '-DDEMO=a b'"
    user = {"PATH": shell, "XDG_DATA_HOME": str(programs_home)}
    assert paste(line, project, user) == (0, BUILT)
    assert read_cache(project / "build/dev")["DEMO"] == "a b"


@pytest.mark.scenario("cli", "Offered command")
def test_a_line_after_the_real_uv_run(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    """Only uv itself shows which variables it sets for the tool.

    It takes the environment of these tests as it is, so it loads and installs nothing.
    """
    project = moved_project(tool, tmp_path)
    uv = os.environ.get("UV") or shutil.which("uv")
    assert uv
    shell = {"PATH": "/usr/bin:/bin", "XDG_DATA_HOME": str(programs_home)}
    # Those of the `uv run` that has started the tests.
    outer = ("UV", "VIRTUAL_ENV")
    env = {name: value for name, value in os.environ.items() if name not in outer}
    options = ["--no-sync", "--offline", "--project", str(Path(__file__).parents[1])]
    run = subprocess.run(
        [uv, "run", *options, "devflow4qt", "build"],
        cwd=project,
        env={**env, **shell, "UV_PROJECT_ENVIRONMENT": sys.prefix},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    line = offered(Result(run.returncode, run.stdout, run.stderr))
    assert f" && {SCRIPTS}/python" in line
    assert paste(line, project, shell) == (0, BUILT)


@pytest.mark.parametrize("below", ["", "CMakeFiles"])
@pytest.mark.parametrize("project_option", [False, True])
@pytest.mark.scenario("cli", "Offered command")
def test_a_line_for_a_user_in_the_build_folder(
    *,
    below: str,
    project_option: bool,
    tool: Tool,
    programs_home: Path,
    tmp_path: Path,
) -> None:
    """After `rm` there is no current folder any more, and no path leads out of it."""
    old, new = (fake_qt(tmp_path / f"q t/{n}", n) for n in ("6.8.3", "6.10.1"))
    project = write_project(tmp_path / "a demo", CORE)
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    here = project / "build/dev" / below
    up = "../../.." if below else "../.."
    options = ["--project", up] if project_option else []
    options += ["--qt-path", f"{up}/../q t/6.10.1"]
    result = tool("build", *options, cwd=here)
    line = result.last.partition(f", {removes()}: ")[2]
    named = f" --project '{project}'" if project_option else ""
    assert line == (
        f"cd '{project}' && rm -rf '{project}/build/dev' && "
        f"devflow4qt build{named} --qt-path '{new}'"
    )
    status, last = paste(line, here, {"XDG_DATA_HOME": str(programs_home)})
    assert (status, last) == (
        0,
        f"devflow4qt: built build/dev (Debug) with Qt 6.10.1 in {new}",
    )


@pytest.mark.parametrize(
    ("written", "named"),
    [
        ("..", "{project}/build"),
        ("../..", "{project}"),
        ("../../+qt", "{project}/+qt"),
        ("../../-qt", "{project}/-qt"),
        ("../../../q t", "{above}/q t"),
    ],
)
def test_a_qt_path_of_a_user_in_the_build_folder(
    written: str, named: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = write_project(tmp_path / "demo")
    folder = project / "build/dev"
    folder.mkdir(parents=True)
    write_record(folder, Record(project, accepted=False))
    monkeypatch.chdir(folder)
    arguments = Arguments("build", qt_path=Path(written))
    line = remove_and(Build(project, Path("build/dev")), arguments)
    qt_path = shlex.quote(named.format(project=project, above=tmp_path))
    assert line == (
        f"cd {project} && rm -rf {folder} && devflow4qt build --qt-path {qt_path}"
    )


@pytest.mark.parametrize("below", ["", "build/dev"])
def test_a_line_that_removes_a_folder_starts_no_program(
    below: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The program could need a file that is removed."""
    project = write_project(tmp_path / "demo")
    folder = project / "build/dev"
    folder.mkdir(parents=True)
    write_record(folder, Record(project, accepted=False))
    monkeypatch.chdir(project / below)
    arguments = Arguments(
        "run", preset="release", jobs=2, names=["app"], behind=["build/dev/notes.txt"]
    )
    line = remove_and(Build(project, Path("build/dev")), arguments)
    assert line is not None
    assert line.endswith("build/dev && devflow4qt build --preset release --jobs 2")


def test_a_user_in_the_folder_to_which_a_link_leads(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "old", STEP)
    (project / "out").mkdir()
    (project / "build").mkdir()
    (project / "build/dev").symlink_to("../out")
    assert tool("build", cwd=project).status == 0
    project = project.rename(tmp_path / "demo")
    line = offered(tool("build", cwd=project / "out"))
    assert line == (f"cd {project} && rm -rf {project}/build/dev && devflow4qt build")
    user = {"XDG_DATA_HOME": str(programs_home)}
    assert paste(line, project / "out", user) == (0, BUILT)


def test_a_line_on_a_terminal(tool: Tool, programs_home: Path, tmp_path: Path) -> None:
    """There `rm` without -f asks for each file without the right to write.

    Git writes its objects so, and FetchContent has a repository below `_deps`.
    """
    project = moved_project(tool, tmp_path)
    objects = project / "build/dev/_deps/a-src/.git/objects/pack"
    objects.mkdir(parents=True)
    (objects / "a.pack").touch(mode=0o444)
    line = offered(tool("build", cwd=project))
    user = {"XDG_DATA_HOME": str(programs_home)}
    terminal, stdin = pty.openpty()
    try:
        os.write(terminal, b"n\n" * 9)
        assert paste(line, project, user, stdin) == (0, BUILT)
    finally:
        os.close(terminal)
        os.close(stdin)
    assert not objects.exists()


# What the run that follows needs.


@pytest.mark.parametrize(
    ("options", "is_offered"),
    [
        pytest.param({"qt_path": "build/dev/qt"}, False, id="Qt in the folder"),
        pytest.param({"qt_path": "build/dev/../../qt"}, False, id="Qt through it"),
        pytest.param({"qt_path": "link"}, False, id="Qt in it through a link"),
        pytest.param({"qt_path": "build/qt"}, True, id="Qt beside it"),
        pytest.param({"project": "build/dev/../.."}, False, id="project through it"),
        pytest.param({"project": "."}, True, id="project"),
        pytest.param(
            {"defines": ["CMAKE_TOOLCHAIN_FILE=build/dev/conan.cmake"]},
            False,
            id="a file in it",
        ),
        pytest.param(
            {"defines": ["CMAKE_TOOLCHAIN_FILE:FILEPATH=conan.cmake"]},
            False,
            id="a tool chain file, which CMake looks for in it first",
        ),
        pytest.param(
            {"defines": ["A:PATH=/x;{project}/build/dev/qt", "B=1"]},
            False,
            id="one of several paths",
        ),
        pytest.param(
            {"defines": ["A=ON", "B=", "C=build/developer", "D=/x;build"]},
            True,
            id="other values",
        ),
        pytest.param(
            {"defines": ["CMAKE_INSTALL_PREFIX=build/dev/install"]},
            True,
            id="what is not there",
        ),
        pytest.param({"defines": [f"FLAGS={'x' * 9999}"]}, True, id="no path at all"),
    ],
)
def test_what_the_line_needs_is_not_removed(
    options: dict[str, str | list[str]],
    is_offered: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = write_project(tmp_path / "demo")
    folder = project / "build/dev"
    for place in (folder, project / "build", project):
        (place / "qt").mkdir(parents=True)
    (folder / "conan.cmake").touch()
    write_record(folder, Record(project, accepted=False))
    (project / "link").symlink_to("build/dev/qt")
    # The variables of CMake count from the project, the other paths from here.
    monkeypatch.chdir(tmp_path if "defines" in options else project)
    defines = [text.format(project=project) for text in options.get("defines", [])]
    paths = {
        name: Path(str(options[name])) if name in options else None
        for name in ("project", "qt_path")
    }
    line = remove_and(
        Build(project, Path("build/dev")),
        Arguments("build", paths["project"], qt_path=paths["qt_path"], defines=defines),
    )
    assert (line is not None) is is_offered


def test_what_a_variable_of_the_caller_names_is_not_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run that follows has it too."""
    project = write_project(tmp_path / "demo", files={"build/dev/conan.cmake": ""})
    write_record(project / "build/dev", Record(project, accepted=False))
    chosen = Build(project, Path("build/dev"))
    assert remove_and(chosen, Arguments("build"))
    monkeypatch.setenv("CMAKE_TOOLCHAIN_FILE", "conan.cmake")
    assert remove_and(chosen, Arguments("build")) is None


@pytest.mark.parametrize("cache", [True, False], ids=["cache", "no cache"])
@pytest.mark.parametrize(
    ("toolchain", "is_offered"),
    [("generators/conan.cmake", False), (r"${sourceDir}/conan.cmake", True)],
)
def test_a_toolchain_file_is_not_removed(
    *,
    toolchain: str,
    is_offered: bool,
    cache: bool,
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """Conan writes one into the build folder, and a preset that names it there."""
    old, new = (fake_qt(tmp_path / f"qt/{n}", n) for n in ("6.8.3", "6.10.1"))
    files = {"build/mine/generators/conan.cmake": "", "conan.cmake": ""}
    project = write_project(tmp_path / "demo", CORE, files=files)
    preset = {"name": "mine", "binaryDir": r"${sourceDir}/build/mine"}
    write_presets(project, {**preset, "toolchainFile": toolchain})
    options = ("--preset", "mine", "-G", "Ninja")
    env = {"CMAKE_PREFIX_PATH": str(old)}
    made = plain_cmake(programs, project, *options, env=env, folder="build/mine")
    assert made.returncode == 0, made.stderr
    assert tool("build", "--preset", "mine", cwd=project, env=env).status == 0
    if not cache:
        (project / "build/mine" / CACHE).unlink()
    moved = tmp_path / "moved"
    for here, more in ((project, ["--qt-path", str(new)]), (moved, [])):
        if here == moved:
            project.rename(moved)
        result = tool("build", "--preset", "mine", *more, cwd=here)
        assert result.status == 2
        assert ("rm -rf " in result.last) is is_offered
        another = "give the preset 'mine' another binaryDir"
        assert (another in result.last) is not is_offered


@pytest.mark.parametrize(
    ("more", "is_offered"),
    [
        pytest.param({"toolchainFile": "gen/conan.cmake"}, False, id="tool chain"),
        pytest.param(
            {"cacheVariables": {"A": "/x;${sourceDir}/build/dev/gen/conan.cmake"}},
            False,
            id="one of several paths",
        ),
        pytest.param(
            {"cacheVariables": {"A": "build/dev/gen/conan.cmake"}},
            False,
            id="path from the project",
        ),
        pytest.param(
            {"environment": {"A": "$penv{PATH}:${sourceDir}/build/dev/gen"}},
            False,
            id="variable of the environment",
        ),
        pytest.param(
            {
                "toolchainFile": "conan.cmake",
                "installDir": "${sourceDir}/build/dev/install",
                "cacheVariables": {"A": "ON", "B": "", "C": "gen", "D": "gen;build"},
                "environment": {"E": "", "F": "build:"},
            },
            True,
            id="nothing that is there and in the folder",
        ),
    ],
)
def test_what_a_preset_names_is_not_removed(
    more: dict[str, object], is_offered: bool, tool: Tool, tmp_path: Path
) -> None:
    """A new preset can name what the cache of the folder does not know yet."""
    old, new = (fake_qt(tmp_path / f"qt/{n}", n) for n in ("6.8.3", "6.10.1"))
    project = write_project(tmp_path / "demo", CORE, files={"conan.cmake": ""})
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    write_project(project, CORE, files={"build/dev/gen/conan.cmake": ""})
    write_presets(project, {"name": "dev", **more})
    result = tool("build", "--qt-path", str(new), cwd=project)
    assert result.status == 2
    assert ("rm -rf " in result.last) is is_offered, result.last


def test_a_toolchain_file_that_an_option_replaces(tool: Tool, tmp_path: Path) -> None:
    """The run after the offered one gets that of the preset again."""
    old, new = (fake_qt(tmp_path / f"qt/{n}", n) for n in ("6.8.3", "6.10.1"))
    project = write_project(tmp_path / "demo", CORE, files={"own.cmake": ""})
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    write_project(project, CORE, files={"build/dev/conan.cmake": ""})
    options = ["--qt-path", str(new), "-DCMAKE_TOOLCHAIN_FILE=own.cmake"]
    assert "rm -rf " in tool("build", *options, cwd=project).last
    write_presets(project, {"name": "dev", "toolchainFile": "conan.cmake"})
    assert "rm -rf " not in tool("build", *options, cwd=project).last


@pytest.mark.parametrize("why", ["link", "moved folder"])
def test_a_toolchain_file_that_the_cache_names_in_another_way(
    why: str, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", files={"build/dev/conan.cmake": ""})
    folder = project / "build/dev"
    write_record(folder, Record(project, accepted=False))
    chosen, arguments = Build(project, Path("build/dev")), Arguments("build")
    assert remove_and(chosen, arguments)
    (tmp_path / "link").symlink_to(project)
    file, made = tmp_path / "link/build/dev/conan.cmake", folder
    if why == "moved folder":
        made = tmp_path / "old/build/dev"
        file = made / "conan.cmake"
    (folder / CACHE).write_text(
        f"CMAKE_CACHEFILE_DIR:INTERNAL={made}\nCMAKE_TOOLCHAIN_FILE:PATH={file}\n",
        encoding="utf-8",
    )
    assert remove_and(chosen, arguments) is None


def test_a_line_that_does_not_fit_in_a_message(tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", files={"build/dev/file": ""})
    write_record(project / "build/dev", Record(project, accepted=False))
    chosen = Build(project, Path("build/dev"))
    assert remove_and(chosen, Arguments("test", names=["a b"]))
    assert remove_and(chosen, Arguments("test", names=["a\nb"])) is None
    # In the place of `run` the line only builds, without the arguments of the program.
    assert remove_and(chosen, Arguments("run", behind=["a\nb"]))


def test_the_python_of_the_tool_is_not_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Some projects keep their environment in `build/`."""
    project = write_project(tmp_path / "demo")
    (project / "build/.venv/bin").mkdir(parents=True)
    (project / "build/.venv/bin/python").symlink_to(sys.executable)
    write_record(project / "build", Record(project, accepted=False))
    chosen, arguments = Build(project, Path("build")), Arguments("build")
    assert remove_and(chosen, arguments)
    monkeypatch.setattr(sys, "executable", str(project / "build/.venv/bin/python"))
    assert remove_and(chosen, arguments) is None


def test_a_user_in_a_project_that_is_named_the_long_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With `--project ../demo` the user is in the folder of the project all the same."""
    project = write_project(tmp_path / "demo")
    (project / "build").mkdir()
    write_record(project / "build", Record(project, accepted=False))
    monkeypatch.chdir(project)
    chosen = Build(project / "../demo", Path("build"))
    line = remove_and(chosen, Arguments("build", Path("../demo")))
    assert line == "rm -rf build && devflow4qt build --project ../demo"


@pytest.mark.parametrize("qt", ["build/dev/qt", "out/dev/qt"])
def test_what_is_behind_a_link_above_the_build_folder_is_not_removed(
    qt: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`rm` follows this link, so it removes what is in the folder behind it."""
    project = write_project(tmp_path / "demo")
    (project / "out/dev/qt").mkdir(parents=True)
    (project / "build").symlink_to("out")
    write_record(project / "build/dev", Record(project, accepted=False))
    monkeypatch.chdir(project)
    chosen = Build(project, Path("build/dev"))
    assert remove_and(chosen, Arguments("build"))
    assert remove_and(chosen, Arguments("build", qt_path=Path(qt))) is None


@pytest.mark.parametrize(
    ("preset", "options", "below"),
    [
        pytest.param({}, ["-DKEEP=build/dev/gen"], "", id="an option beside a preset"),
        pytest.param(
            {"environment": {"KEEP": "build/dev/gen"}},
            [],
            "src",
            id="a relative path of its environment",
        ),
    ],
)
def test_what_a_run_with_a_preset_names_is_not_removed(
    preset: dict[str, object],
    options: list[str],
    below: str,
    tool: Tool,
    tmp_path: Path,
) -> None:
    """Relative paths count from the project, wherever the user is."""
    old, new = (fake_qt(tmp_path / f"qt/{n}", n) for n in ("6.8.3", "6.10.1"))
    project = write_project(tmp_path / "demo", CORE, files={"src/a.txt": ""})
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    write_project(project, CORE, files={"build/dev/gen/a.txt": ""})
    write_presets(project, {"name": "dev", **preset})
    result = tool("build", "--qt-path", str(new), *options, cwd=project / below)
    assert result.status == 2
    assert "rm -rf " not in result.last

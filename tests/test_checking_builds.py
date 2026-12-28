"""The step `build` of `check`, what holds for all of its builds, and their Qt."""

import argparse
import os
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import cli
from devflow4qt.build import Plan, Ready, Steps
from devflow4qt.build_choice import OwnBuild
from devflow4qt.check_builds import (
    HIDING,
    BuildPart,
    Builds,
    about_compilers,
    about_sanitizers,
    about_warnings,
    check_cmake_version,
    ignore_hiding_variables,
)
from devflow4qt.check_folders import held
from devflow4qt.cmake import Compiler, Model, read_cache
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import Command, stop_by_signals
from devflow4qt.programs import Program
from devflow4qt.record import RECORD
from devflow4qt.suggest import Arguments
from tests.samples_check import (
    CHECKS,
    FORMATTED,
    MAIN,
    PLAIN,
    TIDY_SETTINGS,
    WHOLE,
    command_below,
    line_of,
    run_in,
)
from tests.samples_format import CPP, CPP_DONE, NOTHING_CHANGED, ONLY_CLANG, Tool
from tests.support import (
    ISOLATED,
    KIT,
    PREFIXES,
    STEP,
    cmake_lines,
    contents,
    end,
    fake_qt,
    git_project,
    lock,
    notices,
    plain_cmake,
    run_as_user,
    snapshot,
    write_presets,
    write_project,
    write_pyproject,
)

STRICT: Final = "build/check/strict-gcc"
ASAN: Final = "build/check/asan"
BUILDS: Final = (STRICT, ASAN)
DRY: Final = "--dry-run"
ONLY: Final = "only a real run can find out "
AS_ERRORS: Final = "CMAKE_COMPILE_WARNING_AS_ERROR"
# What stands above the command that goes on after a compiler error.
GO_ON: Final = "devflow4qt: after you have corrected that, this goes on building:"
# What the line of the step ends with for a project without a language.
NOTHING_COMPILED: Final = "; no target in C or C++"

WALL: Final = "add_compile_options(-Wall)\n"
UNUSED: Final = "int unused_a() { int warned_a; return 0; }\n"
USED: Final = "int unused_a() { return 0; }\n"
# A program and a test that starts it.
APP: Final = f"""{WALL}\
enable_testing()
add_executable(app main.cpp)
add_test(NAME runs COMMAND app)
"""
WARNED_MAIN: Final = "int main() { int warned; return 0; }\n"
WITH_QT: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n"


@pytest.fixture
def app(tmp_path: Path) -> Path:
    """A program in C++ with a test, outside of a repository."""
    return write_project(
        tmp_path / "demo", APP, languages="CXX", files={"main.cpp": MAIN}
    )


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """A project without a language, so its builds take no time."""
    return write_project(tmp_path / "demo", STEP)


def write(project: Path, name: str, text: str) -> None:
    (project / name).write_text(text, encoding="utf-8")


def path_with(folder: Path, *names: str) -> str:
    """Return a PATH with only these programs."""
    folder.mkdir()
    for name in names:
        found = shutil.which(name)
        assert found
        (folder / name).symlink_to(found)
    return str(folder)


# --- The build


@pytest.mark.scenario("check", "Build of the daily work")
def test_the_build_of_the_daily_work(tool: Tool, app: Path) -> None:
    assert tool("build", cwd=app).status == 0
    write(app, "main.cpp", "int main() { return missing; }\n")
    before = snapshot(app / "build/dev")
    result = tool("check", cwd=app)
    assert result.status == 1
    assert line_of(result, "build").startswith("build failed: ")
    assert snapshot(app / "build/dev") == before


@pytest.mark.scenario("check", "Warning")
def test_a_warning(tool: Tool, tmp_path: Path) -> None:
    files = {**PLAIN, TIDY_SETTINGS: CHECKS, "main.cpp": WARNED_MAIN}
    project = git_project(tmp_path / "demo", files)
    result = tool("check", cwd=project)
    assert result.status == 1
    assert "-Werror=unused-variable" in result.out + result.err
    assert result.last.startswith(
        "devflow4qt: build failed; test, asan and clang-tidy did not run; no step "
        "passed; format was left out; build: "
    )
    assert "clang-tidy begins" not in result.err
    assert contents(project / ASAN) == {}


def test_the_commands_of_the_build(
    tool: Tool,
    app: Path,
    programs: Mapping[str, Program],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    result = tool("check", "build", "-j", "3", cwd=app)
    assert result.status == 0, result.err
    cmake, ninja = programs["cmake"].path, programs["ninja"].path
    assert cmake_lines(result.err) == [
        f"env CCACHE_DISABLE=1 CC=gcc CXX=g++ {cmake} -B {STRICT} -G Ninja "
        f"-DCMAKE_MAKE_PROGRAM={ninja} -DCMAKE_BUILD_TYPE=Release "
        f"-DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON -D{AS_ERRORS}=ON --log-level=NOTICE",
        f"env CCACHE_DISABLE=1 QT_QPA_PLATFORM=offscreen {cmake} --build {STRICT} "
        "-j 3 -- --quiet -k 20",
    ]


@pytest.mark.parametrize("arguments", [("build",), ()], ids=["build", "all"])
def test_a_dry_run(arguments: tuple[str, ...], tool: Tool, app: Path) -> None:
    """It prints the commands of the real run, but for the tests that nobody knows."""
    before = snapshot(app)
    dry = tool("check", *arguments, DRY, cwd=app)
    assert dry.status == 0, dry.err
    assert snapshot(app) == before
    assert line_of(dry, "build") == f"build would run: {STRICT}"
    result = tool("check", *arguments, cwd=app)
    assert result.status == 0, result.err
    assert cmake_lines(dry.out) == cmake_lines(result.err)


@pytest.mark.scenario("check", "Warning that Debug does not show")
def test_a_warning_that_debug_does_not_show(tool: Tool, app: Path) -> None:
    """The definition is that of the targets of Qt."""
    definition = "$<$<NOT:$<CONFIG:Debug>>:QT_NO_DEBUG>"
    lists = app / "CMakeLists.txt"
    text = lists.read_text(encoding="utf-8")
    write(
        app,
        "CMakeLists.txt",
        f"{text}target_compile_definitions(app PRIVATE {definition})\n",
    )
    source = """\
int main() {
    int only_in_debug = 0;
#ifndef QT_NO_DEBUG
    return only_in_debug;
#endif
}
"""
    write(app, "main.cpp", source)
    debug = tool("build", cwd=app)
    assert (debug.status, "only_in_debug" in debug.out + debug.err) == (0, False)
    result = tool("check", "build", cwd=app)
    assert result.status == 1
    assert re.search(
        r"error: unused variable .only_in_debug. \[-Werror=unused-variable\]",
        result.out,
    )


@pytest.mark.scenario("check", "Two warnings")
def test_two_warnings(tool: Tool, tmp_path: Path) -> None:
    files = {"a.cpp": UNUSED, "b.cpp": UNUSED.replace("_a", "_b")}
    body = f"{WALL}add_library(both STATIC a.cpp b.cpp)\n"
    project = write_project(tmp_path / "demo", body, languages="CXX", files=files)
    result = tool("check", "build", "-j", "1", cwd=project)
    assert result.status == 1
    for name in ("warned_a", "warned_b"):
        assert re.search(rf"error: unused variable .{name}.", result.out), name


@pytest.mark.scenario("check", "Library of others")
def test_a_library_of_others(tool: Tool, tmp_path: Path) -> None:
    body = f"""{WALL}\
set({AS_ERRORS} OFF)
add_subdirectory(others)
unset({AS_ERRORS})
add_executable(app main.cpp)
"""
    files = {
        "main.cpp": MAIN,
        "others/CMakeLists.txt": "add_library(others STATIC a.cpp)\n",
        "others/a.cpp": UNUSED,
    }
    project = write_project(tmp_path / "demo", body, languages="CXX", files=files)
    result = tool("check", "build", cwd=project)
    assert result.status == 0, result.err
    assert line_of(result, "build").endswith("; warnings are no errors in others")
    write(project, "main.cpp", WARNED_MAIN)
    assert tool("check", "build", cwd=project).status == 1


@pytest.mark.scenario("check", "Computer with only clang")
def test_a_computer_with_only_clang(tool: Tool, tmp_path: Path) -> None:
    clang = next(
        filter(None, (shutil.which(f"clang++{n}") for n in ("", "-20", "-18"))), None
    )
    if clang is None:
        pytest.skip("this computer has no clang")
    path = path_with(tmp_path / "bin", "ar", "ranlib", "ld")
    (tmp_path / "bin/clang++").symlink_to(clang)
    (tmp_path / "bin/clang").symlink_to(clang.replace("clang++", "clang"))
    project = write_project(
        tmp_path / "demo", APP, languages="CXX", files={"main.cpp": MAIN}
    )
    result = tool("check", "build", cwd=project, env={"PATH": path})
    assert result.status == 0, result.err
    assert re.search(r"without Qt 6, compiled by Clang \d+\.", line_of(result, "build"))


@pytest.mark.scenario("check", "Computer without a compiler")
def test_a_computer_without_a_compiler(tool: Tool, tmp_path: Path) -> None:
    lists = (
        f"cmake_minimum_required(VERSION 3.21)\n{ISOLATED}project(demo LANGUAGES CXX)\n"
    )
    files = {**WHOLE, "CMakeLists.txt": lists + APP, "src/a.cpp": CPP_DONE}
    del files[".gersemirc"]
    project = git_project(tmp_path / "demo", files)
    env = {"PATH": path_with(tmp_path / "bin", "git")}
    result = tool("check", cwd=project, env=env)
    assert result.status == 3
    assert line_of(result, "format").startswith("format passed: 2 files")
    for step in ("test", "asan", "clang-tidy"):
        assert line_of(result, step) == f"{step} did not run: build could not run"
    assert (
        f"build: CMake has found no C++ compiler for {STRICT}; install one, on Ubuntu "
        "with: sudo apt install g++; to check again: "
    ) in result.last
    write(project, "src/a.cpp", CPP)
    assert tool("check", cwd=project, env=env).status == 1


def test_a_program_that_cannot_be_installed(
    tool: Tool, app: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The step build says it, and no other one tries it again."""
    monkeypatch.delenv("UV", raising=False)
    env = {"XDG_DATA_HOME": str(tmp_path / "data"), "PATH": "/none"}
    result = tool("check", cwd=app, env=env)
    assert result.status == 3
    assert line_of(result, "build").startswith("build could not run: uv ")
    for step in ("test", "asan"):
        assert line_of(result, step) == f"{step} did not run: build could not run"
    assert "build begins" not in result.err
    assert not (app / "build").exists()


def test_a_dry_run_without_the_programs(tool: Tool, app: Path, tmp_path: Path) -> None:
    """Each is installed once, whatever the number of the builds is."""
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    dry = tool("check", DRY, cwd=app, env=env)
    assert dry.status == 0, dry.err
    assert dry.out.count("pip install") == 2
    assert not (tmp_path / "data").exists()


@pytest.fixture
def old_cmake(programs_home: Path, tmp_path: Path) -> dict[str, str]:
    """The variables of a user who has CMake 3.22.6; really it is that of the tool."""
    data = tmp_path / "data/devflow4qt/programs"
    data.mkdir(parents=True)
    for folder in (programs_home / "devflow4qt/programs").iterdir():
        name = re.sub(r"^cmake-.*", "cmake-3.22.6", folder.name)
        (data / name).symlink_to(folder)
    return {"XDG_DATA_HOME": str(tmp_path / "data")}


@pytest.mark.scenario("check", "Older CMake of a project")
def test_an_older_cmake_of_a_project(
    tool: Tool, old_cmake: dict[str, str], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", files=FORMATTED)
    write_pyproject(project, '"cmake==3.22.6"')
    lock(project)
    git_project(project, FORMATTED)
    before = snapshot(project)
    for options in ((), (DRY,), ("test",)):
        result = tool("check", *options, cwd=project, env=old_cmake)
        assert end(result) == (
            2,
            "devflow4qt: CMake 3.22.6, the version of uv.lock, is too old for the step "
            "build: only 3.24 and later can make the warnings of the compiler errors; "
            "name a later one in the group dev of pyproject.toml and run uv lock",
        )
        assert " begins" not in result.err
    assert snapshot(project) == before
    assert tool("check", "format", cwd=project, env=old_cmake).status == 0


@pytest.mark.parametrize("version", ["3.24.0", "3.30", "4.0.0-rc1", ""])
def test_a_cmake_that_is_new_enough(version: str) -> None:
    """A dry run can have none whose version it knows."""
    check_cmake_version(Program("cmake", version, Path("cmake"), "uv.lock"), "x", "y")


@pytest.mark.parametrize("version", ["3.23.5", "2.8.12", "3.9"])
def test_a_cmake_that_is_too_old_for_another_command(version: str) -> None:
    cmake = Program("cmake", version, Path("cmake"), "uv.lock")
    with pytest.raises(ToolError) as error:
        check_cmake_version(cmake, "the hook", "can leave it out")
    assert (error.value.status, str(error.value)) == (
        Status.WRONG,
        f"CMake {version}, the version of uv.lock, is too old for the hook: only 3.24 "
        "and later can leave it out; name a later one in the group dev of "
        "pyproject.toml and run uv lock",
    )


# --- What a user can change


@pytest.mark.scenario("check", "Preset of the project")
def test_a_preset_of_the_project(tool: Tool, app: Path) -> None:
    lists = (app / "CMakeLists.txt").read_text(encoding="utf-8")
    needs = 'if(NOT NEEDED)\n    message(FATAL_ERROR "NEEDED")\nendif()\n'
    write(app, "CMakeLists.txt", lists + needs)
    preset = {
        "name": "strict-gcc",
        "binaryDir": "${sourceDir}/out/strict",
        "cacheVariables": {"NEEDED": "yes"},
    }
    write_presets(app, preset)
    result = tool("check", "build", cwd=app)
    assert result.status == 0, result.err
    assert line_of(result, "build").startswith(f"build passed: {STRICT} (Release) ")
    assert read_cache(app / STRICT)["NEEDED"] == "yes"
    write(app, "main.cpp", WARNED_MAIN)
    assert tool("check", "build", cwd=app).status == 1
    assert not (app / "out").exists()


@pytest.mark.scenario("check", "Preset that is less strict")
def test_a_preset_that_is_less_strict(tool: Tool, app: Path) -> None:
    write(app, "main.cpp", WARNED_MAIN)
    values = {"CMAKE_BUILD_TYPE": "Debug", AS_ERRORS: "OFF"}
    write_presets(app, {"name": "strict-gcc", "cacheVariables": values})
    result = tool("check", "build", cwd=app)
    assert result.status == 0, result.err
    line = line_of(result, "build")
    assert line.startswith(
        f"build passed: {STRICT} (Debug) without Qt 6, compiled by GCC "
    )
    assert line.endswith("; warnings are no errors")


def test_warnings_that_the_project_switches_off(tool: Tool, app: Path) -> None:
    """With -w the compiler says nothing, so -Werror has nothing to refuse."""
    write(app, "main.cpp", WARNED_MAIN)
    result = tool("check", "build", "-DCMAKE_CXX_FLAGS=-w", cwd=app)
    assert result.status == 0, result.err
    assert line_of(result, "build").endswith("; warnings are no errors")


def test_a_build_that_compiles_nothing(tool: Tool, plain: Path) -> None:
    result = tool("check", "build", cwd=plain)
    assert result.status == 0, result.err
    assert line_of(result, "build") == (
        f"build passed: {STRICT} (Release) without Qt 6{NOTHING_COMPILED}"
    )


def test_presets_that_do_not_count(tool: Tool, plain: Path) -> None:
    write_presets(plain, {"name": "mine"})
    result = tool("check", "build", cwd=plain)
    assert result.status == 0, result.err
    assert notices(result.err) == [
        f"no preset of the project is named strict-gcc, so {STRICT} is built without "
        'one, and the others do not count: "mine"; a preset of this name can have settings for it'
    ]


@pytest.mark.scenario("check", "Wrong argument for a build")
def test_a_wrong_argument_for_a_build(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**FORMATTED, "src/a.cpp": CPP})
    (tmp_path / "none").mkdir()
    result = tool("check", "--qt-path", str(tmp_path / "none"), cwd=project)
    assert result.status == 2
    assert f"--qt-path {tmp_path}/none leads to no Qt 6" in result.last
    assert " begins" not in result.err
    assert not (project / "build").exists()


def test_the_options_of_build(tool: Tool, plain: Path) -> None:
    """All but `--preset`, and each stays in the command that checks again."""
    refused = tool("check", "--preset", "dev", cwd=plain)
    assert (refused.status, "--preset" in refused.last) == (2, True)
    write_project(plain, 'message(FATAL_ERROR "no")\n')
    result = tool("check", "build", "-DA=1", "-D", "B=2", "-j", "2", cwd=plain)
    assert result.last.endswith(
        "; to check again: devflow4qt check -DA=1 -DB=2 --jobs 2 build"
    )


# --- Variables that would hide an error


@pytest.mark.scenario("check", "Warnings that are switched off")
def test_warnings_that_are_switched_off(tool: Tool, app: Path) -> None:
    write(app, "main.cpp", WARNED_MAIN)
    result = tool("check", "build", cwd=app, env={"CXXFLAGS": "-w"})
    assert result.status == 1
    assert notices(result.err) == [
        "CXXFLAGS of the caller does not count here; a preset of the project can set it"
    ]


def test_the_variables_that_do_not_count(tool: Tool, plain: Path) -> None:
    """An empty one says nothing, and a run that builds nothing leaves them alone."""
    names = ("CFLAGS", "CXXFLAGS", "LDFLAGS", "GTEST_FILTER")
    # With GTEST_REPEAT=0 a test of GoogleTest passes without running.
    options = (
        *("ASAN_OPTIONS", "LSAN_OPTIONS", "UBSAN_OPTIONS"),
        *("GTEST_REPEAT", "GTEST_TOTAL_SHARDS", "GTEST_SHARD_INDEX"),
        "TESTBRIDGE_TEST_ONLY",
    )
    write_project(
        plain,
        "set(job env ${CMAKE_SOURCE_DIR}/job.sh ${CMAKE_BINARY_DIR})\n"
        "execute_process(COMMAND ${job}/configured)\n"
        "add_custom_target(step ALL COMMAND ${job}/built)\n",
        files={"job.sh": '#!/bin/sh\nenv | cut -d= -f1 >"$1"\n'},
    )
    (plain / "job.sh").chmod(0o755)
    env = {**dict.fromkeys((*names, *options), "x"), "LDFLAGS": ""}
    result = tool("check", "build", cwd=plain, env=env)
    assert result.status == 0, result.err
    (said,) = notices(result.err)
    assert said == (
        "CFLAGS, CXXFLAGS, ASAN_OPTIONS, LSAN_OPTIONS, UBSAN_OPTIONS, GTEST_FILTER, "
        "GTEST_REPEAT, GTEST_TOTAL_SHARDS, GTEST_SHARD_INDEX and TESTBRIDGE_TEST_ONLY of "
        "the caller do not count here; a preset of the project can set them"
    )
    for name in ("configured", "built"):
        seen = (plain / STRICT / name).read_text(encoding="utf-8").split()
        assert not {*names, *options} & set(seen), name
        assert "CCACHE_DISABLE" in seen
    nothing_built = tool("check", "format", cwd=plain, env=env)
    assert notices(nothing_built.err) == []


def test_variables_that_go_without_a_word(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Git gives some to its hooks, and no user has set them."""
    of_git = ("GIT_DIR", "GIT_PREFIX", "GIT_INDEX_FILE")
    for name in (*HIDING, *of_git):
        monkeypatch.delenv(name, raising=False)
    for name in ("CXXFLAGS", "GIT_DIR", "GIT_PREFIX"):
        monkeypatch.setenv(name, "x")
    with stop_by_signals():
        ignore_hiding_variables(Output(), of_git)
        assert not {"CXXFLAGS", *of_git} & os.environ.keys()
        line = Command(("make",), tmp_path).text()
    assert line == "env -u CXXFLAGS -u GIT_DIR -u GIT_PREFIX CCACHE_DISABLE=1 make"
    assert notices(capfd.readouterr().err) == [
        "CXXFLAGS of the caller does not count here; a preset of the project can set it"
    ]


@pytest.fixture
def of_the_caller(monkeypatch: pytest.MonkeyPatch) -> tuple[str, ...]:
    """Variables that a developer can have set: `check` ignores them, or a help shows it."""
    names = (
        *("CFLAGS", "CXXFLAGS", "LDFLAGS", "ASAN_OPTIONS", "LSAN_OPTIONS"),
        *("UBSAN_OPTIONS", "GTEST_FILTER", "GTEST_REPEAT", "GTEST_TOTAL_SHARDS"),
        *("GTEST_SHARD_INDEX", "TESTBRIDGE_TEST_ONLY", "COLUMNS", "LINES"),
    )
    for name in names:
        monkeypatch.setenv(name, "x")
    return names


def test_the_tests_get_no_variable_that_changes_a_result(
    of_the_caller: tuple[str, ...], home: Path
) -> None:
    """Otherwise the shell of a developer changes the lines that a test expects.

    A narrow terminal breaks the lines of a help in the middle of a name.
    """
    assert [name for name in of_the_caller if name in os.environ] == []


# --- After a failure


@pytest.mark.scenario("check", "Warning that was corrected")
def test_a_warning_that_was_corrected(tool: Tool, tmp_path: Path) -> None:
    files = {"a.cpp": UNUSED, "b.cpp": "int b() { return 0; }\n", "main.cpp": MAIN}
    body = f"""{WALL}\
add_library(first STATIC b.cpp)
add_library(second STATIC a.cpp)
add_executable(app main.cpp)
target_link_libraries(app PRIVATE first second)
"""
    project = write_project(tmp_path / "demo", body, languages="CXX", files=files)
    env = {"CXXFLAGS": "-w"}  # as it is still set in the shell of the user
    result = tool("check", "build", cwd=project, env=env)
    assert result.status == 1
    line = command_below(result, GO_ON)
    before = (project / STRICT / "libfirst.a").stat().st_mtime_ns
    wrong = run_in(project, line, env)
    assert (wrong.status, "-Werror=unused-variable" in wrong.out) == (1, True)
    write(project, "a.cpp", USED)
    right = run_in(project, line, env)
    assert right.status == 0, right.out
    assert (project / STRICT / "app").exists()
    assert (project / STRICT / "libfirst.a").stat().st_mtime_ns == before


def test_the_command_that_goes_on_from_another_folder(
    tool: Tool, tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "demo",
        f"{WALL}add_library(first STATIC a.cpp)\n",
        languages="CXX",
        files={"a.cpp": UNUSED},
    )
    (project / "sub").mkdir()
    result = tool("check", "build", cwd=project / "sub")
    assert result.status == 1
    title = f"{GO_ON.removesuffix(':')}, in the folder {project}:"
    line = command_below(result, title)
    write(project, "a.cpp", USED)
    right = run_in(project, line)
    assert right.status == 0, right.out


def test_no_command_goes_on_after_an_error_of_configuring(
    tool: Tool, plain: Path
) -> None:
    write_project(plain, 'message(FATAL_ERROR "no")\n')
    result = tool("check", "build", cwd=plain)
    assert line_of(result, "build") == (
        f"build failed: configuring {STRICT} with CMake failed; correct what is "
        "reported above"
    )
    assert GO_ON not in result.err


# --- What the other steps get


@pytest.mark.parametrize("exports", [True, False])
@pytest.mark.parametrize("value", [None, "OFF"])
def test_the_build_for_the_other_steps(
    value: str | None,
    exports: bool,
    tool: Tool,
    app: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The step clang-tidy needs the commands of the compiler, unless a preset says no."""
    if value:
        values = {"CMAKE_EXPORT_COMPILE_COMMANDS": value}
        write_presets(app, {"name": "strict-gcc", "cacheVariables": values})
    known: list[Ready | None] = []

    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        given = Arguments.of(arguments)
        builds = Builds(project, given, output)
        builds.exports_commands = exports
        part = BuildPart(given, builds, output)
        part.prepare()
        with held(project, output) as folders:
            folders.look(part.folders, part.needed())
            folders.empty()
            known.append(builds.strict)
            text = part.run(folders)
            known.append(builds.strict)
        return text

    monkeypatch.setattr(cli, "COMMANDS", {"check": command})
    result = tool("check", cwd=app)
    assert result.status == 0, result.err
    before, ready = known
    assert before is None
    assert ready is not None
    assert ready.chosen.folder == app / STRICT
    is_there = (app / STRICT / "compile_commands.json").exists()
    assert is_there is (exports and value is None)


def test_a_plan_for_another_command(
    tool: Tool, plain: Path, new: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It has the Qt of the build dev; without CMake a dry run has none for a preset."""
    write_project(plain, WITH_QT)
    write_presets(plain, {"name": "own"})
    assert tool("build", "--qt-path", str(new), cwd=plain).status == 0
    own = OwnBuild("own", Path("build/own"), "Release", {}, True, False, False)
    plans: list[Plan | None] = []

    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        builds = Builds(project, Arguments.of(arguments), output)
        plans.append(builds.plan(own, Steps()))
        return "done"

    monkeypatch.setattr(cli, "COMMANDS", {"check": command})
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    assert tool("check", cwd=plain).status == 0
    assert tool("check", DRY, cwd=plain, env=env).status == 0
    plan, unknown = plans
    assert plan is not None
    assert plan.chosen.folder == plain / "build/own"
    assert [(name.qt.version, name.by) for name in plan.choice.expected] == [
        ("6.8.3", "build/dev")
    ]
    assert unknown is None


# --- The lines about the steps


@pytest.mark.scenario("check", "Two steps")
def test_two_steps(tool: Tool, tmp_path: Path) -> None:
    files = {**ONLY_CLANG, "src/a.cpp": CPP}
    project = git_project(tmp_path / "demo", files, STEP)
    result = tool("check", "format", "build", cwd=project)
    assert result.status == 1
    lines = [
        re.sub(r"after \d+ s", "after N s", line) for line in result.err.split("\n")
    ]
    format_line = (
        "devflow4qt: format failed after N s: src/a.cpp is not formatted; format it "
        "with: devflow4qt format"
    )
    build_line = (
        f"devflow4qt: build passed after N s: {STRICT} (Release) without Qt 6"
        + NOTHING_COMPILED
    )
    begins = lines.index("devflow4qt: build begins")
    assert lines.index(format_line) < begins
    assert lines[-4:] == [format_line, build_line, *lines[-2:]]
    assert lines.count(build_line) == 1  # nothing stands between it and the end
    assert lines[-2].startswith("devflow4qt: format failed; 1 step passed; ")


def test_a_step_test_needs_the_build(tool: Tool, app: Path) -> None:
    """One folder for both, so it is built once."""
    result = tool("check", "test", cwd=app)
    assert result.status == 0, result.err
    assert len(cmake_lines(result.err)) == 2
    assert [entry.name for entry in (app / "build/check").iterdir()] == ["strict-gcc"]


def model(
    *targets: tuple[str, str, str], compilers: tuple[Compiler, ...] | None = None
) -> Model:
    """Return a model with these targets, each with a language and its flags."""
    flags = {(name, language): (text,) for name, language, text in targets}
    return Model("", "Ninja", False, flags, (), compilers=compilers)


@pytest.mark.parametrize(
    ("compilers", "text"),
    [
        (None, ""),  # CMake says nothing
        ((), ""),
        ((("CXX", "GNU", "13.3.0"),), "compiled by GCC 13.3.0"),
        (
            (("C", "GNU", "13.3.0"), ("CXX", "GNU", "13.3.0")),
            "compiled by GCC 13.3.0",
        ),
        (
            (("C", "Clang", "18.1.3"), ("CXX", "GNU", "13.3.0")),
            "compiled by Clang 18.1.3 and GCC 13.3.0",
        ),
        ((("CXX", "IntelLLVM", ""),), "compiled by IntelLLVM"),
    ],
)
def test_the_compilers_in_the_line(
    compilers: tuple[tuple[str, str, str], ...] | None, text: str
) -> None:
    named = None if compilers is None else tuple(Compiler(*each) for each in compilers)
    assert about_compilers(model(compilers=named)) == text


HAS: Final = "-fsanitize=address,undefined -Werror"
A: Final = ("a", "CXX", "")


@pytest.mark.parametrize(
    ("targets", "names"),
    [
        ([("a", "CXX", HAS)], None),
        ([("a", "CXX", HAS), ("b", "CXX", "")], "b"),
        ([A, ("b", "CXX", HAS), ("c", "C", "")], "a and 1 more"),
        ([A, ("a", "C", HAS)], "a"),  # only a part of it
    ],
)
def test_the_targets_in_the_line(
    targets: list[tuple[str, str, str]], names: str | None
) -> None:
    """The first one and the number of the others."""
    warnings, sanitizers = "", ""
    if names:
        warnings = f"warnings are no errors in {names}"
        sanitizers = f"no -fsanitize=address,undefined in {names}"
    assert about_warnings(model(*targets)) == warnings
    assert about_sanitizers(model(*targets)) == sanitizers


@pytest.mark.parametrize(
    "targets",
    [[], [("a", "RC", HAS)]],
    ids=["no target", "no compiler of C or C++ gets it"],
)
def test_no_target_in_c_or_cpp(targets: list[tuple[str, str, str]]) -> None:
    assert about_warnings(model(*targets)) == "no target in C or C++"
    assert about_sanitizers(model(*targets)) == ""


@pytest.mark.parametrize(
    ("targets", "line"),
    [
        ([("a", "CXX", "-fsanitize=undefined")], "no -fsanitize=address in a"),
        ([("a", "CXX", "-fsanitize=address")], "no -fsanitize=undefined in a"),
        (
            [("a", "CXX", "-fsanitize=address,undefined -fno-sanitize=undefined")],
            "no -fsanitize=undefined in a",
        ),
        # One check is not the whole sanitizer.
        (
            [("a", "CXX", "-fsanitize=address,signed-integer-overflow")],
            "no -fsanitize=undefined in a",
        ),
        (
            [
                ("a", "CXX", "-fsanitize=undefined"),
                ("b", "CXX", "-fsanitize=address"),
            ],
            "no -fsanitize=address in a; no -fsanitize=undefined in b",
        ),
        (
            [("a", "CXX", ""), ("b", "CXX", "-fsanitize=undefined")],
            "no -fsanitize=address in a and 1 more; no -fsanitize=undefined in a",
        ),
    ],
)
def test_the_sanitizers_that_targets_lack(
    targets: list[tuple[str, str, str]], line: str
) -> None:
    assert about_sanitizers(model(*targets)) == line


@pytest.mark.parametrize("targets", [[A], [A, ("b", "C", ""), ("c", "RC", HAS)]])
def test_warnings_that_are_no_errors_in_any_target(
    targets: list[tuple[str, str, str]],
) -> None:
    assert about_warnings(model(*targets)) == "warnings are no errors"


# --- The Qt


@pytest.fixture
def new(tmp_path: Path) -> Path:
    return fake_qt(tmp_path / "qt/6.8.3", "6.8.3")


@pytest.fixture
def system(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The Qt that CMake finds; `home` first removes the variables of the caller."""
    folder = fake_qt(tmp_path / "qt/6.4.2", "6.4.2")
    monkeypatch.setenv(PREFIXES, str(folder))
    return folder


def qt_of(project: Path, build: str) -> Path:
    """Return the folder of the Qt that a build has taken."""
    return Path(read_cache(project / build)["Qt6_DIR"]).parents[2]


@pytest.mark.usefixtures("system")
@pytest.mark.scenario("check", "Qt of the daily work")
def test_the_qt_of_the_daily_work(tool: Tool, app: Path, new: Path) -> None:
    write_project(app, WITH_QT + APP, languages="CXX")
    assert tool("build", "--qt-path", str(new), cwd=app).status == 0
    result = tool("check", cwd=app)
    assert result.status == 0, result.err
    assert [qt_of(app, build) for build in BUILDS] == [new, new]
    of_dev = f"with Qt 6.8.3 in {new}, the Qt of build/dev"
    assert line_of(result, "build").startswith(
        f"build passed: {STRICT} (Release) {of_dev}"
    )
    assert f"{ASAN} (Debug) {of_dev}" in line_of(result, "asan")


@pytest.mark.scenario("check", "Fresh clone in a CI")
def test_a_fresh_clone(tool: Tool, app: Path, system: Path) -> None:
    write_project(app, WITH_QT + APP, languages="CXX")
    result = tool("check", cwd=app)
    assert result.status == 0, result.err
    assert [qt_of(app, build) for build in BUILDS] == [system, system]
    for step in ("build", "asan"):
        assert f" with Qt 6.4.2 in {system}" in line_of(result, step)
    assert "build/dev" not in result.err


@pytest.mark.usefixtures("system")
@pytest.mark.scenario("check", "Without a Qt that fits")
def test_without_a_qt_that_fits(tool: Tool, app: Path, home: Path) -> None:
    """The last line does not offer the run that has just failed."""
    newest = fake_qt(home / "Qt/6.10.1" / KIT, "6.10.1")
    search = f"{ISOLATED}find_package(Qt6 6.9 REQUIRED)\n"
    write_project(app, search + APP, languages="CXX")
    result = tool("check", "--jobs", "2", cwd=app)
    reason = f"CMake has found no Qt 6.9 or newer for {STRICT}"
    offer = f"devflow4qt check --qt-path {newest} --jobs 2"
    assert offer in result.err.splitlines()
    assert line_of(result, "build") == (
        f"build could not run: {reason}; build with a Qt of ~/Qt by one of the commands "
        "above, the newest first"
    )
    assert end(result) == (
        3,
        "devflow4qt: build could not run; test and asan did not run; no step passed; "
        f"format and clang-tidy were left out; build: {reason}; "
        "what helps stands above, in what build says",
    )
    assert tool(*offer.split()[1:], cwd=app).status == 0


def test_a_qt_that_the_project_refuses(
    tool: Tool, app: Path, new: Path, system: Path
) -> None:
    """The line of the step has the command for an old project, the last line has none."""
    search = f"find_package(Qt6 REQUIRED PATHS {system} NO_DEFAULT_PATH)\n"
    write_project(app, search + APP, languages="CXX")
    result = tool("check", "build", "--qt-path", str(new), cwd=app)
    reason = (
        f"the project did not accept Qt 6.8.3 in {new} (named by --qt-path): CMake has "
        f"taken Qt 6.4.2 in {system} for {STRICT}"
    )
    assert line_of(result, "build") == (
        f"build failed: {reason}; name one that it accepts, or none; if "
        "cmake_minimum_required of the project is below 3.12, run: devflow4qt check "
        f"--qt-path {new} -DCMAKE_POLICY_DEFAULT_CMP0074=NEW build"
    )
    assert end(result) == (
        1,
        "devflow4qt: build failed; no step passed; only build was checked; "
        f"build: {reason}; what helps stands above, in what build says",
    )


@pytest.mark.usefixtures("system")
@pytest.mark.scenario("check", "Qt that was removed")
def test_a_qt_that_was_removed(
    tool: Tool, plain: Path, new: Path, programs_home: Path
) -> None:
    write_project(plain, WITH_QT)
    assert tool("build", "--qt-path", str(new), cwd=plain).status == 0
    shutil.rmtree(new)
    before = snapshot(plain)
    for options in ((), (DRY,), ("asan",)):
        result = tool("check", *options, cwd=plain)
        assert end(result) == (
            2,
            f"devflow4qt: build/dev has Qt 6.8.3 in {new}, which is not there any more; "
            "put it back, name another one for this run with --qt-path, or build anew "
            "with another one in the place of FOLDER, which removes everything in "
            "build/dev, also the variables set there: rm -rf build/dev && devflow4qt "
            "build --qt-path FOLDER",
        )
        assert " begins" not in result.err
    assert snapshot(plain) == before
    # The line helps for good: afterwards no run has to name a Qt.
    other = fake_qt(new.parent / "6.10.1", "6.10.1")
    line = result.last.partition("set there: ")[2].replace("FOLDER", str(other))
    run_as_user(line, plain, programs_home)
    result = tool("check", "build", cwd=plain)
    assert line_of(result, "build").startswith(
        f"build passed: {STRICT} (Release) with Qt 6.10.1 in {other}, the Qt of build/dev"
    )


@pytest.mark.usefixtures("system")
def test_a_named_qt_wins_over_that_of_dev(tool: Tool, plain: Path, new: Path) -> None:
    """So nobody asks whether that of dev is still there."""
    write_project(plain, WITH_QT)
    assert tool("build", "--qt-path", str(new), cwd=plain).status == 0
    newest = fake_qt(new.parent / "6.10.1", "6.10.1")
    shutil.rmtree(new)
    for options in (["--qt-path", str(newest)], [f"-DQt6_DIR={newest}/lib/cmake/Qt6"]):
        result = tool("check", "build", *options, cwd=plain)
        assert line_of(result, "build") == (
            f"build passed: {STRICT} (Release) with Qt 6.10.1 in {newest}{NOTHING_COMPILED}"
        )


def moved(tool: Tool, project: Path, new: Path) -> None:
    """Make `build/dev` in a copy of the project that then takes its place."""
    old = project.rename(project.with_name("old"))
    assert tool("build", "--qt-path", str(new), cwd=old).status == 0
    old.rename(project)


def of_another_project(tool: Tool, project: Path, new: Path) -> None:
    other = write_project(project.with_name("other"), WITH_QT)
    assert tool("build", "--qt-path", str(new), cwd=other).status == 0
    (project / "build").mkdir()
    (other / "build/dev").rename(project / "build/dev")
    shutil.rmtree(other / "build")


def only_a_folder(tool: Tool, project: Path, new: Path) -> None:
    (project / "build/dev").mkdir(parents=True)


def without_qt(tool: Tool, project: Path, new: Path) -> None:
    write_project(project, STEP)
    assert tool("build", cwd=project).status == 0
    write_project(project, WITH_QT)


def failed(tool: Tool, project: Path, new: Path) -> None:
    write_project(project, f"{WITH_QT}no_such_command()\n")
    assert tool("build", "--qt-path", str(new), cwd=project).status == 1
    write_project(project, WITH_QT)


@pytest.mark.parametrize(
    "prepare",
    [only_a_folder, failed, moved, of_another_project, without_qt],
    ids=lambda prepare: prepare.__name__,
)
def test_a_build_dev_that_names_no_qt(
    prepare: object, tool: Tool, plain: Path, new: Path, system: Path
) -> None:
    """Then CMake finds one, as in a new folder of `build`, and `dev` stays as it is."""
    write_project(plain, WITH_QT)
    assert callable(prepare)
    prepare(tool, plain, new)
    before = snapshot(plain / "build/dev")
    result = tool("check", "build", cwd=plain)
    assert (result.status, line_of(result, "build")) == (
        0,
        f"build passed: {STRICT} (Release) with Qt 6.4.2 in {system}{NOTHING_COMPILED}",
    )
    assert snapshot(plain / "build/dev") == before


@pytest.mark.usefixtures("system")
def test_a_build_dev_of_plain_cmake(
    tool: Tool, programs: Mapping[str, Program], plain: Path, new: Path
) -> None:
    write_project(plain, WITH_QT)
    ended = plain_cmake(programs, plain, "-G", "Ninja", f"-DQt6_ROOT={new}")
    assert ended.returncode == 0, ended.stderr
    result = tool("check", "build", cwd=plain)
    assert line_of(result, "build") == (
        f"build passed: {STRICT} (Release) with Qt 6.8.3 in {new}, the Qt of build/dev"
        + NOTHING_COMPILED
    )


@pytest.mark.usefixtures("system")
def test_a_preset_dev_in_another_folder(tool: Tool, plain: Path, new: Path) -> None:
    """CMake is asked for it, and what `build` would say about it is not repeated."""
    write_project(plain, WITH_QT)
    write_presets(plain, {"name": "dev", "binaryDir": "${sourceDir}/out/a b"})
    assert tool("build", "--qt-path", str(new), cwd=plain).status == 0
    result = tool("check", "build", cwd=plain)
    assert line_of(result, "build").endswith(
        f"with Qt 6.8.3 in {new}, the Qt of out/a b{NOTHING_COMPILED}"
    )
    assert notices(result.err) == [
        f"no preset of the project is named strict-gcc, so {STRICT} is built without "
        'one, and the others do not count: "dev"; a preset of this name can have settings for it'
    ]


@pytest.mark.usefixtures("system")
def test_a_project_that_takes_no_qt_any_more(
    tool: Tool, plain: Path, new: Path
) -> None:
    """An option can switch off the part that needs it, so that is no error."""
    write_project(plain, WITH_QT)
    assert tool("build", "--qt-path", str(new), cwd=plain).status == 0
    write_project(plain, STEP)
    result = tool("check", "build", cwd=plain)
    assert (result.status, line_of(result, "build")) == (
        0,
        f"build passed: {STRICT} (Release) without Qt 6{NOTHING_COMPILED}",
    )


@pytest.mark.usefixtures("system")
def test_a_dry_run_with_the_qt_of_dev(tool: Tool, plain: Path, new: Path) -> None:
    write_project(plain, WITH_QT)
    assert tool("build", "--qt-path", str(new), cwd=plain).status == 0
    dry = tool("check", "build", DRY, cwd=plain)
    assert notices(dry.err) == [
        f"{ONLY}whether CMake takes Qt 6.8.3 in {new} (named by build/dev) for {STRICT}"
    ]
    assert end(dry) == (0, f"devflow4qt: build would run; {NOTHING_CHANGED}")


def test_a_preset_dev_before_cmake_is_installed(
    tool: Tool, plain: Path, tmp_path: Path
) -> None:
    """Only CMake knows its folder, so a dry run cannot look at its Qt."""
    write_presets(plain, {"name": "dev"})
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    dry = tool("check", "build", DRY, cwd=plain, env=env)
    assert dry.status == 0, dry.err
    assert (
        f"{ONLY}whether the build dev has a Qt, which this build would then get, because "
        "the project has presets, and this dry run has no CMake to ask for its folder"
    ) in notices(dry.err)


def test_a_dry_run_without_cmake_keeps_what_the_run_needs(
    tool: Tool, plain: Path, tmp_path: Path
) -> None:
    """Nobody knows the plan of a preset then, but -D is known."""
    write_presets(plain, {"name": "strict-gcc"})
    assert tool("check", "build", cwd=plain).status == 0
    toolchain = plain / STRICT / "toolchain.cmake"
    toolchain.write_text("", encoding="utf-8")
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    define = f"-DCMAKE_TOOLCHAIN_FILE={toolchain}"
    dry = tool("check", "build", DRY, define, cwd=plain, env=env)
    assert end(dry) == (
        2,
        f"devflow4qt: {plain / STRICT} cannot be emptied, because this run needs "
        f"{toolchain}, which is in it; move that to another place",
    )
    assert "find " not in dry.out


def test_a_preset_strict_gcc_before_cmake_is_installed(
    tool: Tool, plain: Path, tmp_path: Path
) -> None:
    """The commands are told in a notice, and the step says no more."""
    write_presets(plain, {"name": "strict-gcc"})
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    dry = tool("check", "build", DRY, cwd=plain, env=env)
    assert dry.status == 0, dry.err
    (said,) = (text for text in notices(dry.err) if "has a preset" in text)
    assert f" --preset strict-gcc -B {STRICT}" in said
    assert line_of(dry, "build") == f"build would run: {STRICT}"


# --- The folder


@pytest.mark.usefixtures("system")
@pytest.mark.parametrize("by", ["--qt-path", "-D", "build/dev"])
def test_a_folder_that_has_the_qt_of_the_run(by: str, tool: Tool, plain: Path) -> None:
    """Emptying it would take away what the build needs."""
    write_project(plain, WITH_QT)
    assert tool("check", "build", cwd=plain).status == 0
    inside = fake_qt(plain / STRICT / "qt", "6.8.3")
    options = {
        "--qt-path": ["--qt-path", str(inside)],
        "-D": [f"-DQt6_ROOT={inside}"],
    }
    if by == "build/dev":
        assert tool("build", "--qt-path", str(inside), cwd=plain).status == 0
    before = contents(plain)
    result = tool("check", "build", *options.get(by, []), cwd=plain)
    assert result.status == 2
    assert result.last.startswith(
        f"devflow4qt: {plain / STRICT} cannot be emptied, because this run needs "
        f"{inside}"
    )
    assert contents(plain) == before


def test_a_second_run_begins_anew(tool: Tool, plain: Path) -> None:
    assert tool("check", "build", cwd=plain).status == 0
    write(plain, f"{STRICT}/left", "x\n")
    result = tool("check", "build", cwd=plain)
    assert result.status == 0, result.err
    assert not (plain / STRICT / "left").exists()
    assert (plain / STRICT / RECORD).exists()


def test_a_folder_of_somebody_else(tool: Tool, plain: Path) -> None:
    """The run ends before the first step."""
    (plain / STRICT).mkdir(parents=True)
    write(plain, f"{STRICT}/notes.txt", "mine\n")
    result = tool("check", "build", cwd=plain)
    assert result.status == 2
    assert result.last.startswith(f"devflow4qt: {plain / STRICT} is not empty, and ")
    assert " begins" not in result.err
    assert contents(plain / STRICT) == {"notes.txt": b"mine\n"}

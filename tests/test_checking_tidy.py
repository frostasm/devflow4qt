"""The step `clang-tidy` as a user gets it from `devflow4qt check`.

`test_analyzing.py` has the details of the step. Here each run builds a small project.
"""

import os
import re
import subprocess
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import looking
from devflow4qt.compile_commands import COPY_FOLDER
from devflow4qt.output import COMMAND, Output
from devflow4qt.programs import CLANG_TIDY, Program
from tests.processes import LIMIT_S, marked, read_until, unique_mark, wait_until
from tests.support import (
    CLANG,
    Result,
    cmake_lines,
    ctest_lines,
    git_project,
    notices,
    with_other_tidy,
    write_presets,
)
from tests.test_hook_build import needs_scan

type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

SETTINGS: Final = ".clang-tidy"
NULLPTR: Final = "modernize-use-nullptr"
CHECKS: Final = f"Checks: '-*,{NULLPTR}'\n"
NO_CHECKS: Final = "Checks: '-*'\n"
# What this check finds, and the same corrected.
ZERO: Final = "inline int *{name}() {{ return 0; }}\n"
CORRECTED: Final = "inline int *{name}() {{ return nullptr; }}\n"
HEAD: Final = "cmake_minimum_required(VERSION 3.21)\nproject(demo LANGUAGES CXX)\n"
LIBRARY: Final = "add_library(demo STATIC src/a.cpp)\n"
# The last lines without the mark of the tool. A project without tests leaves two steps out.
ONLY: Final = "only build and clang-tidy were checked"
BOTH_PASSED: Final = f"2 steps passed; {ONLY}"
FAILED: Final = f"clang-tidy failed; 1 step passed; {ONLY}; clang-tidy: "
VERSION: Final = "with clang-tidy 23.1.8"
# Nothing listens on this port, so uv cannot reach its index.
NO_NETWORK: Final = {
    "UV_DEFAULT_INDEX": "http://127.0.0.1:9/simple",
    "UV_HTTP_RETRIES": "0",
}


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def demo(folder: Path, files: Mapping[str, str], body: str = LIBRARY) -> Path:
    """Write a project with one check in a repository; `files` can replace any file."""
    return git_project(
        folder / "demo",
        {
            "CMakeLists.txt": HEAD + body,
            ".gitignore": "/build/\n",
            SETTINGS: CHECKS,
            "src/a.cpp": "int a;\n",
            **files,
        },
    )


def last(result: Result) -> str:
    """Return the last line of a run without its mark."""
    return result.last.removeprefix(f"{COMMAND}: ")


def heads(result: Result) -> list[tuple[str, str]]:
    """Return the name of the file and the check of each finding on standard output."""
    found = re.findall(
        r"^(.+):\d+:\d+: (?:warning|error): .* \[([\w-]+).*\]$",
        result.out,
        re.MULTILINE,
    )
    return [(Path(name).name, check) for name, check in found]


def offered(result: Result) -> str:
    """Return the command for a source that a failure offers."""
    title = "devflow4qt: after you have corrected that, this looks"
    _, found, rest = result.err.partition(title)
    assert found
    return rest.splitlines()[1]


def paste(command: str, project: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", "-c", command], cwd=project, capture_output=True, text=True, check=False
    )


# --- Which sources, and how they are compiled


@pytest.mark.scenario("check", "Settings above the repository")
def test_settings_above_the_repository(tool: Tool, tmp_path: Path) -> None:
    write(tmp_path / SETTINGS, CHECKS)
    project = demo(tmp_path, {"src/a.cpp": ZERO.format(name="a")})
    (project / SETTINGS).unlink()
    result = tool("check", cwd=project)
    assert (result.status, last(result)) == (
        0,
        "1 step passed; format, test, asan and clang-tidy were left out",
    )


@pytest.mark.scenario("check", "Nothing to look at")
def test_nothing_to_look_at(tool: Tool, tmp_path: Path) -> None:
    body = f"""{LIBRARY}
option(WITH_EXAMPLES "build the example" OFF)
if(WITH_EXAMPLES)
    target_sources(demo PRIVATE examples/e.cpp)
endif()
"""
    files = {f"examples/{SETTINGS}": CHECKS, "examples/e.cpp": ZERO.format(name="e")}
    project = demo(tmp_path, files, body)
    (project / SETTINGS).unlink()
    result = tool("check", cwd=project)
    assert (result.status, last(result)) == (
        0,
        "1 step passed; format, test, asan and clang-tidy were left out",
    )


@pytest.mark.scenario("check", "Step that needs a build")
@pytest.mark.scenario("check", "Source that is not built")
def test_a_step_that_needs_a_build(tool: Tool, tmp_path: Path) -> None:
    body = f"{LIBRARY}enable_testing()\nadd_test(NAME test COMMAND false)\n"
    project = demo(tmp_path, {"examples/a.cpp": ZERO.format(name="e")}, body)
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, last(result)) == (0, BOTH_PASSED)
    assert ctest_lines(result.err) == []
    assert "left out: examples/a.cpp: not compiled by the step build" in notices(
        result.err
    )
    assert f"no finding in 1 source {VERSION}" in result.err


@pytest.mark.scenario("check", "Without the network")
def test_without_the_network(tool: Tool, programs_home: Path, tmp_path: Path) -> None:
    programs = tmp_path / "data" / COMMAND / "programs"
    programs.mkdir(parents=True)
    for program in (programs_home / COMMAND / "programs").iterdir():
        if not program.name.startswith(CLANG_TIDY):
            (programs / program.name).symlink_to(program)
    body = "add_executable(demo src/a.cpp)\nenable_testing()\nadd_test(NAME demo COMMAND demo)\n"
    files = {"src/a.cpp": "int main() {}\n", ".clang-format": "BasedOnStyle: LLVM\n"}
    project = demo(tmp_path, files, body)
    env = {
        "XDG_DATA_HOME": str(tmp_path / "data"),
        "UV_CACHE_DIR": str(tmp_path / "cache"),
    }
    result = tool("check", cwd=project, env={**env, **NO_NETWORK})
    assert result.status == 1
    assert last(result).startswith("clang-tidy failed; 4 steps passed; clang-tidy: ")


@pytest.mark.scenario("check", "Options of GCC")
@pytest.mark.scenario("check", "One finding")
def test_one_finding_with_options_of_gcc(tool: Tool, tmp_path: Path) -> None:
    options = "add_compile_options(-Wduplicated-cond -fno-canonical-system-headers)\n"
    files = {"src/a.cpp": ZERO.format(name="a"), "src/b.cpp": "int b;\n"}
    body = f"{options}add_library(demo STATIC src/a.cpp src/b.cpp)\n"
    project = demo(tmp_path, files, body)
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, heads(result)) == (1, [("a.cpp", NULLPTR)])
    assert (
        "clang does not know these options of the build, so clang-tidy works without "
        "them: -fno-canonical-system-headers"
    ) in notices(result.err)
    command = offered(result)
    assert "b.cpp" not in command

    write(project / "src/a.cpp", CORRECTED.format(name="a"))
    assert paste(command, project).returncode == 0
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, last(result), result.out.count(NULLPTR)) == (
        0,
        BOTH_PASSED,
        0,
    )


@pytest.mark.scenario("check", "Precompiled header")
def test_a_precompiled_header(tool: Tool, tmp_path: Path) -> None:
    body = f"{LIBRARY}target_precompile_headers(demo PRIVATE <vector>)\n"
    project = demo(tmp_path, {"src/a.cpp": "std::vector<int> a;\n"}, body)
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, last(result)) == (0, BOTH_PASSED)


@pytest.mark.scenario("check", "Finding in a precompiled header")
def test_a_finding_in_a_precompiled_header(tool: Tool, tmp_path: Path) -> None:
    """The build has made its binary form, and CMake has written its text."""
    body = f"{LIBRARY}target_precompile_headers(demo PRIVATE <vector> src/common.h)\n"
    files = {
        "src/common.h": ZERO.format(name="common"),
        "src/a.cpp": "std::vector<int *> a(1, common());\n",
    }
    project = demo(tmp_path, files, body)
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, heads(result)) == (1, [("common.h", NULLPTR)])
    assert last(result).startswith(
        f"{FAILED}1 finding in 1 source {VERSION}: {NULLPTR}; "
    )
    assert paste(offered(result), project).returncode == 1
    write(project / "src/common.h", CORRECTED.format(name="common"))
    assert paste(offered(result), project).returncode == 0


def test_a_header_that_only_a_preset_finds(tool: Tool, tmp_path: Path) -> None:
    files = {"src/a.cpp": "#include <here.h>\n", "only/here.h": "inline int a;\n"}
    project = demo(tmp_path, files)
    environment = {"CPATH": "${sourceDir}/only"}
    write_presets(project, {"name": "strict-gcc", "environment": environment})
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, last(result)) == (0, BOTH_PASSED)


@pytest.mark.parametrize("name", [CLANG_TIDY, COPY_FOLDER])
def test_a_link_that_the_build_has_made(name: str, tool: Tool, tmp_path: Path) -> None:
    """The tool writes only into a folder that it has made itself."""
    link = f"${{CMAKE_SOURCE_DIR}}/notes ${{CMAKE_BINARY_DIR}}/{name}"
    body = f"{LIBRARY}file(CREATE_LINK {link} SYMBOLIC)\n"
    notes = "notes/compile_commands.json"
    project = demo(tmp_path, {notes: "mine"}, body)
    result = tool("check", "clang-tidy", cwd=project)
    assert (project / notes).read_text(encoding="utf-8") == "mine"
    if name == CLANG_TIDY:
        assert (result.status, last(result)) == (0, BOTH_PASSED)
    else:
        assert result.status == 1
        taken = project / "build/check/strict-gcc" / COPY_FOLDER
        assert last(result).startswith(f"{FAILED}{taken} is there already, but only ")


# A module, a source that imports it, and one that has nothing to do with it.
WITH_MODULE: Final = """\
cmake_minimum_required(VERSION 3.28)
project(demo LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
add_library(demo STATIC src/imports.cpp)
target_sources(demo PUBLIC FILE_SET CXX_MODULES FILES src/m.cppm)
"""


@needs_scan
@pytest.mark.scenario("check", "Source that imports a module")
def test_a_source_that_imports_a_module(tool: Tool, tmp_path: Path) -> None:
    """clang-tidy cannot read the module, which another compiler can have made."""
    files = {
        "CMakeLists.txt": f"{WITH_MODULE}{LIBRARY.replace('demo', 'plain')}",
        "src/m.cppm": "export module m;\nexport int one() { return 1; }\n",
        "src/imports.cpp": "import m;\nint two() { return one() + 1; }\n",
        "src/a.cpp": ZERO.format(name="a"),
    }
    project = demo(tmp_path, files)
    preset = {"name": "strict-gcc", "generator": "Ninja"}
    write_presets(project, {**preset, "cacheVariables": {"CMAKE_CXX_COMPILER": CLANG}})
    left_out = (
        "left out: src/imports.cpp and src/m.cppm: modules of C++ are not supported"
    )
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, heads(result)) == (1, [("a.cpp", NULLPTR)])
    assert left_out in notices(result.err)

    write(project / "CMakeLists.txt", WITH_MODULE)
    result = tool("check", "clang-tidy", cwd=project)
    assert left_out in notices(result.err)
    assert result.status == 1
    assert last(result).startswith(
        f"{FAILED}the step build compiles no source that has a .clang-tidy and neither "
        "is nor imports a module of C++"
    )


@pytest.mark.scenario("check", "Unity build")
def test_a_unity_build(tool: Tool, tmp_path: Path) -> None:
    project = demo(tmp_path, {}, f"set(CMAKE_UNITY_BUILD ON)\n{LIBRARY}")
    result = tool("check", "clang-tidy", cwd=project)
    assert result.status == 1
    assert last(result).startswith(
        f"{FAILED}a unity build hides src/a.cpp from clang-tidy; switch it off with "
        "-DCMAKE_UNITY_BUILD=OFF, "
    )


@pytest.mark.parametrize("place", ["src/a.cpp", "system/s.h"])
@pytest.mark.scenario("check", "Source that clang does not understand")
def test_a_source_that_clang_does_not_understand(
    place: str, tool: Tool, tmp_path: Path
) -> None:
    body = f"{LIBRARY}target_include_directories(demo SYSTEM PRIVATE system)\n"
    files = {
        SETTINGS: f"{CHECKS}WarningsAsErrors: 'bugprone-*'\n",
        "src/a.cpp": "#include <s.h>\n",
        "system/s.h": "",
    }
    files[place] += "#ifdef __clang__\n#error only for GCC\n#endif\n"
    project = demo(tmp_path, files, body)
    result = tool("check", "clang-tidy", cwd=project)
    assert result.status == 1
    assert last(result).startswith(f"{FAILED}clang-tidy could not read src/a.cpp; ")
    assert "error: only for GCC [clang-diagnostic-error]" in result.err


# --- The settings


@pytest.mark.scenario("check", "Broken clang-tidy settings")
def test_broken_settings(tool: Tool, tmp_path: Path) -> None:
    project = demo(tmp_path, {f"src/{SETTINGS}": "Checkz: '*'\n"})
    result = tool("check", cwd=project)
    assert result.status == 2
    settings = project / "src" / SETTINGS
    assert last(result).startswith(f"clang-tidy 23.1.8 does not accept {settings};")
    assert not (project / "build").exists()


@pytest.mark.scenario("check", "Settings of another step")
def test_the_settings_of_another_step(tool: Tool, tmp_path: Path) -> None:
    files = {SETTINGS: "Checkz: '*'\n", ".clang-format": "BasedOnStyle: LLVM\n"}
    result = tool("check", "format", cwd=demo(tmp_path, files))
    assert (result.status, last(result)) == (
        0,
        "1 step passed; only format was checked",
    )


@pytest.mark.scenario("check", "Misspelled check")
def test_a_misspelled_check(tool: Tool, tmp_path: Path) -> None:
    settings = f"Checks: '-*,modernize-use-nulptr,{NULLPTR}'\n"
    files = {SETTINGS: settings, "src/a.cpp": ZERO.format(name="a")}
    project = demo(tmp_path, files)
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, heads(result)) == (1, [("a.cpp", NULLPTR)])
    assert (
        f"{project / SETTINGS}: unknown check 'modernize-use-nulptr'; "
        "did you mean 'modernize-use-nullptr'"
    ) in notices(result.err)


# --- The findings


@pytest.mark.scenario("check", "Finding in a header")
@pytest.mark.scenario("check", "Nothing named as an error")
def test_a_finding_in_a_header(tool: Tool, tmp_path: Path) -> None:
    files = {
        SETTINGS: f"{CHECKS}WarningsAsErrors: ''\n",
        "src/a.h": ZERO.format(name="head"),
        "src/a.cpp": '#include "a.h"\n',
        "src/b.cpp": '#include "a.h"\n',
    }
    project = demo(tmp_path, files, "add_library(demo STATIC src/a.cpp src/b.cpp)\n")
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, heads(result)) == (1, [("a.h", NULLPTR)])
    assert last(result).startswith(
        f"{FAILED}1 finding in 2 sources {VERSION}: {NULLPTR}; "
    )


@pytest.mark.scenario("check", "Generated code")
@pytest.mark.scenario("check", "Folder of others")
def test_code_that_nobody_corrects(tool: Tool, tmp_path: Path) -> None:
    """A command of the build stands for `moc`."""
    body = """\
add_custom_command(OUTPUT made.h
    COMMAND ${CMAKE_COMMAND} -E copy ${CMAKE_SOURCE_DIR}/made.in made.h)
add_library(demo STATIC src/a.cpp third_party/t.cpp made.h)
target_include_directories(demo PRIVATE third_party ${CMAKE_BINARY_DIR})
"""
    files = {
        ".gitignore": "",  # so git names what the build has made
        "made.in": ZERO.format(name="made"),
        f"third_party/{SETTINGS}": NO_CHECKS,
        "third_party/t.h": ZERO.format(name="head"),
        "third_party/t.cpp": ZERO.format(name="t"),
        "src/a.cpp": '#include "made.h"\n#include "t.h"\n',
    }
    result = tool("check", "clang-tidy", cwd=demo(tmp_path, files, body))
    assert (result.status, last(result), heads(result)) == (0, BOTH_PASSED, [])
    assert f"no finding in 1 source {VERSION}" in result.err


@pytest.mark.scenario("check", "Generated code")
def test_new_headers_that_git_does_not_ignore(tool: Tool, tmp_path: Path) -> None:
    """One of the project counts, one of a build does not, whatever its folder is called."""
    body = (
        f"{LIBRARY}target_include_directories(demo PRIVATE build cmake-build-debug)\n"
    )
    files = {".gitignore": "", "src/a.cpp": '#include "mine.h"\n#include "made.h"\n'}
    project = demo(tmp_path, files, body)
    write(project / "build/mine.h", ZERO.format(name="mine"))
    write(project / "cmake-build-debug/CMakeCache.txt", "")
    write(project / "cmake-build-debug/made.h", ZERO.format(name="made"))
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, heads(result)) == (1, [("mine.h", NULLPTR)])


def test_sources_below_the_folder_for_builds(tool: Tool, tmp_path: Path) -> None:
    """A project can have some there, and what is looked at counts."""
    body = "add_library(demo STATIC build/tracked.cpp build/new.cpp)\n"
    files = {
        ".gitignore": "/build/check/\n",
        "build/tracked.cpp": ZERO.format(name="a"),
    }
    project = demo(tmp_path, files, body)
    write(project / "build/new.cpp", ZERO.format(name="b"))
    result = tool("check", "clang-tidy", cwd=project)
    assert (result.status, sorted(heads(result))) == (
        1,
        [("new.cpp", NULLPTR), ("tracked.cpp", NULLPTR)],
    )


@pytest.mark.scenario("check", "Headers that the project names")
def test_the_headers_that_the_project_names(tool: Tool, tmp_path: Path) -> None:
    files = {
        SETTINGS: f"{CHECKS}HeaderFilterRegex: 'src/app/.*'\n",
        "src/vendor/json.hpp": ZERO.format(name="json"),
        "src/a.cpp": '#include "vendor/json.hpp"\n',
    }
    result = tool("check", "clang-tidy", cwd=demo(tmp_path, files))
    assert (result.status, last(result)) == (0, BOTH_PASSED)


@pytest.mark.scenario("check", "Findings that are no errors")
def test_findings_that_are_no_errors(tool: Tool, tmp_path: Path) -> None:
    files = {
        SETTINGS: f"{CHECKS}WarningsAsErrors: 'bugprone-*'\n",
        "src/a.cpp": ZERO.format(name="a"),
    }
    result = tool("check", "clang-tidy", cwd=demo(tmp_path, files))
    assert (result.status, last(result)) == (0, BOTH_PASSED)
    assert heads(result) == [("a.cpp", NULLPTR)]
    assert (
        f"1 finding in 1 source {VERSION}: {NULLPTR}; 1 finding is no error"
    ) in result.err


@pytest.mark.scenario("check", "Finding that is still there")
def test_a_finding_that_is_still_there(tool: Tool, tmp_path: Path) -> None:
    files = {
        "src/a.h": ZERO.format(name="head"),
        "src/a.cpp": '#include "a.h"\n',
        "src/b.cpp": ZERO.format(name="b"),
    }
    project = demo(tmp_path, files, "add_library(demo STATIC src/a.cpp src/b.cpp)\n")
    result = tool("check", "clang-tidy", "--verbose", cwd=project)
    assert result.status == 1
    commands = [line for line in result.err.splitlines() if " '--line-filter=" in line]
    answers = [paste(command, project) for command in commands]
    assert [answer.returncode for answer in answers] == [1, 1]
    assert [
        f"src/{name}:1:" in answer.stdout
        for name, answer in zip(("a.h", "b.cpp"), answers, strict=True)
    ] == [True, True]


# --- The runs


@pytest.mark.scenario("cli", "Jobs of an analyzer")
def test_the_jobs_of_clang_tidy(
    tool: Tool,
    programs: Mapping[str, Program],
    programs_home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log = tmp_path / "log"
    script = f'echo begin >>"{log}"; sleep 0.1; echo end >>"{log}"'
    data = with_other_tidy(
        programs_home, tmp_path / "data", programs[CLANG_TIDY], script
    )
    names = [f"src/{name}.cpp" for name in "abc"]
    body = f"add_library(demo STATIC {' '.join(names)})\n"
    project = demo(tmp_path, {name: f"int {name[4]};\n" for name in names}, body)
    env = {"XDG_DATA_HOME": str(data)}
    assert tool("check", "clang-tidy", "-j", "1", cwd=project, env=env).status == 0
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: {0})
    assert tool("check", "clang-tidy", cwd=project, env=env).status == 0
    assert log.read_text().split() == ["begin", "end"] * 6


@pytest.mark.scenario("check", "Long analysis")
def test_a_long_analysis(
    tool: Tool,
    programs: Mapping[str, Program],
    programs_home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The source is not done before the tool has said how many are."""
    monkeypatch.setattr(looking, "PROGRESS_S", 0.2)
    monkeypatch.setattr(looking, "LIMIT_S", LIMIT_S)  # and then the step fails
    line = "clang-tidy: 0 of 1 sources are done"
    is_said = tmp_path / "said"
    real = Output.last

    def tell(output: Output, text: str) -> None:
        real(output, text)
        if text == line:
            is_said.touch()

    monkeypatch.setattr(Output, "last", tell)
    script = f'until [ -e "{is_said}" ]; do sleep 0.05; done'
    data = with_other_tidy(
        programs_home, tmp_path / "data", programs[CLANG_TIDY], script
    )
    project = demo(tmp_path, {})
    env = {"XDG_DATA_HOME": str(data)}
    result = tool("check", "clang-tidy", cwd=project, env=env)
    assert (result.status, last(result)) == (0, BOTH_PASSED)
    assert f"devflow4qt: {line}\n" in result.err


def test_a_reader_that_has_seen_enough(
    start: Start, programs: Mapping[str, Program], programs_home: Path, tmp_path: Path
) -> None:
    """As `check clang-tidy | head -1`: nothing that the run has started is left."""
    names = [f"src/{name}.cpp" for name in "abc"]
    body = f"add_library(demo STATIC {' '.join(names)})\n"
    files = {name: ZERO.format(name=name[4]) for name in names}
    project = demo(tmp_path, files, body)
    is_closed = tmp_path / "closed"
    with unique_mark() as mark:
        script = (
            f'case "$name" in b.cpp) until [ -e "{is_closed}" ]; do sleep 0.05; done;; '
            f'c.cpp) exec sleep {mark};; esac\nreal "$@"'
        )
        tidy = programs[CLANG_TIDY]
        data = with_other_tidy(programs_home, tmp_path / "data", tidy, script)
        with (tmp_path / "err").open("wb") as errors:
            tool = start(
                *("check", "clang-tidy", "-j", "3"),
                cwd=project,
                env={"XDG_DATA_HOME": str(data)},
                stdout=subprocess.PIPE,
                stderr=errors,
            )
        assert tool.stdout is not None
        try:
            read_until(tool.stdout, b"src/a.cpp:1:")
            wait_until(lambda: len(marked(mark)) == 1)
            tool.stdout.close()
        finally:
            is_closed.touch()  # or the stand-in for `b.cpp` would go on for ever
        begin = time.monotonic()
        assert tool.wait(LIMIT_S) == 1
        assert marked(mark) == []
    assert time.monotonic() - begin < 20  # the last program would sleep for a minute


def test_the_build_writes_its_commands_only_for_this_step(
    tool: Tool, tmp_path: Path
) -> None:
    project = demo(tmp_path, {})
    commands = project / "build/check/strict-gcc/compile_commands.json"
    assert tool("check", "build", cwd=project).status == 0
    assert not commands.exists()
    result = tool("check", "clang-tidy", cwd=project)
    assert result.status == 0
    assert commands.exists()
    assert "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON" in cmake_lines(result.err)[0]

"""What a build shows: little into a pipe or a file, everything in a terminal."""

import os
import platform
import pty
import re
import subprocess
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.programs import Program
from tests.support import (
    BROKEN,
    NEW,
    STEP,
    Result,
    cmake_lines,
    configure_line,
    plain_cmake,
    write_project,
)

type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

# What the tool adds when nobody watches, for CMake and for Ninja.
LESS: Final = "--log-level=NOTICE"
QUIET: Final = "-- --quiet"
# The lines that CMake prints even so, when configuring succeeds.
CMAKE_SAYS: Final = (
    r"-- Configuring done \(\d+\.\d+s\)",
    r"-- Generating done \(\d+\.\d+s\)",
    r"-- Build files have been written to: (?P<folder>.+)",
)


def build_line(programs: dict[str, Program], options: str = "") -> str:
    """Return the line that builds `build/dev`."""
    return f"{programs['cmake'].path} --build build/dev{options}"


def of_the_programs(out: str, folder: Path) -> list[str]:
    """Return the lines of an output without those of a successful CMake."""
    lines = out.splitlines()
    head, rest = lines[: len(CMAKE_SAYS)], lines[len(CMAKE_SAYS) :]
    for pattern, line in zip(CMAKE_SAYS, head, strict=True):
        match = re.fullmatch(pattern, line)
        assert match, line
        assert match.groupdict().get("folder", str(folder)) == str(folder)
    return rest


def compiler_says(source: Path) -> str:
    """Return what the compiler itself writes about a source file."""
    return subprocess.run(
        ["cc", "-c", str(source), "-o", os.devnull],
        capture_output=True,
        text=True,
        check=False,
    ).stderr


def program(path: Path, script: str) -> Path:
    """Write a program as a script of the shell."""
    path.write_text(f"#!/bin/sh\n{script}", encoding="utf-8")
    path.chmod(0o755)
    return path


def read_terminal(reader: int) -> Generator[bytes]:
    """Yield what a pseudo terminal gets, until its last program has ended."""
    while True:
        try:
            data = os.read(reader, 4096)
        except OSError:  # the other end is closed
            return
        yield data


@pytest.mark.scenario("build", "Short in a pipe")
def test_short_in_a_pipe(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    sources = {
        f"part{n}.c": f"int part{n}(void) {{ return {n}; }}\n" for n in range(1, 50)
    }
    sources["main.c"] = "#warning the one warning\nint main(void) { return 0; }\n"
    project = write_project(
        tmp_path / "demo",
        f"add_executable(demo {' '.join(sources)})\n",
        languages="C",
        files=sources,
    )
    result = tool("build", cwd=project)
    assert result.status == 0
    assert result.err.splitlines() == [
        configure_line(programs, f"{NEW} {LESS}"),
        build_line(programs, f" {QUIET}"),
        "devflow4qt: built build/dev (Debug) without Qt 6",
    ]
    warning = compiler_says(project / "main.c")
    assert "the one warning" in warning
    assert of_the_programs(result.out, project / "build/dev") == warning.splitlines()


@pytest.mark.scenario("build", "Output of a build step")
def test_the_output_of_a_build_step(tool: Tool, tmp_path: Path) -> None:
    body = """\
add_custom_target(step ALL
    COMMAND ${CMAKE_COMMAND} -E echo one
    COMMAND sh ${CMAKE_SOURCE_DIR}/step.sh)
"""
    project = write_project(
        tmp_path / "demo", body, files={"step.sh": "echo two\necho three\n"}
    )
    result = tool("build", cwd=project)
    assert result.status == 0
    lines = of_the_programs(result.out, project / "build/dev")
    assert lines == ["one", "two", "three"]


@pytest.mark.scenario("build", "Error in a pipe")
def test_an_error_in_a_pipe(tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo",
        "add_executable(demo main.c)\n",
        languages="C",
        files={"main.c": "int main(void) { return no_such_name; }\n"},
    )
    result = tool("build", cwd=project)
    assert result.status == 1
    message = compiler_says(project / "main.c")
    assert "error:" in message
    assert message in result.out


@pytest.mark.scenario("build", "Everything in a pipe")
def test_everything_in_a_pipe(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "demo",
        "add_executable(demo main.c answer.c)\n",
        languages="C",
        files={
            "main.c": "int answer(void);\nint main(void) { return answer(); }\n",
            "answer.c": "int answer(void) { return 1; }\n",
        },
    )
    result = tool("build", "--verbose", cwd=project)
    assert result.status == 0
    assert cmake_lines(result.err) == [
        configure_line(programs, NEW),
        build_line(programs),
    ]
    assert "-- Detecting C compile features - done\n" in result.out
    steps = re.findall(r"^\[(\d+/\d+)\] ", result.out, re.MULTILINE)
    assert steps == ["1/3", "2/3", "3/3"]


def test_the_commands_in_a_pipe(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "-DA=1", "-j", "3", cwd=project)
    assert cmake_lines(result.err) == [
        configure_line(programs, f"{NEW} -DA=1 {LESS}"),
        build_line(programs, f" -j 3 {QUIET}"),
    ]
    result = tool("build", cwd=project)
    assert cmake_lines(result.err) == [
        configure_line(programs, f"-B build/dev {LESS}"),
        build_line(programs, f" {QUIET}"),
    ]


@pytest.mark.parametrize(
    ("version", "options"),
    [
        ("1.9.0", ""),  # numbers, not texts
        ("1.10.2", ""),
        ("1.11.0", f" {QUIET}"),
        ("2.0", f" {QUIET}"),
    ],
)
def test_the_ninja_of_the_folder_is_asked(
    version: str,
    options: str,
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """A folder of plain CMake can name an older Ninja, which refuses `--quiet`."""
    ninja = programs["ninja"].path
    refuse = "" if options else 'case " $* " in *" --quiet "*) exit 1 ;; esac\n'
    stand_in = program(
        tmp_path / "ninja",
        f'[ "$1" = --version ] && {{ echo {version}; exit; }}\n'
        f'{refuse}exec {ninja} "$@"\n',
    )
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", f"-DCMAKE_MAKE_PROGRAM={stand_in}", cwd=project)
    assert result.status == 0
    assert cmake_lines(result.err)[1] == build_line(programs, options)


def test_a_folder_that_names_no_ninja(tool: Tool, tmp_path: Path) -> None:
    """Such a folder cannot be built; CMake says why."""
    project = write_project(
        tmp_path / "demo", f"unset(CMAKE_MAKE_PROGRAM CACHE)\n{STEP}"
    )
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (
        1,
        "devflow4qt: building build/dev with CMake failed; "
        "correct what is reported above and run the command again",
    )


@pytest.mark.scenario("build", "Another build program")
def test_another_build_program(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    plain = plain_cmake(programs, project, "-G", "Unix Makefiles")
    assert plain.returncode == 0
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/dev (no build type) without Qt 6",
    )
    assert cmake_lines(result.err) == [
        configure_line(programs, f"-B build/dev {LESS}"),
        build_line(programs),
    ]
    assert (project / "build/dev/built").exists()


def test_only_ninja_is_asked_to_be_quiet(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Also a build program that says a version like a new Ninja."""
    make = program(
        tmp_path / "make",
        '[ "$1" = --version ] && { echo 4.3; exit; }\nexec make "$@"\n',
    )
    project = write_project(tmp_path / "demo", STEP)
    options = ("-G", "Unix Makefiles", f"-DCMAKE_MAKE_PROGRAM={make}")
    assert plain_cmake(programs, project, *options).returncode == 0
    result = tool("build", cwd=project)
    assert result.status == 0
    assert cmake_lines(result.err)[1] == build_line(programs)


@pytest.mark.scenario("build", "Progress in a terminal")
def test_progress_in_a_terminal(
    start: Start, programs: dict[str, Program], tmp_path: Path
) -> None:
    # The step ends only when the reader has seen it in the progress, or gives up.
    wait = (
        "tries=0\n"
        'while [ ! -e seen ] && [ "$tries" -lt 1000 ]; do\n'
        "    sleep 0.01\n"
        "    tries=$((tries + 1))\n"
        "done\n"
        "test -e seen\n"
    )
    body = """\
message(STATUS "a message of CMake")
add_custom_target(step ALL COMMAND sh ${CMAKE_SOURCE_DIR}/wait.sh
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} COMMENT "waiting for the reader")
"""
    project = write_project(tmp_path / "demo", body, files={"wait.sh": wait})
    reader, writer = pty.openpty()
    with os.fdopen(reader), os.fdopen(writer, "w") as terminal:
        process = start(
            "build",
            cwd=project,
            env={"TERM": "xterm"},
            stdout=terminal.fileno(),
            stderr=terminal.fileno(),
        )
        terminal.close()
        shown = b""
        for data in read_terminal(reader):
            shown += data
            if b"] waiting for the reader" in shown:
                (project / "seen").touch()
    assert process.wait(timeout=30) == 0
    text = shown.decode().replace("\r\n", "\n")
    assert cmake_lines(text) == [configure_line(programs, NEW), build_line(programs)]
    assert "-- a message of CMake\n" in text


@pytest.mark.scenario("cli", "Notice")
def test_a_notice_is_not_in_the_file(start: Start, tmp_path: Path) -> None:
    pyproject = '[dependency-groups]\ndev = ["cmake==4.4.4"]\n'
    project = write_project(
        tmp_path / "demo", STEP, files={"pyproject.toml": pyproject}
    )
    into = tmp_path / "out"
    with into.open("wb") as file:
        process = start(
            "build", cwd=project, stdout=file.fileno(), stderr=subprocess.PIPE
        )
        errors = process.communicate(timeout=30)[1].decode()
    assert process.returncode == 0
    assert errors.splitlines()[0] == (
        "devflow4qt: notice: the versions of cmake in the group dev of "
        f"{project}/pyproject.toml do not count without uv.lock; "
        "run uv lock to fix them"
    )
    text = into.read_text(encoding="utf-8")
    assert "devflow4qt: " not in text
    assert "-- Configuring done" in text


@pytest.mark.parametrize(
    ("system", "machine"), [("Linux", "aarch64"), ("Darwin", "x86_64")]
)
@pytest.mark.scenario("cli", "Linux on arm64")
def test_a_system_that_was_not_tested(
    system: str,
    machine: str,
    tool: Tool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tested, other = (
        write_project(tmp_path / name, STEP) for name in ("tested", "other")
    )
    on_x64 = tool("build", cwd=tested)
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    result = tool("build", cwd=other)
    notice = (
        f"devflow4qt: notice: the tool was not tested on {system} on {machine}, "
        "only on Linux on x86_64\n"
    )
    assert (result.status, result.err) == (0, notice + on_x64.err)
    assert (other / "build/dev/built").exists()


def test_the_notice_comes_once_and_after_the_project(
    tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    project = write_project(tmp_path / "demo", BROKEN, files={"src/main.c": ""})
    result = tool("build", cwd=project / "src")
    assert result.status == 1
    notices = [line for line in result.err.splitlines() if "notice:" in line]
    assert notices == [
        f"devflow4qt: notice: project: {project}",
        "devflow4qt: notice: the tool was not tested on Linux on aarch64, "
        "only on Linux on x86_64",
    ]

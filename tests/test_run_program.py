"""The program that `devflow4qt run` starts, as if the user had started it alone."""

import os
import pty
import re
import signal
import subprocess
import sys
from collections.abc import Callable
from contextlib import suppress
from io import FileIO
from pathlib import Path
from typing import Final

import pytest

from tests.processes import LIMIT_S, started, wait_until
from tests.support import (
    BUILT,
    CTRL_C,
    ON_TERMINAL,
    TELLS,
    Result,
    read_to_end,
    told_start,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

RUN: Final = (sys.executable, "-m", "devflow4qt", "run")
BASH: Final = ("bash", "--norc", "--noprofile", "-c")
APP: Final = "add_executable(app app.c)\n"

# Tells which standard streams are terminals, and then what it reads: the lines of the
# file that its first argument names, without one those of standard input.
READS: Final = r"""
#include <stdio.h>
#include <unistd.h>
int main(int argc, char **argv)
{
    FILE *input = argc > 1 ? fopen(argv[1], "r") : stdin;
    char line[100];
    if (!input)
        return 9;
    printf("terminals: %d %d %d\n", isatty(0), isatty(1), isatty(2));
    while (fgets(line, sizeof line, input))
        printf("read: %s", line);
    return 0;
}
"""
# Runs until Ctrl-C or a request to terminate, and then saves its process and the signal.
SAVES: Final = r"""
#include <signal.h>
#include <stdio.h>
#include <unistd.h>
static volatile sig_atomic_t got;
static void note(int number) { got = number; }
int main(void)
{
    signal(SIGINT, note);
    signal(SIGTERM, note);
    fclose(fopen("running", "w"));
    while (!got)
        usleep(10000);
    FILE *saved = fopen("saved", "a");
    fprintf(saved, "process %ld, signal %d\n", (long)getpid(), (int)got);
    return fclose(saved);
}
"""
# Says a line, and another one as soon as there is a file `go`.
WAITS: Final = r"""
#include <stdio.h>
#include <unistd.h>
int main(void)
{
    puts("started");
    fflush(stdout);
    while (access("go", F_OK) != 0)
        usleep(10000);
    puts("goes on");
    return 0;
}
"""


@pytest.fixture(autouse=True)
def with_programs(
    home: Path, programs_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Give every process of a test an empty HOME and the programs of the tool."""
    monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))


def project_of(tmp_path: Path, source: str, body: str = "", **files: str) -> Path:
    """Write a project `demo` with the program `app`, and what a test adds to it."""
    return write_project(
        tmp_path / "demo", APP + body, languages="C", files={"app.c": source, **files}
    )


def bash(line: str, folder: Path) -> Result:
    """Run a line in bash, as a user types it."""
    result = subprocess.run(
        (*BASH, line),
        cwd=folder,
        capture_output=True,
        encoding="utf-8",
        timeout=LIMIT_S,
        check=False,
    )
    return Result(result.returncode, result.stdout, result.stderr)


def in_terminal(line: str, folder: Path, typed: bytes = b"") -> tuple[int, str]:
    """Run a line in bash in a terminal of its own, with what a user types there.

    Returns:
        The status, and what the terminal has shown.
    """
    master, slave = pty.openpty()
    with (
        FileIO(master, "r+") as terminal,
        FileIO(slave) as given,
        started(*ON_TERMINAL, *BASH, line, cwd=folder, stdin=slave) as process,
    ):
        given.close()  # only the programs have it, so reading ends with them
        terminal.write(typed)
        shown = read_to_end(terminal).replace("\r\n", "\n")
        return process.wait(LIMIT_S), shown


def users_of(folder: Path) -> set[int]:
    """Return the processes whose current folder is this one or below it."""
    found = set()
    for process in Path("/proc").iterdir():
        if process.name.isdecimal():
            with suppress(OSError):  # ended meanwhile, or of another user
                if (process / "cwd").readlink().is_relative_to(folder):
                    found.add(int(process.name))
    return found


def test_runs_in_the_process_of_the_tests_leave_no_file_open(
    tool: Tool, tmp_path: Path
) -> None:
    """Each keeps standard output for a program that does not come."""
    tool("run", cwd=tmp_path)  # the first one may open what stays
    open_files = Path("/proc/self/fd")
    before = len(list(open_files.iterdir()))
    for _ in range(3):
        assert tool("run", cwd=tmp_path).status == 2
    # Fewer, when one that an earlier test has left is closed meanwhile.
    assert len(list(open_files.iterdir())) <= before


# What the program gets.


@pytest.mark.scenario("run", "Folder and variables")
def test_folder_and_variables(
    alone: Tool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No file of the tool is open in the program either."""
    step = 'add_custom_target(step ALL COMMAND sh -c "echo build: $CHANNEL" VERBATIM)\n'
    project = project_of(tmp_path, TELLS, step)
    write_presets(project, {"name": "nightly", "environment": {"CHANNEL": "nightly"}})
    (tmp_path / "notes.txt").touch()
    display_and_locale = re.compile("DISPLAY|WAYLAND_DISPLAY|LANG|LANGUAGE|LC_.*")
    for name in [name for name in os.environ if display_and_locale.fullmatch(name)]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("CHANNEL", "stable")
    options = ("--project", "demo", "--preset", "nightly")
    result = alone("run", *options, "--", "notes.txt", cwd=tmp_path)
    assert result.status == 0
    assert "build: nightly" in result.err.splitlines()
    told = told_start(result.out)
    variables, own = dict(told.variables), dict(os.environ)
    for added in (variables, own):
        added.pop("COVERAGE_PROCESS_CONFIG", None)  # `coverage` adds it
    assert variables == own
    program = f"{project}/build/nightly/app"
    assert (told.arguments, told.folder) == ([program, "notes.txt"], str(tmp_path))
    assert sorted(told.files) == [0, 1, 2]


@pytest.mark.scenario("run", "File of the shell")
def test_a_file_of_the_shell(tmp_path: Path) -> None:
    project = project_of(tmp_path, READS)
    result = bash("devflow4qt run app -- <(echo text)", project)
    assert (result.status, result.out) == (0, "terminals: 0 0 0\nread: text\n")


@pytest.mark.scenario("run", "Questions of the program")
def test_questions_of_the_program(alone: Tool, tmp_path: Path) -> None:
    """The build step has the input of Ninja, which is not that of the tool."""
    step = (
        'add_custom_target(step ALL COMMAND sh -c "cat >got" VERBATIM USES_TERMINAL)\n'
    )
    project = project_of(tmp_path, READS, step)
    got = project / "build/dev/got"
    result = alone("run", cwd=project, stdin=b"one\ntwo\n")
    assert (result.status, result.out) == (
        0,
        "terminals: 0 0 0\nread: one\nread: two\n",
    )
    assert got.read_bytes() == b""
    got.unlink()
    # Typed before the program is there, and then Ctrl-D.
    status, shown = in_terminal("devflow4qt run", project, b"three\nfour\n\x04")
    assert status == 0
    assert shown.endswith("terminals: 1 1 1\nread: three\nread: four\n")
    assert got.read_bytes() == b""


# Signals, and what runs beside the program.


@pytest.mark.scenario("run", "Ctrl-C")
def test_ctrl_c(tmp_path: Path) -> None:
    project = project_of(tmp_path, SAVES)
    master, slave = pty.openpty()
    with (
        FileIO(master, "r+") as terminal,
        FileIO(slave) as given,
        started(*ON_TERMINAL, *RUN, cwd=project, stdin=slave) as process,
    ):
        given.close()
        wait_until((project / "running").exists)
        # The terminal sends SIGINT to its foreground group.
        assert os.tcgetpgrp(terminal.fileno()) == process.pid
        terminal.write(CTRL_C)
        assert process.wait(LIMIT_S) == 0
    assert (project / "saved").read_text("utf-8") == (
        f"process {process.pid}, signal {signal.SIGINT:d}\n"
    )


@pytest.mark.scenario("run", "Request to terminate")
def test_a_request_to_terminate(tmp_path: Path) -> None:
    project = project_of(tmp_path, SAVES)
    with started(*RUN, cwd=project) as process:
        wait_until((project / "running").exists)
        assert users_of(project) == {process.pid}
        process.terminate()
        assert process.wait(LIMIT_S) == 0
    assert users_of(project) == set()
    assert (project / "saved").read_text("utf-8") == (
        f"process {process.pid}, signal {signal.SIGTERM:d}\n"
    )


@pytest.mark.scenario("run", "Reader that has gone")
def test_a_reader_that_has_gone(tmp_path: Path) -> None:
    source = (
        "#include <stdio.h>\n"
        'int main(void) { while (puts("a line") >= 0) {} return 9; }\n'
    )
    project = project_of(tmp_path, source)
    result = bash('devflow4qt run | head -n 1; echo "${PIPESTATUS[0]}"', project)
    assert result.out == f"a line\n{128 + signal.SIGPIPE}\n"


@pytest.mark.scenario("run", "Stopped before the start")
def test_stopped_before_the_start(tmp_path: Path) -> None:
    """The program is built already, and its own step is the last one."""
    step = """\
add_custom_target(step ALL
    COMMAND sh -c "echo >waiting; until [ -e go ]; do sleep 0.01; done"
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} VERBATIM)
add_dependencies(step app)
"""
    project = project_of(tmp_path, TELLS, step)
    with started(*RUN, cwd=project) as process:
        wait_until((project / "waiting").exists)
        assert (project / "build/dev/app").exists()
        process.terminate()
        out, err = process.communicate(timeout=LIMIT_S)
    assert (process.returncode, out) == (1, "")
    assert err.splitlines()[-1] == "devflow4qt: stopped by SIGTERM"
    assert "build/dev/app" not in err.splitlines()


@pytest.mark.scenario("run", "Build beside the program")
def test_a_build_beside_the_program(tool: Tool, tmp_path: Path) -> None:
    project = project_of(tmp_path, WAITS)
    said = project / "said"
    # Into files: a pipe that nobody empties meanwhile would hold the tool up.
    with started(*BASH, "exec devflow4qt run >said 2>log", cwd=project) as process:
        wait_until(lambda: said.exists() and said.read_text("utf-8") == "started\n")
        program = project / "build/dev/app"
        before = program.read_bytes()
        (project / "app.c").write_text(WAITS.replace("goes on", "changed"), "utf-8")
        result = tool("build", cwd=project)
        assert (result.status, result.last) == (0, BUILT)
        assert program.read_bytes() != before
        assert process.poll() is None
        (project / "go").touch()
        assert process.wait(LIMIT_S) == 0
    assert said.read_text("utf-8") == "started\ngoes on\n"


# Its end, and what it prints.


@pytest.mark.scenario("run", "Crash")
def test_a_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LC_ALL", "C")  # for the words of bash
    source = "int main(void) { volatile int *none = 0; *none = 1; return 0; }\n"
    project = project_of(tmp_path, source)
    reports = []
    for command in ("devflow4qt run", "build/dev/app"):
        result = bash(f"ulimit -c 0; {command}; echo $?", project)
        assert result.out == f"{128 + signal.SIGSEGV}\n"
        report = re.fullmatch(
            rf"bash: line 1: +\d+ (Segmentation fault.*?) +{command}", result.last
        )
        assert report, result.err
        reports.append(report[1])
    assert reports[0] == reports[1]


@pytest.mark.scenario("run", "File that the system refuses")
def test_a_file_that_the_system_refuses(alone: Tool, tmp_path: Path) -> None:
    step = """\
add_custom_command(TARGET app POST_BUILD
    COMMAND cp ${CMAKE_SOURCE_DIR}/text $<TARGET_FILE:app> VERBATIM)
"""
    project = project_of(tmp_path, TELLS, step, text="no program\n")
    result = alone("run", cwd=project)
    assert (result.status, result.out, result.last) == (
        1,
        "",
        "devflow4qt: cannot start build/dev/app: Exec format error; "
        "make sure that this program is there and can be started",
    )


@pytest.mark.scenario("run", "Output into a file")
def test_output_into_a_file(tmp_path: Path) -> None:
    source = '#include <stdio.h>\nint main(void) { return puts("{\\"a\\": 1}") < 0; }\n'
    step = "add_custom_target(step ALL COMMAND ${CMAKE_COMMAND} -E echo of-the-step)\n"
    project = project_of(tmp_path, source, step)
    result = bash("devflow4qt run >data.json", project)
    assert (result.status, result.out) == (0, "")
    assert (project / "data.json").read_text("utf-8") == '{"a": 1}\n'
    lines = result.err.splitlines()
    assert lines[-2:] == [BUILT, "build/dev/app"]
    assert "of-the-step" in lines[:-2]


@pytest.mark.scenario("run", "Errors into a file")
def test_errors_into_a_file(tmp_path: Path) -> None:
    parts = {
        f"part{n}.c": f"int part{n}(void) {{ return {n}; }}\n" for n in range(1, 50)
    }
    body = f"target_sources(app PRIVATE {' '.join(parts)})\n"
    project = project_of(tmp_path, READS, body, **parts)
    status, shown = in_terminal("devflow4qt run 2>build.log", project, b"\x04")
    # Ctrl-D is not echoed: the terminal has only what the program prints.
    assert (status, shown) == (0, "terminals: 1 1 0\n")
    log = (project / "build.log").read_text("utf-8").splitlines()
    assert log[-2:] == [BUILT, "build/dev/app"]
    assert [line for line in log if "part" in line or "app.c" in line] == []
    assert (project / "build/dev/app").exists()

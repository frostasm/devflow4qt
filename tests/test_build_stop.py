"""Stopping `devflow4qt build`, with CMake, Ninja and a terminal as a user has them.

The tool runs as a process of its own, and a test looks at every process below it. What
a test lets wait, a script or a compiler, has the mark of the test in its arguments.
"""

import os
import select
import signal
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager, suppress
from enum import Enum
from io import FileIO
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from tests.processes import marked, started, unique_mark, wait_until
from tests.support import BUILT, write_project

MINUTE_S: Final = 60.0  # the scenarios give the tool this long
SOON_S: Final = 15.0  # enough for a second of patience, also on a busy computer
SHORT_GRACE_S: Final = 1.0  # instead of the half minute of the tool

TOOL: Final = (sys.executable, "-m", "devflow4qt", "build")
IMPATIENT_TOOL: Final = (
    sys.executable,
    "-c",
    "import sys\n"
    "from devflow4qt import cli, process\n"
    f"process.GRACE = {SHORT_GRACE_S}\n"
    "sys.exit(cli.main(sys.argv[1:]))",
    "build",
)
# Makes its standard input the controlling terminal, as a terminal window does for what
# it starts, and runs a program in it.
ON_TERMINAL: Final = (
    sys.executable,
    "-c",
    "import os, sys\nos.login_tty(0)\nos.execvp(sys.argv[1], sys.argv[1:])",
)
SHELL: Final = ("bash", "--norc", "--noprofile", "--noediting", "-i")
CTRL_C: Final = b"\x03"

# Says that it is waiting, and ends when there is a file `go`. $1 is the mark of the
# test, $2 tells the waiting programs apart.
WAIT: Final = """\
echo > "waiting-$2"
until [ -e go ]; do sleep 0.01; done
echo > "done-$2"
"""
STUBBORN: Final = f"trap '' TERM INT HUP\n{WAIT}"
# Stands before each call of a compiler and waits in a process of its own, as GCC does
# while it compiles. The first two arguments are those of `WAIT`.
LAUNCHER: Final = """\
(cd "$(dirname "$0")" && sh wait.sh "$1" "$2")
shift 2
exec "$@"
"""


class Moment(Enum):
    """What a build is doing while it waits."""

    CONFIGURING = "configuring"  # CMake waits for a program of CMakeLists.txt
    BUILDING = "building"  # Ninja waits for two build steps
    COMPILING = "compiling"  # Ninja waits for two calls of a compiler


# The programs that are running at each moment, besides the tool and its keeper.
RUNNING: Final = {
    Moment.CONFIGURING: {"cmake", "sh"},
    Moment.BUILDING: {"cmake", "ninja", "sh"},
    Moment.COMPILING: {"cmake", "ninja", "sh"},
}


class Process(NamedTuple):
    """A process as `/proc` shows it."""

    name: str
    parent: int
    state: str
    start: str  # tells it from a later one with the same number


def all_processes() -> dict[int, Process]:
    found = {}
    for folder in Path("/proc").iterdir():
        if folder.name.isdecimal():
            with suppress(OSError):  # ended meanwhile
                stat = (folder / "stat").read_text("utf-8", errors="replace")
                head, _, tail = stat.rpartition(")")
                fields = tail.split()
                found[int(folder.name)] = Process(
                    head.partition("(")[2], int(fields[1]), fields[0], fields[19]
                )
    return found


class Below:
    """Every process below one, as far as a look has seen them."""

    def __init__(self, top: int) -> None:
        self.top = top
        self.seen: dict[int, Process] = {}

    def look(self) -> dict[int, Process]:
        """Return the processes that are below the top one now, and remember them."""
        processes = all_processes()
        found: dict[int, Process] = {}
        parents = {self.top}
        while parents:
            children = {
                number: process
                for number, process in processes.items()
                if process.parent in parents
            }
            found |= children
            parents = set(children)
        self.seen |= found
        return found

    def running(self) -> dict[int, str]:
        """Return the number and name of those seen that have not ended."""
        processes = all_processes()
        return {
            number: seen.name
            for number, seen in self.seen.items()
            if (now := processes.get(number)) is not None
            and now.start == seen.start
            and now.state != "Z"
        }


@contextmanager
def running_tool(
    project: Path, *command: str, stdin: int = subprocess.DEVNULL
) -> Generator[tuple[subprocess.Popen[str], Below]]:
    """Start a program in a project; at the end nothing below it is left running."""
    with started(*command, cwd=project, stdin=stdin) as process:
        below = Below(process.pid)
        try:
            yield process, below
        finally:
            below.look()
            for number in below.running():
                with suppress(ProcessLookupError):
                    os.kill(number, signal.SIGKILL)


@contextmanager
def on_terminal(
    project: Path, *command: str
) -> Generator[tuple[subprocess.Popen[str], Below, FileIO]]:
    """Start a program on a terminal of its own; give the other end of the terminal."""
    master, slave = os.openpty()
    with (
        FileIO(master, "r+") as terminal,
        FileIO(slave) as given,
        running_tool(project, *ON_TERMINAL, *command, stdin=slave) as (
            process,
            below,
        ),
    ):
        given.close()  # only the program has it, so reading ends with the program
        yield process, below, terminal


def read_to_end(terminal: FileIO) -> str:
    """Return what a terminal shows until no program has it open any more."""
    shown = b""
    deadline = time.monotonic() + MINUTE_S
    while select.select([terminal], [], [], max(0, deadline - time.monotonic()))[0]:
        try:
            shown += os.read(terminal.fileno(), 65536)
        except OSError:  # EIO: the last program has closed it
            return shown.decode(errors="replace")
    raise AssertionError("a program still has the terminal open")


@pytest.fixture
def mark() -> Generator[str]:
    with unique_mark() as number:
        yield number


@pytest.fixture(autouse=True)
def with_programs(
    home: Path, programs_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Give every process of a test an empty HOME and the programs of the tool."""
    monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))


def waiting_project(
    folder: Path, moment: Moment, mark: str, script: str = WAIT
) -> Path:
    """Write a project whose build waits at a moment."""
    step = f"sh ${{CMAKE_SOURCE_DIR}}/wait.sh {mark}"
    if moment is Moment.CONFIGURING:
        body = (
            f"execute_process(COMMAND {step} configure\n"
            "    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR})\n"
        )
        return write_project(folder, body, files={"wait.sh": script})
    if moment is Moment.BUILDING:
        body = "".join(
            f"add_custom_target(job{job} ALL COMMAND {step} {job}\n"
            "    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR})\n"
            for job in (1, 2)
        )
        return write_project(folder, body, files={"wait.sh": script})
    body = "".join(
        f"add_library(demo{job} OBJECT demo.c)\n"
        f"set_target_properties(demo{job} PROPERTIES C_COMPILER_LAUNCHER\n"
        f'    "sh;${{CMAKE_SOURCE_DIR}}/launcher.sh;{mark};{job}")\n'
        for job in (1, 2)
    )
    files = {"wait.sh": script, "launcher.sh": LAUNCHER, "demo.c": "int demo;\n"}
    return write_project(folder, body, languages="C", files=files)


def wait_for(moment: Moment, project: Path, mark: str, below: Below) -> None:
    """Wait until the build of a `waiting_project()` waits, and remember its processes."""
    ends = ("configure",) if moment is Moment.CONFIGURING else ("1", "2")
    wait_until(
        lambda: all((project / f"waiting-{end}").exists() for end in ends),
        limit_s=MINUTE_S,
    )
    names = {process.name for process in below.look().values()}
    assert RUNNING[moment] <= names


def assert_stopped(errors: str, signal_name: str) -> None:
    assert errors.splitlines()[-1] == f"devflow4qt: stopped by {signal_name}"
    assert "Traceback" not in errors


@pytest.mark.scenario("cli", "Interrupted build")
@pytest.mark.parametrize("moment", [Moment.CONFIGURING, Moment.COMPILING])
def test_ctrl_c(moment: Moment, mark: str, tmp_path: Path) -> None:
    project = waiting_project(tmp_path / "project", moment, mark)
    with on_terminal(project, *TOOL) as (process, below, terminal):
        wait_for(moment, project, mark, below)
        # The terminal sends SIGINT to its foreground group, which is that of the tool.
        assert os.tcgetpgrp(terminal.fileno()) == process.pid
        terminal.write(CTRL_C)
        assert process.wait(MINUTE_S) == 1
        assert (below.running(), marked(mark)) == ({}, [])
        # The terminal shows the Ctrl-C itself in front of what comes next.
        assert_stopped(read_to_end(terminal).replace("^C", ""), "SIGINT")


@pytest.mark.scenario("cli", "Interrupted build")
@pytest.mark.parametrize("moment", [Moment.CONFIGURING, Moment.COMPILING])
def test_a_request_to_terminate(moment: Moment, mark: str, tmp_path: Path) -> None:
    project = waiting_project(tmp_path / "project", moment, mark)
    with running_tool(project, *TOOL) as (process, below):
        wait_for(moment, project, mark, below)
        process.terminate()
        assert process.wait(MINUTE_S) == 1
        assert (below.running(), marked(mark)) == ({}, [])
        assert process.stderr is not None
        assert_stopped(process.stderr.read(), "SIGTERM")


@pytest.mark.scenario("cli", "Program that ignores the request")
def test_a_command_that_ignores_the_requests(mark: str, tmp_path: Path) -> None:
    moment = Moment.BUILDING
    project = waiting_project(tmp_path / "project", moment, mark, STUBBORN)
    with running_tool(project, *IMPATIENT_TOOL) as (process, below):
        wait_for(moment, project, mark, below)
        begin = time.monotonic()
        process.terminate()
        assert process.wait(MINUTE_S) == 1
        # Only the end by force has stopped it, after the whole grace.
        assert SHORT_GRACE_S <= time.monotonic() - begin < MINUTE_S
        assert (below.running(), marked(mark)) == ({}, [])
        assert process.stderr is not None
        assert_stopped(process.stderr.read(), "SIGTERM")


@pytest.mark.scenario("cli", "Program that ignores the request")
def test_such_a_command_gets_half_a_minute(mark: str, tmp_path: Path) -> None:
    moment = Moment.BUILDING
    project = waiting_project(tmp_path / "project", moment, mark)
    with running_tool(project, *TOOL) as (process, below):
        wait_for(moment, project, mark, below)
        # The keeper, the only child of the tool, is told: keeper.py PIPE GRACE ...
        (keeper,) = (n for n, p in below.look().items() if p.parent == process.pid)
        arguments = Path("/proc", str(keeper), "cmdline").read_text("utf-8").split("\0")
        script = next(n for n, a in enumerate(arguments) if a.endswith("keeper.py"))
        assert arguments[script + 2] == "30.0"
        (project / "go").touch()
        assert process.wait(MINUTE_S) == 0


# A project whose build prints more than a pipe takes, to standard output by Ninja and to
# standard error by CMake.
MUCH: Final = "seq 100000"
LOUD_NINJA: Final = f"add_custom_target(step ALL COMMAND {MUCH})\n"
LOUD_CMAKE: Final = (
    f"execute_process(COMMAND {MUCH} OUTPUT_VARIABLE text)\nmessage(NOTICE ${{text}})\n"
)


@contextmanager
def pipe_without_reading(path: Path) -> Generator[int]:
    """Make a pipe that stays open and that nobody empties; give its number."""
    os.mkfifo(path)
    pipe = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    try:
        yield pipe
    finally:
        os.close(pipe)


def is_full(pipe: int) -> bool:
    return not select.select([], [pipe], [], 0)[1]


def fill(pipe: int) -> None:
    with suppress(BlockingIOError):
        while True:
            os.write(pipe, b"x" * select.PIPE_BUF)


def hears_and_waits(number: int) -> bool:
    """Whether a process has a handler for SIGTERM and waits for something."""
    text = Path("/proc", str(number), "status").read_text("utf-8")
    status = dict(line.split(":\t", 1) for line in text.splitlines())
    has_handler = int(status["SigCgt"], 16) >> (signal.SIGTERM - 1) & 1
    return bool(has_handler) and status["State"].startswith("S")


@pytest.mark.scenario("cli", "Reader that has stopped")
@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
@pytest.mark.parametrize(
    ("options", "into", "blocked"),
    [
        ("", "2>full", []),
        ("--dry-run", ">full", []),
        ("--dry-run", ">full 2>&1", []),
        ("", "2>full", [signal.SIGALRM]),
    ],
    ids=["errors", "output", "both", "caller that blocks SIGALRM"],
)
def test_nobody_empties_the_pipe_of_the_tool(
    options: str,
    into: str,
    blocked: list[signal.Signals],
    number: signal.Signals,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "project")
    command = ("sh", "-c", f'exec "$0" "$@" {options} {into}', *TOOL)
    with pipe_without_reading(project / "full") as pipe:
        fill(pipe)
        before = signal.pthread_sigmask(signal.SIG_BLOCK, blocked)
        with running_tool(project, *command) as (process, _):
            signal.pthread_sigmask(signal.SIG_SETMASK, before)
            wait_until(lambda: hears_and_waits(process.pid))
            process.send_signal(number)
            assert process.wait(SOON_S) == 1
            assert process.stderr is not None
            errors = process.stderr.read()
    if into == ">full":  # standard error still has a reader
        assert_stopped(errors, number.name)
    else:
        assert errors == ""


@pytest.mark.scenario("cli", "Reader that has stopped")
@pytest.mark.parametrize(
    ("body", "into", "writer"),
    [
        (LOUD_CMAKE, "2>full", "cmake"),
        (LOUD_NINJA, ">full", "ninja"),
        (LOUD_NINJA, ">full 2>&1", "ninja"),
    ],
    ids=["CMake", "Ninja", "Ninja, both"],
)
def test_nobody_empties_the_pipe_of_the_programs(
    body: str, into: str, writer: str, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "project", body)
    # Ninja only notes the request while it writes, so the end by force stops it.
    command = ("sh", "-c", f'exec "$0" "$@" {into}', *IMPATIENT_TOOL)
    with (
        pipe_without_reading(project / "full") as pipe,
        running_tool(project, *command) as (process, below),
    ):
        wait_until(lambda: is_full(pipe))
        assert writer in {found.name for found in below.look().values()}
        process.terminate()
        assert process.wait(SOON_S) == 1
        assert below.running() == {}
        assert process.stderr is not None
        if into == ">full":
            assert_stopped(process.stderr.read(), "SIGTERM")


@pytest.mark.scenario("cli", "Closed terminal")
@pytest.mark.parametrize("moment", [Moment.CONFIGURING, Moment.COMPILING])
# A closed terminal shows nothing any more, so the errors also go into a file once.
@pytest.mark.parametrize("errors", ["", "2>errors"], ids=["terminal", "file"])
def test_closed_terminal(
    moment: Moment, errors: str, mark: str, tmp_path: Path
) -> None:
    project = waiting_project(tmp_path / "project", moment, mark)
    command = ("sh", "-c", f'exec "$0" "$@" {errors}', *TOOL)
    with on_terminal(project, *command) as (process, below, terminal):
        wait_for(moment, project, mark, below)
        terminal.close()
        assert process.wait(MINUTE_S) == 1
        assert (below.running(), marked(mark)) == ({}, [])
    if errors:
        assert_stopped((project / "errors").read_text("utf-8"), "SIGHUP")


@pytest.mark.scenario("cli", "Closed terminal with nohup")
@pytest.mark.parametrize("moment", [Moment.CONFIGURING, Moment.BUILDING])
def test_closed_terminal_with_nohup(moment: Moment, mark: str, tmp_path: Path) -> None:
    project = waiting_project(tmp_path / "project", moment, mark)
    with on_terminal(project, *SHELL) as (shell, below, terminal):
        terminal.write(f"nohup {' '.join(TOOL)} &\n".encode())
        wait_for(moment, project, mark, below)
        terminal.close()
        shell.wait(MINUTE_S)  # it has sent SIGHUP to its job before it ends
        (project / "go").touch()
        wait_until(lambda: below.running() == {}, limit_s=MINUTE_S)
    output = (project / "nohup.out").read_text("utf-8")
    assert output.splitlines()[-1] == BUILT
    assert "Traceback" not in output


@pytest.mark.scenario("build", "After an abrupt end")
@pytest.mark.parametrize(
    ("script", "command"),
    [(WAIT, TOOL), (STUBBORN, IMPATIENT_TOOL)],
    ids=["step", "stubborn step"],
)
def test_after_an_abrupt_end(
    script: str, command: tuple[str, ...], mark: str, tmp_path: Path
) -> None:
    moment = Moment.BUILDING
    project = waiting_project(tmp_path / "project", moment, mark, script)
    with running_tool(project, *command) as (process, below):
        wait_for(moment, project, mark, below)
        process.kill()
        process.wait(MINUTE_S)
        wait_until(
            lambda: (below.running(), marked(mark)) == ({}, []), limit_s=MINUTE_S
        )
    assert not list(project.glob("done-*"))
    (project / "go").touch()
    with running_tool(project, *TOOL) as (process, _):
        _, errors = process.communicate(timeout=MINUTE_S)
    assert (process.returncode, errors.splitlines()[-1]) == (0, BUILT)
    assert sorted(path.name for path in project.glob("done-*")) == ["done-1", "done-2"]

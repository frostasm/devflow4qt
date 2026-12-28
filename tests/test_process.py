"""Commands as data, their text for a shell, their start and their end."""

import errno
import fcntl
import inspect
import itertools
import os
import re
import resource
import select
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path
from threading import Event, Thread, get_ident
from types import SimpleNamespace
from typing import NamedTuple, TextIO

import pytest

from devflow4qt import keeper as keeper_module
from devflow4qt import output, process
from devflow4qt.output import Output, Status, Stopped, ToolError
from devflow4qt.process import (
    Command,
    Lines,
    NoAnswerError,
    Value,
    Variable,
    ask,
    ask_bytes,
    run,
    stop_by_signals,
    stop_if_asked,
    stop_questions,
)
from tests.processes import (
    LIMIT_S,
    REQUESTS,
    marked,
    requests_heard,
    started,
    unique_mark,
    wait_until,
)

pytestmark = pytest.mark.usefixtures("signals")

type Arguments = tuple[str, ...]
type Start = Callable[[float, str, str], Arguments]

UNUSUAL = (
    *("a b", "", "'", '"', 'it\'s "so"', "$X", "`id`", "a;b", "a\nb\n", "\\", "\u00fc"),
    *("~", "*", "#", "!", "&", "a=b", "-n", "--", "\t", "%s", "$(id)"),
)
# Prints its arguments and the variables A, B and C.
SHOW = """
import os, sys
print(ascii(sys.argv[1:]), ascii([os.environ.get(name) for name in ("A", "B", "C")]))
"""
# A tool that is in `run()`, for signals: GRACE PROGRAM ARG...
TOOL = """
import sys
from pathlib import Path

from devflow4qt.output import Output, Stopped
from devflow4qt.process import Command, run, stop_by_signals

print("before")
try:
    with stop_by_signals():
        command = Command(tuple(sys.argv[2:]), Path.cwd())
        print("ended with", run(command, Output(), grace=float(sys.argv[1])))
except Stopped as stopped:
    print("stopped by", stopped.signal.name)
"""
TOOL_WITH_LINES = TOOL.replace("grace=", "lines=bool, grace=")
# Two jobs in process groups of their own, as Ninja starts them. The mark is `$0`.
JOBS = 'set -m; sleep "$0" & sleep "$0" & echo > ready; wait'
# A job that goes on after the shell, with its output still open.
LEFT = 'sleep "$0" & echo > ready'
STUBBORN = 'trap "" TERM; echo > ready; sleep "$0"; sleep "$0"'
# One text of an argument or a variable may have 32 pages, with its end (`man execve`).
TOO_LONG = "x" * (32 * os.sysconf("SC_PAGE_SIZE"))


@pytest.fixture
def mark() -> Iterator[str]:
    with unique_mark() as number:
        yield number


@pytest.fixture(params=[TOOL, TOOL_WITH_LINES], ids=["itself", "lines"])
def tool(request: pytest.FixtureRequest) -> Start:
    """What returns the arguments that start the tool with a script for bash.

    The program writes itself, or the tool shows its lines.
    """

    def arguments(grace: float, script: str, mark: str) -> Arguments:
        tool = request.param
        return (sys.executable, "-c", tool, str(grace), "bash", "-c", script, mark)

    return arguments


def find_keeper(tool: subprocess.Popen[str], mark: str) -> int:
    """Return the keeper of a tool: the leader of the session of its program."""
    keepers = [pid for pid in marked(mark) if os.getsid(pid) == pid]
    assert len(keepers) == 1
    assert keepers[0] not in (tool.pid, os.getsid(0))
    return keepers[0]


def told(output: str) -> str:
    """Return what the tool said at its end."""
    return output.splitlines()[-1]


# --- A command as data


@pytest.mark.parametrize(
    ("changes", "text", "values"),
    [
        ({}, "", "old\n"),
        ({"A": ("new",)}, "env A=new ", "new\n"),
        ({"A": ()}, "env A= ", "\n"),
        ({"A": None}, "env -u A ", ""),
        ({"B": ("a b",), "A": None}, "env -u A B='a b' ", "a b\n"),
        ({"B": (Variable("A"),)}, 'env B="$A" ', "old\nold\n"),
        ({"B": ("x ", Variable("A"), "/y")}, "env B='x '\"$A\"/y ", "old\nx old/y\n"),
        ({"B": (Variable("C"), ":")}, 'env B="$C": ', "old\n:\n"),
        # Both have the value of the caller, not the one that stands before.
        ({"A": ("new",), "B": (Variable("A"),)}, 'env A=new B="$A" ', "new\nold\n"),
    ],
)
def test_changed_variables(
    changes: Mapping[str, Value | None],
    text: str,
    values: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("A", "old")
    monkeypatch.delenv("B", raising=False)
    monkeypatch.delenv("C", raising=False)
    command = Command(("printenv", "A", "B", "C"), Path.cwd(), changes)
    assert command.text() == f"{text}printenv A B C"
    run(command, Output())
    assert capfd.readouterr().out == values
    subprocess.run(["sh", "-c", command.text()], check=False)
    assert capfd.readouterr().out == values


def test_the_line_does_the_same(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    folder = tmp_path / "it's a \u00fc; $X"
    folder.mkdir()
    changes: dict[str, Value | None] = {
        "A": UNUSUAL,
        "B": (UNUSUAL[4], Variable("HOME"), "\n"),
        "C": None,
        # A preset can name a variable as it likes.
        "D; exit 9 #": ("1",),
        "E; exit 9 #": None,
    }
    command = Command((sys.executable, "-c", SHOW, *UNUSUAL), folder, changes)
    assert run(command, Output()) == 0
    out, err = capfd.readouterr()
    variables = ["".join(UNUSUAL), f"{UNUSUAL[4]}{os.environ['HOME']}\n", None]
    assert out == f"{list(UNUSUAL)!a} {variables!a}\n"
    assert err == f"{command.text()}\n"
    pasted = subprocess.check_output(["sh", "-c", err], cwd=folder, encoding="utf-8")
    assert pasted == out


def test_a_program_in_an_unusual_folder(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    # `env` takes a word with `=` for a variable, not for the program.
    program = tmp_path / "a=b; c" / "show"
    program.parent.mkdir()
    program.write_text('#!/bin/sh\necho "$A" "$@"\n', encoding="utf-8")
    program.chmod(0o755)
    command = Command((str(program), "x y", "$X"), tmp_path, {"A": ("new",)})
    assert run(command, Output()) == 0
    assert capfd.readouterr().out == "new x y $X\n"
    pasted = subprocess.check_output(["sh", "-c", command.text()], encoding="utf-8")
    assert pasted == "new x y $X\n"


def test_a_variable_of_the_caller_is_named_and_not_shown(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CI_TOKEN", "s3c")
    program = ("sh", "-c", 'echo "$API_TOKEN" "${PATH%%:*}"')
    changes = {
        "API_TOKEN": (Variable("CI_TOKEN"),),
        "PATH": ("/x:", Variable("PATH")),
    }
    assert run(Command(program, tmp_path, changes), Output()) == 0
    out, err = capfd.readouterr()
    assert out == "s3c /x\n"
    assert err == (
        'env API_TOKEN="$CI_TOKEN" PATH=/x:"$PATH" '
        'sh -c \'echo "$API_TOKEN" "${PATH%%:*}"\'\n'
    )


def test_untold_values(capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    program = ("sh", "-c", "echo $A $B")
    changes: dict[str, Value | None] = {"A": ("s3c",), "B": ("2",), "C": None}
    command = Command(program, tmp_path, changes, untold=("A", "C"))
    assert run(command, Output()) == 0
    assert capfd.readouterr() == ("s3c 2\n", "env B=2 sh -c 'echo $A $B'\n")
    alone = Command(program, tmp_path, {"A": ("s3c",)}, untold=("A",))
    assert alone.text() == "sh -c 'echo $A $B'"


# --- The variables of the caller that do not count

# The caller has set the first one, the second one to nothing, and not the third one.
IGNORED = ("CXXFLAGS", "LDFLAGS", "GTEST_FILTER")
SHOWS_IGNORED = (
    "sh",
    "-c",
    'echo "${CXXFLAGS-none},${LDFLAGS-none},${GTEST_FILTER-none},$CCACHE_DISABLE"',
)


@pytest.fixture
def ignored(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """What `ignore_of_caller()` says in a run of the tool, for as long as this lasts."""
    monkeypatch.setenv("CXXFLAGS", "-w")
    monkeypatch.setenv("LDFLAGS", "")
    for name in ("GTEST_FILTER", "CCACHE_DISABLE"):
        monkeypatch.delenv(name, raising=False)
    with stop_by_signals():
        yield process.ignore_of_caller(IGNORED, {"CCACHE_DISABLE": "1"})


def test_variables_that_do_not_count(ignored: list[str]) -> None:
    """The tool itself does not see them either, so it cannot decide by them."""
    assert ignored == ["CXXFLAGS"]
    assert [os.environ.get(name) for name in (*IGNORED, "CCACHE_DISABLE")] == [
        None,
        None,
        None,
        "1",
    ]


@pytest.mark.usefixtures("ignored")
@pytest.mark.parametrize(
    ("changes", "text", "values"),
    [
        ({}, "-u CXXFLAGS -u LDFLAGS CCACHE_DISABLE=1", "none,none,none,1\n"),
        # The command itself wins, as with the variables of a preset.
        (
            {"CXXFLAGS": ("-g",), "A": ("x",)},
            "-u LDFLAGS CXXFLAGS=-g CCACHE_DISABLE=1 A=x",
            "-g,none,none,1\n",
        ),
        (
            {"LDFLAGS": None, "CCACHE_DISABLE": None},
            "-u CXXFLAGS -u LDFLAGS -u CCACHE_DISABLE",
            "none,none,none,\n",
        ),
    ],
)
def test_the_line_without_these_variables(
    changes: Mapping[str, Value | None],
    text: str,
    values: str,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """It does the same in the shell of the caller, which still has them."""
    command = Command(SHOWS_IGNORED, tmp_path, changes)
    assert run(command, Output()) == 0
    out, line = capfd.readouterr()
    assert (out, line) == (values, f"env {text} {shlex.join(SHOWS_IGNORED)}\n")
    of_the_caller = {**os.environ, "CXXFLAGS": "-w", "LDFLAGS": ""}
    del of_the_caller["CCACHE_DISABLE"]
    pasted = subprocess.check_output(["sh", "-c", line], env=of_the_caller, text=True)
    assert pasted == values


@pytest.mark.usefixtures("ignored")
def test_an_untold_value_of_such_a_variable(tmp_path: Path) -> None:
    """The user has to set it before the line is pasted, so the line leaves it alone."""
    command = Command(("make",), tmp_path, {"CXXFLAGS": ("s3c",)}, untold=("CXXFLAGS",))
    assert command.text() == "env -u LDFLAGS CCACHE_DISABLE=1 make"


@pytest.mark.usefixtures("ignored")
def test_a_question_without_these_variables(tmp_path: Path) -> None:
    question = Command(SHOWS_IGNORED, tmp_path)
    for answer in (ask(question), ask_with_lock(question)):
        assert answer.stdout == "none,none,none,1\n"


def test_the_variables_count_again_after_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CXXFLAGS", "-w")
    monkeypatch.delenv("CCACHE_DISABLE", raising=False)
    before = dict(os.environ)
    with stop_by_signals():
        process.ignore_of_caller(IGNORED, {"CCACHE_DISABLE": "1"})
        assert os.environ != before
    assert os.environ == before
    assert Command(("make",), tmp_path).text() == "make"


# --- The start of a program


def test_order_in_a_pipe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # With it Python would write out "before" at once.
    monkeypatch.delenv("PYTHONUNBUFFERED", raising=False)
    result = subprocess.run(
        [sys.executable, "-c", TOOL, "30", "sh", "-c", "echo out; echo err >&2"],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        timeout=LIMIT_S,
        check=True,
    )
    assert result.stdout.splitlines() == [
        "sh -c 'echo out; echo err >&2'",
        "before",
        "out",
        "err",
        "ended with 0",
    ]


@pytest.mark.parametrize(
    ("script", "status"), [("exit 0", 0), ("exit 7", 7), ("kill -TERM $$", 143)]
)
def test_the_status_is_passed_on(script: str, status: int, tmp_path: Path) -> None:
    assert run(Command(("sh", "-c", script), tmp_path), Output()) == status


@pytest.mark.parametrize("lines", [None, bool], ids=["itself", "lines"])
def test_a_program_that_succeeds_may_leave_a_server(
    lines: Lines | None, mark: str, tmp_path: Path
) -> None:
    script = 'sleep "$0" & echo $! > server'
    command = Command(("sh", "-c", script, mark), tmp_path)
    assert run(command, Output(), lines=lines) == 0
    server = int((tmp_path / "server").read_text("utf-8"))
    # It runs: a stopped one would be gone, or ended and not yet collected.
    stat = Path("/proc", str(server), "stat").read_text("utf-8")
    assert stat.rpartition(")")[2].split()[0] != "Z"
    os.kill(server, signal.SIGKILL)
    wait_until(lambda: marked(mark) == [])


@pytest.mark.parametrize(("what", "named"), [("", "sh"), ("the step", "the step")])
def test_the_details_of_a_run(
    what: str, named: str, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    program = shutil.which("sh")
    assert program is not None
    command = Command((program, "-c", "sleep 1.1; exit 3"), tmp_path)
    begin = time.monotonic()
    assert run(command, Output(verbose=True), what=what) == 3
    longest = time.monotonic() - begin
    line, detail = capfd.readouterr().err.splitlines()
    assert line == command.text()
    ended = re.fullmatch(
        f"devflow4qt: detail: {named} ended with status 3 after "
        r"(\d+\.\d) seconds",
        detail,
    )
    assert ended, detail
    # Rounded to a tenth of a second.
    assert 1.05 <= float(ended[1]) <= longest + 0.05


def test_a_failure_is_seen_when_the_caller_ignores_ended_programs(
    tmp_path: Path,
) -> None:
    # Python then takes every program for a success.
    arguments = (
        "env",
        "--ignore-signal=CHLD",
        sys.executable,
        "-c",
        TOOL,
        "30",
        "false",
    )
    with started(*arguments, cwd=tmp_path) as process:
        assert told(process.communicate(timeout=LIMIT_S)[0]) == "ended with 1"


@pytest.mark.parametrize(
    "start",
    [
        "run(command, Output())",
        "run(command, Output(), lines=bool)",
        "print(ask(command).stdout)",
        "print(ask(command, lock=2).stdout)",
    ],
)
def test_input_is_empty(start: str, tmp_path: Path) -> None:
    script = f"""
from pathlib import Path

from devflow4qt.output import Output
from devflow4qt.process import Command, ask, run

command = Command(("wc", "-c"), Path.cwd())
{start}
"""
    # The input of the tool stays open and gives nothing, as a terminal does.
    reader, writer = os.pipe()
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        stdin=reader,
        capture_output=True,
        encoding="utf-8",
        timeout=LIMIT_S,
        check=True,
    )
    assert result.stdout.split() == ["0"]
    for end in (reader, writer):
        os.close(end)


STARTS = pytest.mark.parametrize(
    "start",
    [
        lambda command: run(command, Output()),
        lambda command: run(command, Output(), lines=bool),
        ask,
        lambda command: ask(command, lock=0),
    ],
    ids=["run", "lines", "ask", "lock"],
)


@STARTS
@pytest.mark.parametrize(
    ("arguments", "changes"),
    [((TOO_LONG,), {}), ((), {"A": (TOO_LONG,)})],
    ids=["argument", "variable"],
)
def test_a_text_that_is_too_long_for_the_system(
    arguments: tuple[str, ...],
    changes: Mapping[str, Value | None],
    start: Callable[[Command], object],
    tmp_path: Path,
) -> None:
    with pytest.raises(ToolError) as error:
        start(Command(("true", *arguments), tmp_path, changes))
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        "cannot start true: Argument list too long; "
        "give shorter arguments, or unset long variables of the environment"
    )


@STARTS
def test_too_many_open_files(
    start: Callable[[Command], object], tmp_path: Path
) -> None:
    """Whichever file is one too many, those opened before it are closed again."""

    def open_files() -> list[str]:
        return sorted(file.name for file in Path("/proc/self/fd").iterdir())

    before = open_files()
    messages = []
    allowed, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    try:
        for limit in itertools.count(3):
            resource.setrlimit(resource.RLIMIT_NOFILE, (limit, most))
            try:
                start(Command(("true",), tmp_path))
            except ToolError as error:
                messages.append(str(error))
            else:
                break
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (allowed, most))
    assert open_files() == before
    assert set(messages) == {
        "cannot start true: Too many open files; "
        "allow more of them with ulimit -n, or close other programs"
    }


def test_too_many_open_files_in_the_whole_system(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No test can fill the table of the system, so `os.pipe()` says it here."""

    def full() -> tuple[int, int]:
        raise OSError(errno.ENFILE, os.strerror(errno.ENFILE))

    monkeypatch.setattr(os, "pipe", full)
    with pytest.raises(ToolError) as error:
        run(Command(("true",), tmp_path), Output())
    assert str(error.value) == (
        f"cannot start true: {os.strerror(errno.ENFILE)}; "
        "allow more of them with ulimit -n, or close other programs"
    )


@STARTS
def test_the_folder_of_the_command_is_gone(
    start: Callable[[Command], object], tmp_path: Path
) -> None:
    folder = tmp_path / "gone"
    with pytest.raises(ToolError) as error:
        start(Command(("true",), folder))
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        f"cannot start true in {folder}: No such file or directory; "
        "make sure that this folder is there and can be opened"
    )


def test_python_variables_reach_only_the_program(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    # No Python starts with such a home.
    command = Command(
        ("sh", "-c", "echo $PYTHONHOME"), tmp_path, {"PYTHONHOME": ("/none",)}
    )
    assert run(command, Output()) == 0
    assert capfd.readouterr().out == "/none\n"


def test_a_dry_run_only_prints(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    command = Command(("touch", "file"), tmp_path)
    assert run(command, Output(dry_run=True)) == 0
    assert capfd.readouterr() == ("touch file\n", "")
    assert not (tmp_path / "file").exists()


def test_the_grace_is_half_a_minute(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    # The program shows how the keeper was called: ... keeper.py PIPE GRACE PROGRAM
    script = "tr '\\0' '\\n' < /proc/$PPID/cmdline"
    command = Command(("sh", "-c", script), tmp_path)
    graces = []
    assert run(command, Output()) == 0
    graces.append(capfd.readouterr().out.splitlines()[5])
    monkeypatch.setattr(process, "GRACE", 1.5)
    assert run(command, Output()) == 0
    graces.append(capfd.readouterr().out.splitlines()[5])
    assert run(command, Output(), grace=0.5) == 0
    graces.append(capfd.readouterr().out.splitlines()[5])
    assert run(command, Output(), grace=0.0) == 0  # at once, not the default
    graces.append(capfd.readouterr().out.splitlines()[5])
    assert graces == ["30.0", "1.5", "0.5", "0.0"]


# --- The end of a program


@pytest.mark.parametrize("number", REQUESTS)
def test_stop(number: signal.Signals, tool: Start, mark: str, tmp_path: Path) -> None:
    with started(*tool(30, JOBS, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        # The tool, the keeper, the shell and its two jobs.
        # A job has no arguments to see while it becomes `sleep`.
        wait_until(lambda: len(marked(mark)) == 5)
        process.send_signal(number)
        out, err = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    # `run()` has not returned.
    assert out.splitlines() == ["before", f"stopped by {number.name}"]
    assert "Traceback" not in err


def test_a_program_that_ignores_the_request(
    tool: Start, mark: str, tmp_path: Path
) -> None:
    with started(*tool(0.3, STUBBORN, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        begin = time.monotonic()
        process.terminate()
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert time.monotonic() - begin >= 0.3
    assert told(out) == "stopped by SIGTERM"


@pytest.mark.parametrize("tool", [TOOL, TOOL_WITH_LINES], ids=["itself", "lines"])
@pytest.mark.parametrize("moment", ["PRINTED", "PIPE", "BEFORE", "AFTER"])
def test_a_signal_while_the_keeper_starts(
    moment: str, tool: str, mark: str, tmp_path: Path
) -> None:
    patch = f"""
import os, signal, subprocess

from devflow4qt import process

PRINTED, PIPE, BEFORE, AFTER = range(4)


def interrupt_at(moment):
    if moment == {moment}:
        signal.raise_signal(signal.SIGTERM)


class Popen(subprocess.Popen):
    def _execute_child(self, *arguments):
        interrupt_at(BEFORE)
        super()._execute_child(*arguments)
        interrupt_at(AFTER)  # the process is there, and nobody knows it yet


def flushed(pipe=os.pipe):
    interrupt_at(PRINTED)

    def interrupted_pipe():  # the next pipe is the one to the keeper
        os.pipe = pipe
        ends = pipe()
        interrupt_at(PIPE)
        return ends

    os.pipe = interrupted_pipe


subprocess.Popen = Popen
process.flush = flushed
"""
    arguments = (sys.executable, "-c", patch + tool, "30", "sleep", mark)
    with started(*arguments, cwd=tmp_path) as process:
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert out == "before\nstopped by SIGTERM\n"


@pytest.mark.parametrize(
    "start",
    [
        "run(command, Output())",
        "run(command, Output(), lines=bool)",
        "ask(command)",
        "ask(command, lock=0)",
    ],
)
def test_nothing_starts_after_a_signal(start: str, tmp_path: Path) -> None:
    script = """
import signal
from pathlib import Path

from devflow4qt.output import Output, Stopped
from devflow4qt.process import Command, ask, run, stop_by_signals

command = Command(("touch", "file"), Path.cwd())
try:
    with stop_by_signals():
        signal.raise_signal(signal.SIGTERM)
        signal.raise_signal(signal.SIGINT)
        START
        print("went on")
except Stopped as stopped:
    print("stopped by", stopped.signal.name)
""".replace("START", start)
    with started(sys.executable, "-c", script, cwd=tmp_path) as process:
        out, err = process.communicate(timeout=LIMIT_S)
    assert (out, err) == ("stopped by SIGTERM\n", "")
    assert not (tmp_path / "file").exists()


def test_a_signal_before_the_first_keeper_raises_nothing(tmp_path: Path) -> None:
    # The handler could hit `Popen()`, so what runs goes on until it looks.
    script = """
import signal

from devflow4qt.output import Stopped
from devflow4qt.process import stop_by_signals

try:
    with stop_by_signals():
        signal.raise_signal(signal.SIGTERM)
        print("went on")
except Stopped as stopped:
    print("stopped by", stopped.signal.name)
"""
    with started(sys.executable, "-c", script, cwd=tmp_path) as process:
        out, err = process.communicate(timeout=LIMIT_S)
    assert (out, err) == ("went on\nstopped by SIGTERM\n", "")


@pytest.mark.parametrize(
    ("grace", "script"), [(30, JOBS), (0.3, STUBBORN)], ids=["jobs", "stubborn"]
)
def test_the_tool_is_killed(
    grace: float, script: str, tool: Start, mark: str, tmp_path: Path
) -> None:
    with started(*tool(grace, script, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        process.kill()
        process.wait(LIMIT_S)
        begin = time.monotonic()
        wait_until(lambda: marked(mark) == [])
        assert time.monotonic() - begin < 5


@pytest.mark.parametrize(
    ("grace", "script"), [(30, JOBS), (0.3, STUBBORN)], ids=["jobs", "stubborn"]
)
def test_the_keeper_is_killed(
    grace: float, script: str, tool: Start, mark: str, tmp_path: Path
) -> None:
    with started(*tool(grace, script, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        begin = time.monotonic()
        os.kill(find_keeper(process, mark), signal.SIGKILL)
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert time.monotonic() - begin < 20
    assert told(out) == "ended with 137"


def test_a_keeper_that_is_killed_while_the_tool_stops(
    tool: Start, mark: str, tmp_path: Path
) -> None:
    # The program goes on after the request, and the keeper waits for it.
    script = (
        'trap "echo > asked" TERM; echo > ready;'
        ' while [ $SECONDS -lt 40 ]; do sleep "$0"; done'
    )
    with started(*tool(3, script, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        keeper = find_keeper(process, mark)
        process.terminate()
        wait_until((tmp_path / "asked").exists)
        os.kill(keeper, signal.SIGKILL)
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert told(out) == "stopped by SIGTERM"


def test_the_keeper_gets_the_request(tool: Start, mark: str, tmp_path: Path) -> None:
    with started(*tool(30, JOBS, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        os.kill(find_keeper(process, mark), signal.SIGTERM)
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert told(out) == "ended with 143"


def test_another_session_is_left_alone(tool: Start, mark: str, tmp_path: Path) -> None:
    script = (
        'setsid bash -c \'echo $$ > server; mv server ready; sleep "$0"; true\' "$0" &'
        ' sleep "$0"'
    )
    with started(*tool(30, script, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        process.terminate()
        # The server still holds the pipes, so only the end of the tool counts.
        assert process.wait(LIMIT_S) == 0
        server = int((tmp_path / "ready").read_text("utf-8"))
        left = marked(mark)
        assert server in left
        assert {os.getsid(pid) for pid in left} == {server}
        for pid in left:
            os.kill(pid, signal.SIGKILL)
        wait_until(lambda: marked(mark) == [])


def test_an_ignored_hangup_stays_ignored(
    tool: Start, mark: str, tmp_path: Path
) -> None:
    script = "echo > ready; until [ -e go ]; do sleep 0.01; done; exit 7"
    with started("nohup", *tool(30, script, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        for pid in (process.pid, find_keeper(process, mark)):
            os.kill(pid, signal.SIGHUP)
        (tmp_path / "go").touch()
        out, _ = process.communicate(timeout=LIMIT_S)
    assert told(out) == "ended with 7"


def test_nobody_reads_the_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    reader, writer = os.pipe()
    os.close(reader)
    with open(writer, "w", encoding="utf-8") as stream:  # noqa: PTH123 - a pipe
        monkeypatch.setattr(sys, "stderr", stream)
        with pytest.raises(Stopped) as stopped:
            run(Command(("touch", "file"), tmp_path), Output())
    assert stopped.value.signal == signal.SIGPIPE
    assert not (tmp_path / "file").exists()


def test_a_slow_reader_gets_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    """A write is woken often, and loses nothing, also after an earlier stop."""
    monkeypatch.setattr(output, "PATIENCE", 0.01)
    with requests_heard(), suppress(Stopped), stop_by_signals():
        signal.raise_signal(signal.SIGTERM)
    reader, writer = os.pipe()
    received = []

    def read_slowly() -> None:
        time.sleep(0.1)  # the pipe is full meanwhile
        while data := os.read(reader, 20_000):
            received.append(data)
            time.sleep(0.002)

    thread = Thread(target=read_slowly)
    thread.start()
    text = "".join(f"{number}\n" for number in range(100_000))
    with open(writer, "w", encoding="utf-8") as stream:  # noqa: PTH123 - a pipe
        monkeypatch.setattr(sys, "stderr", stream)
        with stop_by_signals():
            Output().last(text)
    thread.join()
    os.close(reader)
    assert b"".join(received).decode() == f"devflow4qt: {text}\n"


def test_a_request_to_stop_ends_a_write_that_has_waited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(output, "PATIENCE", 0.01)
    reader, writer = os.pipe()
    has_ended = Event()

    def ask_to_stop() -> None:
        time.sleep(0.2)
        os.kill(os.getpid(), signal.SIGTERM)
        if not has_ended.wait(LIMIT_S / 10):
            os.read(reader, 100_000)  # or a tool that fails this test would wait on

    def write_until_stopped() -> None:
        with stop_by_signals():
            thread.start()
            Output().last("x" * 100_000)

    thread = Thread(target=ask_to_stop)
    with open(writer, "w", encoding="utf-8") as stream:  # noqa: PTH123 - a pipe
        monkeypatch.setattr(sys, "stderr", stream)
        with requests_heard(), pytest.raises(Stopped):
            write_until_stopped()
        has_ended.set()
        thread.join()
        assert os.path.samestat(os.fstat(stream.fileno()), Path(os.devnull).stat())
    os.close(reader)


@pytest.mark.parametrize("options", [(), ("-u",)], ids=["buffered", "unbuffered"])
def test_a_slow_reader_gets_all_that_the_tool_writes(
    options: Arguments, tmp_path: Path
) -> None:
    """Without a buffer, a write that is woken takes only a part.

    The command line is a text, and the lines of the program are bytes.
    """
    woken_often = "from devflow4qt import output\noutput.PATIENCE = 0.01\n"
    text = "x" * 100_000
    program = ("printf", r"%s\377\n", text)
    received = []
    with subprocess.Popen(
        [sys.executable, *options, "-c", woken_often + COMMAND_LINE, "shown", *program],
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        pipesize=4096,
    ) as process:
        assert process.stdout is not None
        while data := os.read(process.stdout.fileno(), 4096):
            received.append(data)
            time.sleep(0.02)
    assert process.returncode == 0
    assert b"".join(received) == (
        rf"printf '%s\377\n' {text}".encode()
        + b"\n"
        + text.encode()
        + b"\xff\ndevflow4qt: shown\n"
    )


type StartWithLock = Callable[[Command, int], int]


def ask_and_print(command: Command, lock: int) -> int:
    answer = ask(command, lock=lock)
    sys.stdout.write(answer.stdout)
    return answer.returncode


STARTS_WITH_LOCK = pytest.mark.parametrize(
    "start",
    [
        lambda command, lock: run(command, Output(), lock=lock),
        lambda command, lock: run(command, Output(), lock=lock, lines=bool),
        ask_and_print,
    ],
    ids=["itself", "lines", "question"],
)


@STARTS_WITH_LOCK
def test_the_lock_is_kept_by_the_keeper_only(
    start: StartWithLock, mark: str, tmp_path: Path
) -> None:
    def lock() -> int:
        folder = os.open(tmp_path, os.O_RDONLY)
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return folder

    held = lock()
    # A server in a session of its own goes on, and does not know of the lock.
    script = 'setsid sleep "$0" & echo $! > server'
    assert start(Command(("sh", "-c", script, mark), tmp_path), held) == 0
    with pytest.raises(BlockingIOError):
        lock()
    os.close(held)
    wait_until(lambda: len(marked(mark)) == 1)  # the server may be in its `exec`
    os.close(lock())
    os.kill(int((tmp_path / "server").read_text("utf-8")), signal.SIGKILL)
    wait_until(lambda: marked(mark) == [])


@pytest.mark.parametrize(
    "start",
    [
        "run(command, Output(), lock=folder)",
        "run(command, Output(), lock=folder, lines=bool)",
        "ask(command, lock=folder)",
    ],
    ids=["itself", "lines", "question"],
)
def test_the_lock_is_held_until_the_last_process_has_ended(
    start: str, mark: str, tmp_path: Path
) -> None:
    script = f"""
import fcntl, os, sys
from pathlib import Path

from devflow4qt.output import Output
from devflow4qt.process import Command, ask, run

folder = os.open(".", os.O_RDONLY)
fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
command = Command(tuple(sys.argv[1:]), Path.cwd())
{start}
"""
    # The program says that it was asked to stop, and ends when the test allows it.
    program = """
trap 'echo > asked; until [ -e go ]; do sleep 0.01; done; exit' TERM
echo > ready
sleep "$0" & wait
"""
    folder = os.open(tmp_path, os.O_RDONLY)

    def is_free() -> bool:
        try:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    arguments = (sys.executable, "-c", script, "bash", "-c", program, mark)
    with started(*arguments, cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        process.kill()
        process.wait(LIMIT_S)
        wait_until((tmp_path / "asked").exists)
        assert not is_free()
        (tmp_path / "go").touch()
        wait_until(is_free)
        assert marked(mark) == []
    os.close(folder)


# --- The lines of a program

# Has more to say after the request to stop than a pipe holds. Only bash itself writes:
# a program that it started then would be asked to stop too.
LOUD_END = """
trap 'printf "%0300000d\\n" 0; echo > ended; exit' TERM
echo ready
sleep "$0" & wait
"""
# These end after a while, also when a tool that fails a test lets them go on.
LOUD_AND_STUBBORN = """
trap "" TERM PIPE; while [ $SECONDS -lt 20 ]; do echo line; done 2> /dev/null
"""
LOUD_JOBS = """
sleep "$0" & sleep "$0" & while [ $SECONDS -lt 20 ] && echo line; do sleep 0.01; done
"""
# Waits until a program has a session of its own, and then writes its last line.
BESIDE = """
setsid bash -c 'echo > ready; {}' "$0" &
until [ -e ready ]; do sleep 0.01; done
echo last; exit 3
"""


def every_line(_line: str) -> bool:
    return True


def pipe_nobody_reads() -> TextIO:
    reader, writer = os.pipe()
    os.close(reader)
    return open(writer, "w", encoding="utf-8")  # noqa: PTH123 - a pipe


def full_disk() -> TextIO:
    return Path("/dev/full").open("w", encoding="utf-8")


def nothing() -> TextIO:
    return Path(os.devnull).open("w", encoding="utf-8")


class FaultError(Exception):
    """Of a function that gets the lines."""


def failing(_line: str) -> bool:
    raise FaultError


class Fault(NamedTuple):
    """What makes a run fail that shows lines, and how it ends."""

    open_stdout: Callable[[], TextIO]
    lines: Lines
    error: type[BaseException]

    @contextmanager
    def streams(self) -> Generator[None]:
        """Let the standard streams lead to where this fault happens."""
        with (
            self.open_stdout() as stream,
            nothing() as errors,
            pytest.MonkeyPatch.context() as patch,
        ):
            patch.setattr(sys, "stdout", stream)
            patch.setattr(sys, "stderr", errors)
            yield


FAULTS = pytest.mark.parametrize(
    "fault",
    [
        Fault(pipe_nobody_reads, every_line, Stopped),
        Fault(full_disk, every_line, ToolError),
        Fault(nothing, failing, FaultError),
    ],
    ids=["reader", "disk", "function"],
)


@pytest.mark.parametrize("last", [True, False], ids=["last", "without last"])
def test_a_function_chooses_the_lines(
    last: bool, capfdbinary: pytest.CaptureFixture[bytes], tmp_path: Path
) -> None:
    # A byte that is no text, a line that comes in two parts, one with two signs that end
    # a line elsewhere, and a last one without an end.
    script = r"""
printf 'one\ntwo\xff\r\n\nth'; echo err >&2; sleep 0.2
printf 'ree\rmore\nfour\nfive'; exit 3
"""
    seen: list[str] = []

    def choose(line: str) -> bool:
        seen.append(line)
        return line != "four" and (last or line != "five")

    command = Command(("bash", "-c", script), tmp_path)
    assert run(command, Output(), lines=choose) == 3
    assert seen == ["one", "two\ufffd\r", "", "three\rmore", "four", "five"]
    out, err = capfdbinary.readouterr()
    assert out == b"one\ntwo\xff\r\n\nthree\rmore\n" + (b"five" if last else b"")
    assert err == f"{command.text()}\nerr\n".encode()


def test_lines_that_come_together_are_written_together(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Such a pipe keeps each write apart.
    reader, writer = os.pipe2(os.O_DIRECT)
    with open(writer, "w", encoding="utf-8") as stream:  # noqa: PTH123 - a pipe
        monkeypatch.setattr(sys, "stdout", stream)
        command = Command(("printf", r"a\nb\nc\nd\n"), tmp_path)
        assert run(command, Output(), lines=lambda line: line != "b") == 0
    assert [os.read(reader, 100), os.read(reader, 100)] == [b"a\nc\nd\n", b""]
    os.close(reader)


def test_a_line_is_shown_while_the_program_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # It waits ten seconds for the test to see the first line.
    script = """
echo first
for i in $(seq 1000); do [ -e go ] && echo last && exit; sleep 0.01; done; exit 9
"""
    reader, writer = os.pipe()
    received = []

    def read() -> None:
        while data := os.read(reader, 100):
            received.append(data)
            (tmp_path / "go").touch()

    thread = Thread(target=read)
    thread.start()
    with open(writer, "w", encoding="utf-8") as stream:  # noqa: PTH123 - a pipe
        monkeypatch.setattr(sys, "stdout", stream)
        status = run(Command(("sh", "-c", script), tmp_path), Output(), lines=bool)
    thread.join()
    os.close(reader)
    assert (status, received) == (0, [b"first\n", b"last\n"])


def test_a_slow_reader_gets_every_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(output, "PATIENCE", 0.01)  # a write is woken often
    reader, writer = os.pipe()
    received = []

    def read_slowly() -> None:
        while data := os.read(reader, 20_000):
            received.append(data)
            time.sleep(0.002)

    thread = Thread(target=read_slowly)
    thread.start()
    with open(writer, "w", encoding="utf-8") as stream:  # noqa: PTH123 - a pipe
        monkeypatch.setattr(sys, "stdout", stream)
        command = Command(("seq", "200000"), tmp_path)
        run(command, Output(), lines=lambda line: line[-1] != "7")
    thread.join()
    os.close(reader)
    expected = [f"{number}\n" for number in range(1, 200_001) if number % 10 != 7]
    assert b"".join(received).decode() == "".join(expected)


@pytest.mark.parametrize(
    "beside",
    ['sleep "$0"; true', "while [ $SECONDS -lt 20 ] && echo more; do :; done"],
    ids=["silent", "loud"],
)
def test_a_program_of_another_session_holds_the_output(
    beside: str, mark: str, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    command = Command(("bash", "-c", BESIDE.format(beside), mark), tmp_path)
    assert run(command, Output(), lines=lambda line: line != "more") == 3
    assert capfd.readouterr().out == "last\n"
    # The loud one ends itself when nobody reads any more.
    for pid in marked(mark) if beside.startswith("sleep") else []:
        os.kill(pid, signal.SIGKILL)
    wait_until(lambda: marked(mark) == [])


@FAULTS
@pytest.mark.parametrize(
    ("grace", "script"),
    [(30, LOUD_END), (0.3, LOUD_AND_STUBBORN), (30, LOUD_JOBS)],
    ids=["loud end", "stubborn", "jobs"],
)
def test_lines_that_cannot_be_shown_stop_the_program(
    grace: float, script: str, fault: Fault, mark: str, tmp_path: Path
) -> None:
    command = Command(("bash", "-c", script, mark), tmp_path)
    begin = time.monotonic()
    with fault.streams(), pytest.raises(fault.error) as raised:
        run(command, Output(), grace=grace, lines=fault.lines)
    assert marked(mark) == []
    assert time.monotonic() - begin < 15
    # It could write all that it had to say, although nobody has seen it.
    assert (tmp_path / "ended").exists() is (script == LOUD_END)
    if isinstance(raised.value, Stopped):
        assert raised.value.signal == signal.SIGPIPE
    if isinstance(raised.value, ToolError):
        assert str(raised.value).startswith("cannot write to standard output: No space")


def test_a_function_that_has_failed_gets_no_more_lines(tmp_path: Path) -> None:
    seen = []

    def fail(line: str) -> bool:
        seen.append(line)
        raise FaultError

    command = Command(("sh", "-c", "echo a; echo b; sleep 0.1; echo c"), tmp_path)
    with pytest.raises(FaultError):
        run(command, Output(), lines=fail)
    assert seen == ["a"]


ENDED = "Z"  # the state of a process that waits to be collected


def state_of(process: int) -> str | None:
    """Return the state of a process, None when there is none with this number."""
    try:
        stat = Path("/proc", str(process), "stat").read_text("utf-8")
    except FileNotFoundError:
        return None
    return stat.rpartition(")")[2].split()[0]


def wait_for_the_end_of(keeper: int) -> None:
    wait_until(lambda: state_of(keeper) in (ENDED, None))


@FAULTS
@pytest.mark.parametrize(
    "left",
    [
        'sleep "$0"',
        # Only a pipe that is closed ends it before the time for its end is over.
        'bash -c "trap \\"\\" TERM; while [ \\$SECONDS -lt 20 ] && echo; do :; done" "$0"',
    ],
    ids=["silent", "loud"],
)
def test_what_a_success_has_left_ends_when_its_lines_cannot_be_shown(
    left: str, fault: Fault, mark: str, tmp_path: Path
) -> None:
    def show(line: str) -> bool:
        if line:
            wait_for_the_end_of(int(line))
        return fault.lines(line) if line else False

    begin = time.monotonic()
    command = Command(("bash", "-c", f"{left} & echo $PPID", mark), tmp_path)
    with fault.streams(), pytest.raises(fault.error):
        run(command, Output(), lines=show)
    assert marked(mark) == []
    assert time.monotonic() - begin < 15


def test_what_a_success_has_left_ends_after_a_request_to_stop(
    mark: str, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def stop(line: str) -> bool:
        wait_for_the_end_of(int(line))
        signal.raise_signal(signal.SIGTERM)
        return True

    command = Command(("bash", "-c", 'sleep "$0" & echo $PPID', mark), tmp_path)
    with pytest.raises(Stopped) as stopped, stop_by_signals():
        run(command, Output(), lines=stop)
    assert marked(mark) == []
    assert stopped.value.signal == signal.SIGTERM
    assert capfd.readouterr().out.strip().isdecimal()


def test_the_lines_after_a_request_to_stop_are_shown(
    mark: str, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    seen = []

    def stop(line: str) -> bool:
        seen.append(line)
        if line == "ready":
            signal.raise_signal(signal.SIGTERM)
        return True

    command = Command(("bash", "-c", LOUD_END, mark), tmp_path)
    with pytest.raises(Stopped), stop_by_signals():
        run(command, Output(), lines=stop)
    assert marked(mark) == []
    assert (tmp_path / "ended").exists()
    assert seen == ["ready", "0" * 300_000]
    assert capfd.readouterr().out == "".join(f"{line}\n" for line in seen)


def test_the_keeper_is_killed_while_the_program_writes(
    mark: str, tmp_path: Path
) -> None:
    script = """
echo $PPID; sleep "$0" &
trap "" TERM; while [ $SECONDS -lt 20 ] && echo; do :; done
"""

    def kill(line: str) -> bool:
        if line:
            os.kill(int(line), signal.SIGKILL)
        return False

    begin = time.monotonic()
    command = Command(("bash", "-c", script, mark), tmp_path)
    assert run(command, Output(), lines=kill) == 137
    assert marked(mark) == []
    assert time.monotonic() - begin < 15  # it does not wait for a reader


def test_all_that_waits_at_the_end_of_the_keeper_is_shown(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def wait(line: str) -> bool:
        if not line.startswith("0"):  # the program writes more while the tool waits
            wait_for_the_end_of(int(line))
        return True

    # As much as the pipe holds, which is not the same on every computer.
    script = """
import fcntl, os, time

print(os.getppid(), flush=True)
time.sleep(0.2)
size = fcntl.fcntl(1, fcntl.F_GETPIPE_SZ)
os.write(1, b"0" * (size - 1) + b"\\n")
os.write(2, str(size).encode())
"""
    command = Command((sys.executable, "-c", script), tmp_path)
    assert run(command, Output(), lines=wait) == 0
    out, err = capfd.readouterr()
    size = int(err.splitlines()[-1])
    assert out.splitlines()[1:] == ["0" * (size - 1)]


def test_what_a_success_has_left_gets_the_grace_of_the_run(
    mark: str, tmp_path: Path
) -> None:
    # One ends when it is asked to, and takes a note of it; the other one does not.
    script = """
bash -c 'trap "echo > asked; exit" TERM; echo > one; sleep "$0" & wait' "$0" &
bash -c 'trap "" TERM; echo > two; sleep "$0"; true' "$0" &
until [ -e one ] && [ -e two ]; do sleep 0.01; done; echo $PPID
"""

    def fail(line: str) -> bool:
        wait_for_the_end_of(int(line))
        raise FaultError

    begin = time.monotonic()
    with pytest.raises(FaultError):
        run(
            Command(("bash", "-c", script, mark), tmp_path),
            Output(),
            grace=0.5,
            lines=fail,
        )
    assert (tmp_path / "asked").exists()
    assert marked(mark) == []
    assert 0.5 <= time.monotonic() - begin < 15


@pytest.mark.parametrize("lines", [None, bool], ids=["itself", "lines"])
def test_waiting_for_a_program_takes_next_to_nothing(
    lines: Lines | None, tmp_path: Path
) -> None:
    before = resource.getrusage(resource.RUSAGE_SELF).ru_nvcsw
    spent = time.process_time()
    run(Command(("sleep", "1"), tmp_path), Output(), lines=lines)
    # Ten looks a second; a wait with short rests would wake about a thousand times,
    # and one without any rest would compute for the whole second.
    assert resource.getrusage(resource.RUSAGE_SELF).ru_nvcsw - before < 300
    assert time.process_time() - spent < 0.3


@STARTS_WITH_LOCK
def test_open_files(
    start: StartWithLock, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The program gets only the three streams, and the tool keeps nothing open."""
    folder = Path("/proc/self/fd")

    def open_files() -> list[str]:
        return sorted(file.name for file in folder.iterdir())

    before = open_files()
    with tmp_path.joinpath("lock").open("w") as lock:
        assert start(Command(("ls", str(folder)), tmp_path), lock.fileno()) == 0
        with pytest.raises(ToolError):
            start(Command(("true",), tmp_path / "gone"), lock.fileno())
    assert open_files() == before
    # The last one is that of the folder itself.
    assert capfd.readouterr().out == "0\n1\n2\n3\n"


def test_a_dry_run_shows_no_lines(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    command = Command(("touch", "file"), tmp_path)
    assert run(command, Output(dry_run=True), lines=failing) == 0
    assert capfd.readouterr() == ("touch file\n", "")
    assert not (tmp_path / "file").exists()


# --- Questions


type Ask = Callable[..., subprocess.CompletedProcess[str]]


def ask_with_lock(
    command: Command, *, limit: float = process.QUESTION_LIMIT
) -> subprocess.CompletedProcess[str]:
    with Path(os.devnull).open(encoding="utf-8") as lock:
        return ask(command, limit=limit, lock=lock.fileno())


# Without a lock and with one a question is another process, and does the same.
BOTH_WAYS = pytest.mark.parametrize(
    "ask", [ask, ask_with_lock], ids=["alone", "with lock"]
)


@BOTH_WAYS
def test_a_question(
    ask: Ask, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    script = "pwd; echo $A; cat; printf 'a\\351\\r\\n'; echo why >&2; exit 3"
    answer = ask(Command(("sh", "-c", script), tmp_path, {"A": ("new",)}))
    assert answer.returncode == 3
    assert answer.stdout == f"{tmp_path}\nnew\na\ufffd\n"
    assert answer.stderr == "why\n"
    assert capfd.readouterr() == ("", "")


@BOTH_WAYS
def test_a_long_answer(ask: Ask, tmp_path: Path) -> None:
    script = "seq 50000; seq 70000 >&2; seq 60000"
    answer = ask(Command(("sh", "-c", script), tmp_path))
    numbers = "".join(f"{number}\n" for number in range(1, 70_001))
    first, second = (numbers[: numbers.index(end)] for end in ("50001", "60001"))
    assert (answer.returncode, answer.stdout) == (0, first + second)
    assert answer.stderr == numbers


@pytest.mark.parametrize(
    ("ask", "script"),
    [
        *[(ask, script) for script in ('exec sleep "$0"', JOBS, LEFT, STUBBORN)],
        *[(ask_with_lock, script) for script in (JOBS, STUBBORN)],
    ],
    ids=["program", "jobs", "left", "stubborn", "jobs with lock", "stubborn with lock"],
)
def test_a_question_without_an_answer(
    ask: Ask, script: str, mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(process, "GRACE", 0.3)
    program = shutil.which("bash")
    assert program is not None
    with pytest.raises(ToolError) as error:
        ask(Command((program, "-c", script, mark), tmp_path), limit=0.2)
    assert str(error.value) == "bash gave no answer within 0.2 seconds; try it again"
    assert error.value.status == Status.FAILED
    assert marked(mark) == []


@BOTH_WAYS
def test_an_answer_after_the_limit_is_too_late(ask: Ask, tmp_path: Path) -> None:
    command = Command(("sh", "-c", "sleep 0.9; echo late"), tmp_path)
    with pytest.raises(ToolError) as error:
        ask(command, limit=0.2)
    assert str(error.value) == "sh gave no answer within 0.2 seconds; try it again"


@pytest.mark.parametrize("has_lock", [False, True], ids=["alone", "with lock"])
def test_a_question_that_takes_too_long_says_what_helps(
    *, has_lock: bool, tmp_path: Path
) -> None:
    command = Command(("sleep", "1"), tmp_path)
    with Path(os.devnull).open(encoding="utf-8") as file:
        lock = file.fileno() if has_lock else None
        with pytest.raises(ToolError) as error:
            ask(command, limit=0.2, lock=lock, helps="look there")
    assert str(error.value) == "sleep gave no answer within 0.2 seconds; look there"


def test_an_answer_in_bytes(capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """It stays as it is, also what is no text and the ends of the lines."""
    script = (
        "pwd; echo $A; cat; printf 'a\\351\\r\\n\\r'; printf '\\0\\r\\n' >&2; exit 3"
    )
    answer = ask_bytes(Command(("sh", "-c", script), tmp_path, {"A": ("new",)}))
    assert answer.returncode == 3
    assert answer.stdout == os.fsencode(tmp_path) + b"\nnew\na\xe9\r\n\r"
    assert answer.stderr == b"\0\r\n"
    assert capfd.readouterr() == ("", "")


def test_a_question_about_a_file(tmp_path: Path) -> None:
    """More than a pipe holds, for a program that begins to read only after a while."""
    text = b"a\xff\r\n\0" * 200_000
    (tmp_path / "text").write_bytes(text)
    command = Command(("sh", "-c", "sleep 0.3; cat"), tmp_path)
    with (tmp_path / "text").open("rb") as file:
        assert ask_bytes(command, stdin=file).stdout == text


def is_unlocked(folder: Path) -> bool:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(descriptor)
    return True


def test_a_question_in_bytes_keeps_the_lock(mark: str, tmp_path: Path) -> None:
    """Also when the tool is killed: it has no keeper that would end the program."""
    script = """
import fcntl, os, sys
from pathlib import Path

from devflow4qt.process import Command, ask_bytes

folder = os.open(".", os.O_RDONLY)
fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
ask_bytes(Command(tuple(sys.argv[1:]), Path.cwd()), lock=folder)
"""
    program = 'echo > ready; exec sleep "$0"'
    arguments = (sys.executable, "-c", script, "sh", "-c", program, mark)
    with started(*arguments, cwd=tmp_path) as tool:
        wait_until(lambda: (tmp_path / "ready").exists() or tool.poll() is not None)
        tool.kill()
        tool.wait(LIMIT_S)
        (left,) = marked(mark)
        assert not is_unlocked(tmp_path)
        os.kill(left, signal.SIGKILL)
        wait_until(lambda: is_unlocked(tmp_path))


def test_the_open_files_of_a_question_in_bytes(tmp_path: Path) -> None:
    """The three streams, the lock if there is one, and the folder that `ls` opens."""

    def open_files(lock: int | None) -> set[int]:
        answer = ask_bytes(Command(("ls", "/proc/self/fd"), tmp_path), lock=lock)
        return set(map(int, answer.stdout.split()))

    with (tmp_path / "lock").open("w") as file:
        lock = file.fileno()
        assert open_files(None) == {0, 1, 2, 3}
        assert open_files(lock) == {0, 1, 2, lock, 4 if lock == 3 else 3}


@pytest.mark.parametrize("script", [JOBS, STUBBORN], ids=["jobs", "stubborn"])
def test_a_question_in_bytes_without_an_answer(
    script: str, mark: str, tmp_path: Path
) -> None:
    command = Command(("bash", "-c", script, mark), tmp_path)
    with pytest.raises(NoAnswerError) as error:
        ask_bytes(command, limit=0.2, helps="look there")
    assert str(error.value) == "bash gave no answer within 0.2 seconds; look there"
    assert error.value.status == Status.FAILED
    assert marked(mark) == []


def test_a_question_without_an_answer_ends_its_program_at_once(
    mark: str, tmp_path: Path
) -> None:
    """Also when it is the only process of its session."""
    command = Command(("sh", "-c", 'exec sleep "$0"', mark), tmp_path)
    begin = time.monotonic()
    with pytest.raises(NoAnswerError):
        ask_bytes(command, limit=0.2)
    assert time.monotonic() - begin < 20  # it would sleep for a minute
    assert marked(mark) == []


def test_a_question_has_its_number_until_its_session_has_ended(
    mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Afterwards another session could have it, and would be ended too."""
    states: list[str | None] = []

    def end_session(leader: int, grace: float) -> None:
        states.append(state_of(leader))
        keeper_module.end_session(leader, grace)

    monkeypatch.setattr(process, "end_session", end_session)
    with pytest.raises(NoAnswerError):
        ask_bytes(Command(("bash", "-c", JOBS, mark), tmp_path), limit=0.2)
    assert marked(mark) == []
    (state,) = states
    assert state is not None


def test_a_question_in_bytes_has_the_limits_of_the_other_one() -> None:
    limits = inspect.signature(ask_bytes).parameters
    assert (limits["limit"].default, limits["helps"].default) == (60, "try it again")


@BOTH_WAYS
def test_no_answer_is_an_error_of_its_own(ask: Ask, tmp_path: Path) -> None:
    """So a caller can go on with other files, but not without the program."""
    with pytest.raises(NoAnswerError):
        ask(Command(("sleep", "1"), tmp_path), limit=0.2)


@pytest.mark.parametrize("script", [JOBS, STUBBORN], ids=["jobs", "stubborn"])
def test_questions_that_are_stopped(script: str, mark: str, tmp_path: Path) -> None:
    """One that is running ends with all that it has started, long before its limit."""
    command = Command(("bash", "-c", script, mark), tmp_path)
    with ThreadPoolExecutor() as pool:
        asked = pool.submit(ask_bytes, command, limit=LIMIT_S)
        wait_until((tmp_path / "ready").exists)
        begin = time.monotonic()
        with stop_questions():
            error = asked.exception(LIMIT_S)
        assert marked(mark) == []
    assert time.monotonic() - begin < 10
    # So nobody goes on with other files who only expects a program without an answer.
    assert error is not None
    assert not isinstance(error, Exception)


def test_a_question_that_begins_while_they_are_stopped(tmp_path: Path) -> None:
    """No program starts for it, and afterwards all is as before."""
    command = Command(("sh", "-c", "echo > begun; echo answer"), tmp_path)
    with ThreadPoolExecutor() as pool, stop_questions():
        error = pool.submit(ask_bytes, command).exception(LIMIT_S)
    assert error is not None
    assert not isinstance(error, Exception)
    assert not (tmp_path / "begun").exists()
    assert ask_bytes(command).stdout == b"answer\n"


def test_questions_are_possible_again_after_an_error_while_they_are_stopped(
    tmp_path: Path,
) -> None:
    with pytest.raises(KeyError), stop_questions():
        raise KeyError
    assert ask_bytes(Command(("true",), tmp_path)).returncode == 0


def test_a_question_in_bytes_that_cannot_start(tmp_path: Path) -> None:
    with pytest.raises(ToolError) as error:
        ask_bytes(Command(("/none/program",), tmp_path))
    assert not isinstance(error.value, NoAnswerError)
    assert str(error.value) == (
        "cannot start /none/program: No such file or directory; "
        "make sure that this program is there and can be started"
    )


BELOW_KEEPER = pytest.mark.parametrize(
    "start",
    [
        lambda command: run(command, Output()),
        lambda command: run(command, Output(), lines=bool),
        ask_with_lock,
    ],
    ids=["itself", "lines", "question"],
)
# Python 3.12 has no `os.waitid()` on macOS.
WITH_AND_WITHOUT_WAITID = pytest.mark.parametrize(
    "has_waitid", [True, False], ids=["waitid", "no waitid"]
)


@WITH_AND_WITHOUT_WAITID
@BELOW_KEEPER
def test_a_request_to_stop_when_the_keeper_has_ended(
    start: Callable[[Command], object],
    has_waitid: bool,
    mark: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Until somebody has looked how it has ended, what a success has left ends too."""
    look, wait = os.waitid, subprocess.Popen.wait

    def stop_after(keeper: int) -> None:
        wait_for_the_end_of(keeper)
        signal.raise_signal(signal.SIGTERM)

    def late_look(kind: int, keeper: int, options: int) -> os.waitid_result | None:
        stop_after(keeper)
        return look(kind, keeper, options)

    def late_wait(keeper: subprocess.Popen[bytes], timeout: float | None = None) -> int:
        stop_after(keeper.pid)
        return wait(keeper, timeout)

    monkeypatch.setattr(subprocess.Popen, "wait", late_wait)
    if has_waitid:
        monkeypatch.setattr(os, "waitid", late_look)
    else:
        monkeypatch.delattr(os, "waitid")
    command = Command(("bash", "-c", 'sleep "$0" &', mark), tmp_path)
    with pytest.raises(Stopped) as stopped, stop_by_signals():
        start(command)
    assert marked(mark) == []
    assert stopped.value.signal == signal.SIGTERM


@WITH_AND_WITHOUT_WAITID
@BELOW_KEEPER
def test_a_killed_keeper_has_its_number_until_its_session_has_ended(
    start: Callable[[Command], object],
    has_waitid: bool,
    mark: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Afterwards another session could have it, and would be ended too."""
    keepers: list[tuple[int, str | None]] = []

    def end_session(keeper: int, grace: float) -> None:
        keepers.append((keeper, state_of(keeper)))
        keeper_module.end_session(keeper, grace)

    monkeypatch.setattr(process, "end_session", end_session)
    if not has_waitid:
        monkeypatch.delattr(os, "waitid")
    script = 'kill -KILL $PPID; sleep "$0"'
    start(Command(("bash", "-c", script, mark), tmp_path))
    assert marked(mark) == []
    ((number, state),) = keepers
    assert state == (ENDED if has_waitid else None)
    assert state_of(number) is None  # it has been collected


def test_a_keeper_that_has_dumped_its_core(
    mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """It could not end the others either, though the system says it in another way.

    Whether a real core is written depends on the settings of the computer, so only
    what `os.waitid()` says is set here.
    """
    look = os.waitid

    def dumped(kind: int, keeper: int, options: int) -> SimpleNamespace:
        assert look(kind, keeper, options) is not None
        return SimpleNamespace(si_code=os.CLD_DUMPED)

    monkeypatch.setattr(os, "waitid", dumped)
    script = 'kill -KILL $PPID; sleep "$0"'
    run(Command(("bash", "-c", script, mark), tmp_path), Output())
    assert marked(mark) == []


def test_a_stopped_question_is_read_to_its_end(mark: str, tmp_path: Path) -> None:
    """What its program says while it ends must not fail, or it cannot clean up."""
    script = """
trap 'printf "%0300000d\\n" 0; echo > ended; exit' TERM
kill -TERM "$1"
sleep "$0" & wait
"""
    command = Command(("bash", "-c", script, mark, str(os.getpid())), tmp_path)
    with pytest.raises(Stopped), stop_by_signals():
        ask_with_lock(command)
    assert (tmp_path / "ended").exists()
    assert marked(mark) == []


@BELOW_KEEPER
def test_a_request_to_stop_that_does_not_interrupt_the_wait(
    start: Callable[[Command], object], mark: str, tmp_path: Path
) -> None:
    """A signal to another thread wakes no `poll()`, like one just before it."""

    def ask_to_stop() -> None:
        wait_until((tmp_path / "ready").exists)
        time.sleep(0.3)  # the tool waits by now
        signal.pthread_kill(get_ident(), signal.SIGTERM)

    def stopped() -> None:
        with stop_by_signals():
            thread.start()
            start(Command(("sh", "-c", 'echo > ready; sleep "$0"', mark), tmp_path))

    thread = Thread(target=ask_to_stop)
    begin = time.monotonic()
    with pytest.raises(Stopped):
        stopped()
    assert time.monotonic() - begin < 5
    thread.join()
    assert marked(mark) == []


def test_a_question_may_take_a_minute() -> None:
    assert inspect.signature(ask).parameters["limit"].default == 60


def test_another_session_does_not_hold_up_a_question_with_lock(
    mark: str, tmp_path: Path
) -> None:
    script = BESIDE.format("while [ $SECONDS -lt 20 ] && echo more; do :; done")
    begin = time.monotonic()
    answer = ask_with_lock(Command(("bash", "-c", script, mark), tmp_path))
    assert time.monotonic() - begin < 15
    lines = answer.stdout.splitlines()
    assert (answer.returncode, set(lines) - {"more"}) == (3, {"last"})
    wait_until(lambda: marked(mark) == [])  # it ends when nobody reads any more


def test_a_question_with_lock_may_leave_a_server(mark: str, tmp_path: Path) -> None:
    # As a run does it. The server holds both outputs open.
    script = 'sleep "$0" & echo told'
    answer = ask_with_lock(Command(("sh", "-c", script, mark), tmp_path))
    assert (answer.returncode, answer.stdout, answer.stderr) == (0, "told\n", "")
    (server,) = marked(mark)
    os.kill(server, signal.SIGKILL)
    wait_until(lambda: marked(mark) == [])


def test_the_keeper_of_a_question_is_killed(mark: str, tmp_path: Path) -> None:
    script = 'kill -KILL $PPID; echo told; sleep "$0"'
    answer = ask_with_lock(Command(("bash", "-c", script, mark), tmp_path))
    assert answer.returncode == 137
    assert marked(mark) == []


def test_a_question_with_lock_that_cannot_start(tmp_path: Path) -> None:
    # The keeper says it, as for `run()`.
    answer = ask_with_lock(Command(("/none/program",), tmp_path))
    told = "/none/program: No such file or directory\n"
    assert (answer.returncode, answer.stdout, answer.stderr) == (127, "", told)


@pytest.mark.parametrize(
    ("mode", "reason"),
    [(None, "No such file or directory"), (0o644, "Permission denied")],
)
def test_a_question_that_cannot_start(
    mode: int | None, reason: str, tmp_path: Path
) -> None:
    program = tmp_path / "program"
    if mode is not None:
        program.touch(mode)
    with pytest.raises(ToolError) as error:
        ask(Command((str(program),), tmp_path))
    assert str(error.value) == (
        f"cannot start {program}: {reason}; "
        "make sure that this program is there and can be started"
    )
    assert error.value.status == Status.FAILED


# Ends itself at the moment of the request, which wins all the same.
# It ignores the keeper, which would otherwise end it before it is ready.
ANSWER = 'trap "" TERM; kill -TERM "$TOOL"; echo > ready'


@pytest.mark.parametrize(
    ("lock", "script"),
    [
        *[(None, script) for script in (JOBS, LEFT, STUBBORN, ANSWER)],
        *[(0, script) for script in (JOBS, STUBBORN, ANSWER)],
    ],
    ids=[
        *("jobs", "left", "stubborn", "answer"),
        *("jobs with lock", "stubborn with lock", "answer with lock"),
    ],
)
def test_a_request_to_stop_ends_a_question(
    lock: int | None, script: str, mark: str, tmp_path: Path
) -> None:
    # A question changes nothing, so nothing of it has to come to its end.
    tool = f"""
import os, sys
from pathlib import Path

from devflow4qt import process
from devflow4qt.output import Stopped
from devflow4qt.process import Command, ask, stop_by_signals

process.GRACE = 0.3
os.environ["TOOL"] = str(os.getpid())
try:
    with stop_by_signals():
        ask(Command(tuple(sys.argv[1:]), Path.cwd()), lock={lock})
        print("went on")
except Stopped as stopped:
    print("stopped by", stopped.signal.name)
"""
    arguments = (sys.executable, "-c", tool, "bash", "-c", script, mark)
    with started(*arguments, cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        process.terminate()
        out, err = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert (out, err) == ("stopped by SIGTERM\n", "")


# --- The whole tool


def test_the_handlers_are_put_back() -> None:
    with requests_heard():
        before = [signal.getsignal(number) for number in REQUESTS]
        with stop_by_signals():
            assert all(
                signal.getsignal(number) != handler
                for number, handler in zip(REQUESTS, before, strict=True)
            )
        assert [signal.getsignal(number) for number in REQUESTS] == before


def test_a_stop_ends_what_runs_inside_and_is_then_forgotten() -> None:
    with requests_heard():
        went_on: list[bool] = []

        def stop() -> None:
            with stop_by_signals():
                signal.raise_signal(signal.SIGTERM)
                went_on.append(True)  # nothing has looked for the signal

        with pytest.raises(Stopped) as stopped:
            stop()
        assert (went_on, stopped.value.signal) == ([True], signal.SIGTERM)
        # Another Ctrl-C cannot disturb the end of the tool.
        assert {signal.getsignal(number) for number in REQUESTS} == {signal.SIG_IGN}
        with stop_by_signals():
            stop_if_asked()


@pytest.mark.parametrize("by_signal", [True, False])
def test_a_stop_keeps_its_text(by_signal: bool) -> None:
    def stop() -> None:
        with stop_by_signals():
            if by_signal:
                signal.raise_signal(signal.SIGTERM)
            raise Stopped(signal.SIGPIPE, "; still running: net")

    with pytest.raises(Stopped) as stopped:
        stop()
    number = signal.SIGTERM if by_signal else signal.SIGPIPE
    told = (stopped.value.signal, stopped.value.text)
    assert told == (number, "; still running: net")


COMMAND_LINE = """
import signal, sys

from devflow4qt import cli
from devflow4qt.output import Stopped, ToolError
from devflow4qt.process import Command, run


def build(arguments, project, output):
    status = run(Command(PROGRAM, project), output, grace=0.3)
    raise ToolError(f"ended with {status}")


def shown(arguments, project, output):
    seen = []

    def note(line):
        seen.append(line)
        return True

    try:
        run(Command(PROGRAM, project), output, grace=0.3, lines=note)
    except Stopped as stopped:
        raise Stopped(stopped.signal, f"; the last line was {seen[-1]}")
    return "shown"


def interrupted(arguments, project, output):
    signal.raise_signal(signal.SIGINT)
    if PROGRAM:
        raise ToolError("failed")
    return "done"


PROGRAM = tuple(sys.argv[2:])
cli.COMMANDS = {"build": build, "shown": shown, "interrupted": interrupted}
cli.find_project = lambda start, named: start
raise SystemExit(cli.main(sys.argv[1:2]))
"""


def test_an_impatient_user(mark: str, tmp_path: Path) -> None:
    arguments = (sys.executable, "-c", COMMAND_LINE, "build", "bash", "-c", STUBBORN)
    with started(*arguments, mark, cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)

        def interrupt_again() -> bool:
            process.send_signal(signal.SIGINT)
            return process.poll() is not None

        wait_until(interrupt_again, pause_s=0.0005)
        out, err = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert (process.returncode, out) == (1, "")
    assert err.splitlines()[1:] == ["devflow4qt: stopped by SIGINT"]


@pytest.mark.parametrize(
    ("command", "last"),
    # The tool itself notices it when it shows the lines, and has nobody to tell it.
    [("build", ["devflow4qt: ended with 1"]), ("shown", [])],
    ids=["itself", "lines"],
)
def test_nobody_reads_the_output(
    command: str, last: list[str], mark: str, tmp_path: Path
) -> None:
    # As with Ninja below CMake: the closed pipe kills only the one that writes.
    script = "sleep \"$0\" & bash -c 'while echo line; do :; done'; exit 1"
    arguments = (sys.executable, "-c", COMMAND_LINE, command, "bash", "-c", script)
    with started(*arguments, mark, cwd=tmp_path) as process:
        assert process.stdout is not None
        assert process.stderr is not None
        assert process.stdout.readline() == "line\n"
        process.stdout.close()
        assert process.wait(LIMIT_S) == 1
        assert marked(mark) == []
        errors = process.stderr.read().splitlines()
    assert errors[1:] == last


def test_nobody_reads_the_lines_after_a_request_to_stop(
    mark: str, tmp_path: Path
) -> None:
    # As in `devflow4qt test | tee log`, where Ctrl-C ends both: the last line is told
    # all the same, since standard error leads elsewhere.
    script = 'trap "echo bye; exit" TERM; echo ready; sleep "$0" & wait'
    arguments = (sys.executable, "-c", COMMAND_LINE, "shown", "bash", "-c", script)
    with started(*arguments, mark, cwd=tmp_path) as process:
        assert process.stdout is not None
        assert process.stderr is not None
        assert process.stdout.readline() == "ready\n"
        process.stdout.close()
        process.terminate()
        assert process.wait(LIMIT_S) == 1
        assert marked(mark) == []
        errors = process.stderr.read().splitlines()
    assert errors[1:] == ["devflow4qt: stopped by SIGTERM; the last line was bye"]


@pytest.mark.parametrize(
    "script",
    [
        "trap 'echo > ended; exit' TERM; while :; do echo line; done 2> /dev/null",
        'trap "" TERM; while :; do echo line; done 2> /dev/null',
    ],
    ids=["program", "stubborn"],
)
@pytest.mark.parametrize("options", [(), ("-u",)], ids=["buffered", "unbuffered"])
def test_a_request_to_stop_while_the_reader_takes_nothing(
    options: Arguments, script: str, mark: str, tmp_path: Path
) -> None:
    tool = (sys.executable, *options, "-c", COMMAND_LINE, "shown")
    with started(*tool, "bash", "-c", script, mark, cwd=tmp_path) as process:
        assert process.stdout is not None
        assert process.stderr is not None
        # The end that writes, to see when it takes no more.
        pipe = os.open(f"/proc/self/fd/{process.stdout.fileno()}", os.O_WRONLY)
        wait_until(lambda: select.select([], [pipe], [], 0)[1] == [])
        os.close(pipe)
        process.terminate()
        assert process.wait(LIMIT_S) == 1
        assert marked(mark) == []
        errors = process.stderr.read().splitlines()
    assert errors[1:] == ["devflow4qt: stopped by SIGTERM; the last line was line"]
    assert (tmp_path / "ended").exists() is ("ended" in script)


@pytest.mark.parametrize("program", [(), ("false",)], ids=["done", "failed"])
def test_a_signal_after_the_last_program(
    program: tuple[str, ...], tmp_path: Path
) -> None:
    # Neither the success nor the failure is told: the user has asked to stop.
    arguments = (sys.executable, "-c", COMMAND_LINE, "interrupted", *program)
    with started(*arguments, cwd=tmp_path) as process:
        assert process.communicate(timeout=LIMIT_S) == (
            "",
            "devflow4qt: stopped by SIGINT\n",
        )
    assert process.returncode == 1


def test_a_signal_while_a_line_is_written(tmp_path: Path) -> None:
    # There is room for the line, so it is written to its end, and the last one follows.
    script = """
import signal, sys
from io import TextIOWrapper

from devflow4qt import cli


class Interrupted(TextIOWrapper):
    def write(self, text):
        super().write(text)
        signal.raise_signal(signal.SIGTERM)


sys.stderr = Interrupted(open(2, "wb", closefd=False), encoding="utf-8")
cli.COMMANDS = {"build": lambda arguments, project, output: output.notice("a") or "b"}
cli.find_project = lambda start, named: start
raise SystemExit(cli.main(["build"]))
"""
    with started(sys.executable, "-c", script, cwd=tmp_path) as process:
        assert process.communicate(timeout=LIMIT_S) == (
            "",
            "devflow4qt: notice: a\ndevflow4qt: stopped by SIGTERM\n",
        )
    assert process.returncode == 1


@pytest.mark.parametrize("closed", ["<&-", "<&- >&- 2>&-"], ids=["input", "all"])
def test_closed_streams_do_not_disturb_a_program(closed: str, tmp_path: Path) -> None:
    # Without an input the pipe of the keeper would get its number, and its fate.
    starter = ("sh", "-c", f'exec "$0" "$@" {closed}')
    script = "echo out && echo err >&2 && echo > written; exit 7"
    tool = (sys.executable, "-c", COMMAND_LINE, "build", "sh", "-c", script)
    with started(*starter, *tool, cwd=tmp_path) as process:
        _, err = process.communicate(timeout=LIMIT_S)
    assert process.returncode == 1
    assert (tmp_path / "written").exists()
    assert err.endswith("devflow4qt: ended with 7\n") is (closed == "<&-")

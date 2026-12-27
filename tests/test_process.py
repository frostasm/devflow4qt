"""Commands as data, their text for a shell, their start and their end."""

import fcntl
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from pathlib import Path
from threading import Event, Thread

import pytest

from devflow4qt import output, process
from devflow4qt.output import Output, Status, Stopped, ToolError
from devflow4qt.process import (
    Command,
    Value,
    Variable,
    ask,
    run,
    stop_by_signals,
    stop_if_asked,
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


def tool(grace: float, script: str, mark: str) -> tuple[str, ...]:
    """Return the arguments that start the tool with a script for bash."""
    return (sys.executable, "-c", TOOL, str(grace), "bash", "-c", script, mark)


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


def test_a_program_that_succeeds_may_leave_a_server(mark: str, tmp_path: Path) -> None:
    script = 'sleep "$0" & echo $! > server'
    assert run(Command(("sh", "-c", script, mark), tmp_path), Output()) == 0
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
    "start", ["run(command, Output())", "print(ask(command).stdout)"]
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


def run_loudly(command: Command) -> int:
    return run(command, Output())


@pytest.mark.parametrize("start", [run_loudly, ask])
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


@pytest.mark.parametrize("start", [run_loudly, ask])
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
def test_stop(number: signal.Signals, mark: str, tmp_path: Path) -> None:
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


def test_a_program_that_ignores_the_request(mark: str, tmp_path: Path) -> None:
    with started(*tool(0.3, STUBBORN, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        begin = time.monotonic()
        process.terminate()
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert time.monotonic() - begin >= 0.3
    assert told(out) == "stopped by SIGTERM"


@pytest.mark.parametrize("moment", ["PRINTED", "BEFORE", "AFTER"])
def test_a_signal_while_the_keeper_starts(
    moment: str, mark: str, tmp_path: Path
) -> None:
    patch = f"""
import signal, subprocess

from devflow4qt import process

PRINTED, BEFORE, AFTER = range(3)


def interrupt_at(moment):
    if moment == {moment}:
        signal.raise_signal(signal.SIGTERM)


class Popen(subprocess.Popen):
    def _execute_child(self, *arguments):
        interrupt_at(BEFORE)
        super()._execute_child(*arguments)
        interrupt_at(AFTER)  # the process is there, and nobody knows it yet


subprocess.Popen = Popen
process.flush = lambda: interrupt_at(PRINTED)
"""
    arguments = (sys.executable, "-c", patch + TOOL, "30", "sleep", mark)
    with started(*arguments, cwd=tmp_path) as process:
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert out == "before\nstopped by SIGTERM\n"


@pytest.mark.parametrize("start", ["run(command, Output())", "ask(command)"])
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


@pytest.mark.parametrize(
    ("grace", "script"), [(30, JOBS), (0.3, STUBBORN)], ids=["jobs", "stubborn"]
)
def test_the_tool_is_killed(
    grace: float, script: str, mark: str, tmp_path: Path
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
    grace: float, script: str, mark: str, tmp_path: Path
) -> None:
    with started(*tool(grace, script, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        begin = time.monotonic()
        os.kill(find_keeper(process, mark), signal.SIGKILL)
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert time.monotonic() - begin < 20
    assert told(out) == "ended with 137"


def test_the_keeper_gets_the_request(mark: str, tmp_path: Path) -> None:
    with started(*tool(30, JOBS, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        os.kill(find_keeper(process, mark), signal.SIGTERM)
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert told(out) == "ended with 143"


def test_another_session_is_left_alone(mark: str, tmp_path: Path) -> None:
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


def test_an_ignored_hangup_stays_ignored(mark: str, tmp_path: Path) -> None:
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


def test_the_lock_is_kept_by_the_keeper_only(mark: str, tmp_path: Path) -> None:
    def lock() -> int:
        folder = os.open(tmp_path, os.O_RDONLY)
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return folder

    held = lock()
    # A server in a session of its own goes on, and does not know of the lock.
    script = 'setsid sleep "$0" & echo $! > server'
    command = Command(("sh", "-c", script, mark), tmp_path)
    assert run(command, Output(), lock=held) == 0
    with pytest.raises(BlockingIOError):
        lock()
    os.close(held)
    wait_until(lambda: len(marked(mark)) == 1)  # the server may be in its `exec`
    os.close(lock())
    os.kill(int((tmp_path / "server").read_text("utf-8")), signal.SIGKILL)
    wait_until(lambda: marked(mark) == [])


def test_the_lock_is_held_until_the_last_process_has_ended(
    mark: str, tmp_path: Path
) -> None:
    script = """
import fcntl, os, sys
from pathlib import Path

from devflow4qt.output import Output
from devflow4qt.process import Command, run

folder = os.open(".", os.O_RDONLY)
fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
run(Command(tuple(sys.argv[1:]), Path.cwd()), Output(), lock=folder)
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


# --- Questions


def test_a_question(capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    script = "pwd; echo $A; cat; printf 'a\\351\\n'; echo why >&2; exit 3"
    answer = ask(Command(("sh", "-c", script), tmp_path, {"A": ("new",)}))
    assert answer.returncode == 3
    assert answer.stdout == f"{tmp_path}\nnew\na\ufffd\n"
    assert answer.stderr == "why\n"
    assert capfd.readouterr() == ("", "")


@pytest.mark.parametrize(
    "script",
    ['exec sleep "$0"', JOBS, LEFT, STUBBORN],
    ids=["program", "jobs", "left", "stubborn"],
)
def test_a_question_without_an_answer(
    script: str, mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert process.QUESTION_LIMIT == 60
    monkeypatch.setattr(process, "QUESTION_LIMIT", 0.2)
    program = shutil.which("bash")
    assert program is not None
    with pytest.raises(ToolError) as error:
        ask(Command((program, "-c", script, mark), tmp_path))
    assert str(error.value) == "bash gave no answer within 0.2 seconds; try it again"
    assert error.value.status == Status.FAILED
    assert marked(mark) == []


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


@pytest.mark.parametrize(
    "script",
    # The last one ends itself at the moment of the request, which wins all the same.
    [JOBS, LEFT, STUBBORN, 'kill -TERM "$PPID"; echo > ready'],
    ids=["jobs", "left", "stubborn", "answer"],
)
def test_a_request_to_stop_ends_a_question(
    script: str, mark: str, tmp_path: Path
) -> None:
    # A question changes nothing, so nothing of it has to come to its end.
    tool = """
import sys
from pathlib import Path

from devflow4qt.output import Stopped
from devflow4qt.process import Command, ask, stop_by_signals

try:
    with stop_by_signals():
        ask(Command(tuple(sys.argv[1:]), Path.cwd()))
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


@pytest.fixture
def handlers() -> Iterator[None]:
    """Put back the handlers of signals, which a stop leaves as ignored."""
    before = {number: signal.getsignal(number) for number in REQUESTS}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


@pytest.mark.usefixtures("handlers")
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


COMMAND_LINE = """
import signal, sys

from devflow4qt import cli
from devflow4qt.output import ToolError
from devflow4qt.process import Command, run


def build(arguments, project, output):
    status = run(Command(PROGRAM, project), output, grace=0.3)
    raise ToolError(f"ended with {status}")


def interrupted(arguments, project, output):
    signal.raise_signal(signal.SIGINT)
    if PROGRAM:
        raise ToolError("failed")
    return "done"


PROGRAM = tuple(sys.argv[2:])
cli.COMMANDS = {"build": build, "interrupted": interrupted}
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


def test_nobody_reads_the_output(mark: str, tmp_path: Path) -> None:
    # As with Ninja below CMake: the closed pipe kills only the one that writes.
    script = "sleep \"$0\" & bash -c 'while echo line; do :; done'; exit 1"
    arguments = (sys.executable, "-c", COMMAND_LINE, "build", "bash", "-c", script)
    with started(*arguments, mark, cwd=tmp_path) as process:
        assert process.stdout is not None
        assert process.stderr is not None
        assert process.stdout.readline() == "line\n"
        process.stdout.close()
        assert process.wait(LIMIT_S) == 1
        assert marked(mark) == []
        errors = process.stderr.read().splitlines()
    assert errors[1:] == ["devflow4qt: ended with 1"]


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


sys.stderr = Interrupted(sys.stderr.detach(), encoding="utf-8")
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

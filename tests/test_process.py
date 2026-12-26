"""Commands as data, their text for a shell, their start and their end."""

import fcntl
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from devflow4qt import process
from devflow4qt.output import Output, Status, Stopped, ToolError
from devflow4qt.process import Command, Value, Variable, ask, run, stop_by_signals
from tests.processes import LIMIT_S, marked, started, unique_mark, wait_until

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
STUBBORN = 'trap "" TERM; echo > ready; sleep "$0"; sleep "$0"'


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
    command = Command(
        (sys.executable, "-c", SHOW, *UNUSUAL),
        folder,
        {"A": UNUSUAL, "B": (UNUSUAL[4], Variable("HOME"), "\n"), "C": None},
    )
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


def test_order_in_a_pipe(tmp_path: Path) -> None:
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
    assert graces == ["30.0", "1.5", "0.5"]


# --- The end of a program


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_stop(number: signal.Signals, mark: str, tmp_path: Path) -> None:
    with started(*tool(30, JOBS, mark), cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        # The tool, the keeper, the shell and its two jobs.
        assert len(marked(mark)) == 5
        process.send_signal(number)
        out, err = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert told(out) == f"stopped by {number.name}"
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
        os.kill(find_keeper(process, mark), signal.SIGKILL)
        out, _ = process.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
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
    assert len(marked(mark)) == 1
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
run(Command(tuple(sys.argv[1:]), Path.cwd()), Output(), lock=folder, grace=1)
"""
    folder = os.open(tmp_path, os.O_RDONLY)

    def is_free() -> bool:
        try:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    arguments = (sys.executable, "-c", script, "bash", "-c", STUBBORN, mark)
    with started(*arguments, cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        process.kill()
        process.wait(LIMIT_S)
        assert not is_free()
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


def test_a_question_without_an_answer(
    mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert process.QUESTION_LIMIT == 60
    monkeypatch.setattr(process, "QUESTION_LIMIT", 0.2)
    with pytest.raises(ToolError) as error:
        ask(Command(("/usr/bin/sleep", mark), tmp_path))
    assert str(error.value) == "sleep gave no answer within 0.2 seconds; try it again"
    assert error.value.status == Status.FAILED
    assert marked(mark) == []


def test_a_question_that_cannot_start(tmp_path: Path) -> None:
    program = str(tmp_path / "no-such-program")
    with pytest.raises(ToolError) as error:
        ask(Command((program,), tmp_path))
    assert str(error.value) == f"cannot start {program}: No such file or directory"
    assert error.value.status == Status.FAILED


def test_a_question_ends_before_the_tool_stops(mark: str, tmp_path: Path) -> None:
    script = """
import sys
from pathlib import Path

from devflow4qt.output import Stopped
from devflow4qt.process import Command, ask, stop_by_signals

try:
    with stop_by_signals():
        ask(Command(tuple(sys.argv[1:]), Path.cwd()))
        print("went on")
except Stopped as stopped:
    print("stopped by", stopped.signal.name, Path("end").exists())
"""
    question = "echo > ready; until [ -e go ]; do sleep 0.01; done; echo > end"
    arguments = (sys.executable, "-c", script, "sh", "-c", question, mark)
    with started(*arguments, cwd=tmp_path) as process:
        wait_until((tmp_path / "ready").exists)
        process.terminate()
        (tmp_path / "go").touch()
        out, err = process.communicate(timeout=LIMIT_S)
    assert (out, err) == ("stopped by SIGTERM True\n", "")


# --- The whole tool


def test_the_handlers_are_put_back() -> None:
    numbers = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    before = [signal.getsignal(number) for number in numbers]
    with stop_by_signals():
        assert all(
            signal.getsignal(number) != handler
            for number, handler in zip(numbers, before, strict=True)
        )
    assert [signal.getsignal(number) for number in numbers] == before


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


def test_a_signal_between_two_programs(tmp_path: Path) -> None:
    arguments = (sys.executable, "-c", COMMAND_LINE, "interrupted")
    with started(*arguments, cwd=tmp_path) as process:
        out, err = process.communicate(timeout=LIMIT_S)
    assert (process.returncode, out) == (1, "")
    assert err.splitlines()[-1] == "devflow4qt: stopped by SIGINT"
    assert "Traceback" not in err

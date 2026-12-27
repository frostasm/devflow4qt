"""The program that holds another one and everything below it."""

import fcntl
import os
import resource
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Generator, Iterator, Mapping
from contextlib import contextmanager
from io import FileIO
from pathlib import Path

import pytest

from devflow4qt import keeper
from devflow4qt.keeper import end_session, ends_itself, session_members
from tests.processes import (
    LIMIT_S,
    REQUESTS,
    marked,
    started,
    unique_mark,
    wait_until,
)

# Two jobs in process groups of their own, as Ninja starts them. The mark is `$0`.
JOBS = 'set -m; sleep "$0" & sleep "$0" & echo > ready; wait'
STUBBORN = 'trap "" TERM; echo > ready; sleep "$0"; sleep "$0"'
# The keeper with a fault of its own, which comes up while a program is running.
FAULT = """
import sys

from devflow4qt import keeper


def fail(child, pipe, signals):
    raise RuntimeError("a fault of the keeper")


keeper.ends_itself = fail
sys.exit(keeper.main(sys.argv[1:]))
"""
# The keeper that sees a request to stop only when the program has ended.
LATE = """
import sys

from devflow4qt import keeper

wait = keeper.ends_itself


def when_the_program_has_ended(child, pipe, signals):
    child.wait()
    return wait(child, pipe, signals)


keeper.ends_itself = when_the_program_has_ended
sys.exit(keeper.main(sys.argv[1:]))
"""
needs_ps = pytest.mark.skipif(shutil.which("ps") is None, reason="no ps in PATH")


@pytest.fixture
def mark() -> Iterator[str]:
    with unique_mark() as number:
        yield number


@contextmanager
def session(script: str, mark: str, folder: Path) -> Generator[int]:
    """Run a script and then `sleep` as the leader of a session.

    Give its number when the script has written `ready`.
    """
    script = f'{script}\nexec sleep "$0"'
    with started("bash", "-c", script, mark, cwd=folder, own_session=True) as leader:
        wait_until((folder / "ready").exists)
        assert leader.pid != os.getsid(0)
        yield leader.pid
        leader.kill()


@contextmanager
def held(
    *program: str, folder: Path, starter: tuple[str, ...] = (), grace: str = "30"
) -> Generator[tuple[subprocess.Popen[str], FileIO]]:
    """Start the keeper as `run()` does; give it and the end of the pipe that holds it."""
    reader, writer = os.pipe()
    arguments = (sys.executable, "-I", "-S", keeper.__file__, str(reader), grace)
    with (
        FileIO(reader),
        FileIO(writer, "w") as pipe,
        started(
            *(*starter, *arguments, *program),
            cwd=folder,
            own_session=True,
            pass_fds=[reader],
        ) as process,
    ):
        yield process, pipe


def test_members_of_a_session(mark: str, tmp_path: Path) -> None:
    script = 'sleep "$0" & sleep "$0" & jobs -p > jobs; mv jobs ready; wait'
    with session(script, mark, tmp_path) as leader:
        jobs = [int(line) for line in (tmp_path / "ready").read_text("utf-8").split()]
        assert len(jobs) == 2
        assert sorted(session_members(leader)) == sorted(jobs)
        end_session(leader, 30)


@pytest.mark.parametrize(
    "proc", ["/proc", pytest.param("/none", marks=needs_ps)], ids=["proc", "ps"]
)
def test_a_process_that_has_ended_is_no_member(
    proc: str, mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # `exec` leaves a leader that never asks how its first child has ended.
    script = """
(until [ -e go ]; do sleep 0.01; done) & echo $! > ended
sleep "$0" & echo $! > job; mv job ready
"""
    monkeypatch.setattr(keeper, "PROC", Path(proc))
    with session(script, mark, tmp_path) as leader:
        ended = Path("/proc", (tmp_path / "ended").read_text("utf-8").strip(), "stat")
        job = int((tmp_path / "ready").read_text("utf-8"))
        assert job in session_members(leader)
        name = Path("/proc", str(leader), "comm")
        wait_until(lambda: name.read_text("utf-8") == "sleep\n")
        (tmp_path / "go").touch()
        wait_until(lambda: ") Z " in ended.read_text("utf-8"))
        assert session_members(leader) == [job]
        end_session(leader, 30)
        assert set(marked(mark)) <= {leader}  # which can be in its `exec`


@pytest.mark.parametrize("name", ["'a b'", "'x) Z 1 1 1'", "') ('", "$'\\351'"])
def test_the_name_of_a_program_can_be_anything(
    name: str, mark: str, tmp_path: Path
) -> None:
    script = (
        f"(echo {name} > /proc/$BASHPID/comm; echo $BASHPID > name; mv name ready;"
        ' sleep "$0"; true) & wait'
    )
    with session(script, mark, tmp_path) as leader:
        named = int((tmp_path / "ready").read_text("utf-8"))
        assert named in session_members(leader)
        end_session(leader, 30)


def test_a_process_that_ends_while_the_list_is_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "self").mkdir()
    (tmp_path / "self" / "stat").write_text("5 (a) S 1 5 5 0", encoding="utf-8")
    # Every second one has ended, and so has no `stat` any more.
    for number in range(6, 26):
        (tmp_path / str(number)).mkdir()
        if number % 2:
            stat = f"{number} (b) S 5 5 5 0"
            (tmp_path / str(number) / "stat").write_text(stat, encoding="utf-8")
    monkeypatch.setattr(keeper, "PROC", tmp_path)
    assert sorted(session_members(5)) == list(range(7, 26, 2))


def stand_in_ps(folder: Path, script: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `session_members()` ask a `ps` that is this script of the shell."""
    program = folder / "ps"
    program.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(keeper, "PROC", folder / "no proc")


def test_a_ps_that_fails_is_not_an_empty_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Otherwise nothing is stopped, and nobody says so."""
    stand_in_ps(tmp_path, "exit 1", monkeypatch)
    with pytest.raises(subprocess.CalledProcessError):
        session_members(os.getpid())


def test_what_ps_tells(
    mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Its states have more than one letter, and not all it lists is still there."""
    script = 'for name in waits ended refused; do sleep "$0" & echo $! > $name; done'
    with session(f"{script}; echo > ready", mark, tmp_path) as leader:
        waits, ended, refused = (
            int((tmp_path / name).read_text("utf-8"))
            for name in ("waits", "ended", "refused")
        )
        with subprocess.Popen(["true"]) as child:
            gone = child.pid
        lines = f"{gone} R+\n{refused} S\n{ended} Z+\n{leader} Ss\n{waits} SN+"
        getsid = os.getsid

        def refuse(pid: int) -> int:
            if pid == refused:
                raise PermissionError  # as POSIX allows for another session
            return getsid(pid)

        with monkeypatch.context() as patch:
            stand_in_ps(tmp_path, f"printf '{lines}\\n'", patch)
            patch.setattr(os, "getsid", refuse)
            assert session_members(leader) == [waits]
        end_session(leader, 30)


@needs_ps
@pytest.mark.parametrize("files", [(), ("self", "1")], ids=["empty", "no stat"])
def test_a_proc_without_stat_is_not_read(
    files: tuple[str, ...],
    mark: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """As on a BSD, where `/proc` can be there and look different."""
    proc = tmp_path / "proc"
    proc.mkdir()
    for name in files:
        (proc / name).mkdir()
    with session('sleep "$0" & echo $! > job; mv job ready', mark, tmp_path) as leader:
        job = int((tmp_path / "ready").read_text("utf-8"))
        monkeypatch.setattr(keeper, "PROC", proc)
        assert session_members(leader) == [job]
        monkeypatch.undo()
        end_session(leader, 30)


def test_parents_are_asked_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """CMake would go on, and write its cache, when its child had ended before it."""
    looks = [[40, 3, 17], [], []]
    asked: list[int] = []
    monkeypatch.setattr(keeper, "session_members", lambda _: looks.pop(0))
    monkeypatch.setattr(os, "kill", lambda process, _: asked.append(process))
    end_session(5, 30)
    assert asked == [3, 17, 40]


@needs_ps
def test_the_program_that_lists_processes_is_no_member(tmp_path: Path) -> None:
    script = """
import os
from pathlib import Path

from devflow4qt import keeper

keeper.PROC = Path("/none")
print(keeper.session_members(os.getpid()))
"""
    arguments = (sys.executable, "-c", script)
    with started(*arguments, cwd=tmp_path, own_session=True) as process:
        assert process.communicate(timeout=LIMIT_S) == ("[]\n", "")


def test_the_end_reaches_every_process_group(mark: str, tmp_path: Path) -> None:
    with session(JOBS, mark, tmp_path) as leader:
        # A job has no arguments to see while it becomes `sleep`.
        wait_until(lambda: len({os.getpgid(pid) for pid in marked(mark)}) == 3)
        end_session(leader, 30)
        assert set(marked(mark)) <= {leader}  # which can be in its `exec`


def test_the_end_reaches_processes_that_appear_later(mark: str, tmp_path: Path) -> None:
    # The request makes this member start another one, and wait for it.
    script = '(trap \'sleep "$0"; echo > asked\' TERM; echo > ready; sleep "$0") & wait'
    with session(script, mark, tmp_path) as leader:
        end_session(leader, 30)
        assert (tmp_path / "asked").exists()
        assert set(marked(mark)) <= {leader}  # which can be in its `exec`


def test_a_process_is_asked_only_once(mark: str, tmp_path: Path) -> None:
    # Another request could interrupt the program while it cleans up.
    script = """
(trap 'echo asked >> requests; stop=1' TERM
 echo > ready
 until [ "$stop" ]; do sleep 0.02; done
 for _ in 1 2 3 4 5; do sleep 0.1; done
 echo cleaned >> requests) & wait
"""
    with session(script, mark, tmp_path) as leader:
        end_session(leader, 30)
        requests = (tmp_path / "requests").read_text("utf-8")
        assert requests == "asked\ncleaned\n"


def requests_of(
    looks: list[list[int]],
    grace: float,
    monkeypatch: pytest.MonkeyPatch,
    errors: Mapping[int, type[OSError]] = {},
) -> list[tuple[int, int]]:
    """Return what `end_session()` sends when the looks for members find these.

    No signal is sent: a list made here can be exact, and a real one could be asked
    before it is ready. A look more than these is a failure.
    """
    there = iter(looks)
    requests = []

    def kill(process: int, number: int) -> None:
        requests.append((process, number))
        if process in errors:
            raise errors[process]

    monkeypatch.setattr(keeper, "session_members", lambda session: next(there))
    monkeypatch.setattr(os, "kill", kill)
    end_session(6, grace)
    assert list(there) == []
    return requests


def test_a_process_that_appears_later_is_asked_only_once_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The third look finds one again that the second one has missed.
    looks = [[7], [8], [7, 8], [], []]
    assert requests_of(looks, 30, monkeypatch) == [
        (7, signal.SIGTERM),
        (8, signal.SIGTERM),
    ]


def test_after_the_grace_every_member_is_killed_in_each_look(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert requests_of([[7], [7], [], []], 0, monkeypatch) == [
        (7, signal.SIGKILL),
        (7, signal.SIGKILL),
    ]


def test_there_is_a_pause_between_two_looks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Otherwise the keeper needs a whole processor while it waits."""
    looks = 0
    end = time.monotonic() + 0.5

    def members(session: int) -> list[int]:
        nonlocal looks
        looks += 1
        return [7] if time.monotonic() < end else []

    monkeypatch.setattr(keeper, "session_members", members)
    monkeypatch.setattr(os, "kill", lambda process, number: None)
    end_session(6, 30)
    assert looks <= 5 + 1 + 2  # the last two find nobody


def test_a_process_that_ends_before_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    errors = {7: ProcessLookupError}
    assert requests_of([[7, 8], [], []], 30, monkeypatch, errors) == [
        (7, signal.SIGTERM),
        (8, signal.SIGTERM),
    ]


def test_a_process_of_another_user_is_not_waited_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    errors = {9: PermissionError}
    assert requests_of([[9], [9], [9]], 30, monkeypatch, errors) == [
        (9, signal.SIGTERM)
    ]


def test_a_member_that_hands_over_during_a_look_is_not_the_last(
    mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Asked to stop, it starts another process and ends. Both happens in the second look,
    # after the numbers of all processes were read, and before the state of this one is.
    # So the look finds neither of them.
    script = (
        "(trap 'until [ -e go ]; do sleep 0.01; done; sleep \"$0\" & exit' TERM;"
        " echo $BASHPID > member; mv member ready; while :; do sleep 0.01; done) & wait"
    )
    look = keeper.session_members
    looks = 0

    def slow_look(session: int) -> list[int]:
        nonlocal looks
        looks += 1
        if looks != 2:
            return look(session)
        numbers = list(Path("/proc").iterdir())
        (tmp_path / "go").touch()
        wait_until(lambda: member not in look(session))
        with monkeypatch.context() as patch:
            patch.setattr(Path, "iterdir", lambda folder: iter(numbers))
            return look(session)

    with session(script, mark, tmp_path) as leader:
        member = int((tmp_path / "ready").read_text("utf-8"))
        monkeypatch.setattr(keeper, "session_members", slow_look)
        end_session(leader, 30)
        assert set(marked(mark)) <= {leader}  # which can be in its `exec`


def test_a_process_that_ignores_the_request_is_killed_after_the_grace(
    mark: str, tmp_path: Path
) -> None:
    with session(f"({STUBBORN}) & wait", mark, tmp_path) as leader:
        begin = time.monotonic()
        end_session(leader, 0.5)
        assert 0.5 <= time.monotonic() - begin < 5
        assert set(marked(mark)) <= {leader}  # which can be in its `exec`


def test_a_process_of_another_user_is_left_alone(
    mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = 'sleep "$0" & echo $! > foreign; sleep "$0" & echo > ready; wait'
    kill = os.kill

    def refuse(pid: int, number: int) -> None:
        if pid == foreign:
            raise PermissionError
        kill(pid, number)

    with session(script, mark, tmp_path) as leader:
        foreign = int((tmp_path / "foreign").read_text("utf-8"))
        monkeypatch.setattr(os, "kill", refuse)
        end_session(leader, 30)
        assert sorted(marked(mark)) == sorted([leader, foreign])
        kill(foreign, signal.SIGKILL)
        wait_until(lambda: marked(mark) == [leader])


def test_an_empty_session_needs_no_time(mark: str, tmp_path: Path) -> None:
    with session("echo > ready", mark, tmp_path) as leader:
        begin = time.monotonic()
        end_session(leader, 30)
        assert time.monotonic() - begin < 5
        assert set(marked(mark)) <= {leader}  # which can be in its `exec`


@pytest.mark.parametrize(
    ("noted", "is_held", "seconds", "expected"),
    [
        ((signal.SIGTERM,), True, "5", False),
        ((signal.SIGCHLD,), False, "5", False),
        ((signal.SIGCHLD,), True, "0", True),
        # The request was there before anybody saw that the program has ended.
        ((signal.SIGTERM,), True, "0", False),
        ((signal.SIGCHLD,), False, "0", False),
        # Also one that has come after the news of the end.
        ((signal.SIGCHLD, signal.SIGINT), True, "0", False),
    ],
)
def test_what_ends_the_wait(
    noted: tuple[signal.Signals, ...], is_held: bool, seconds: str, expected: bool
) -> None:
    pipe, holder = os.pipe()
    signals, note = os.pipe()
    os.write(note, bytes(noted))
    os.close(note)  # so that nothing blocks, whatever is read
    if not is_held:
        os.close(holder)
    with subprocess.Popen(["sleep", seconds]) as child:
        if seconds == "0":
            child.wait()
        assert ends_itself(child, pipe, signals) is expected
        child.kill()
    for end in (pipe, signals, *([holder] if is_held else [])):
        os.close(end)


def test_a_request_that_comes_with_the_end_wins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pipe closes at the moment at which the end of the program is seen."""
    pipe, holder = os.pipe()
    signals, note = os.pipe()
    os.write(note, bytes([signal.SIGCHLD]))
    with subprocess.Popen(["true"]) as child:

        def end_and_close() -> int:
            os.close(holder)
            return child.wait()

        monkeypatch.setattr(child, "poll", end_and_close)
        assert ends_itself(child, pipe, signals) is False
    for end in (pipe, signals, note):
        os.close(end)


def test_the_number_of_a_pipe_can_be_high() -> None:
    limits = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(4096, limits[1]), limits[1]))
    pipe, holder = os.pipe()
    signals, note = os.pipe()
    try:
        high = fcntl.fcntl(pipe, fcntl.F_DUPFD_CLOEXEC, 1024)
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, limits)
    os.close(holder)
    with subprocess.Popen(["sleep", "5"]) as child:
        assert ends_itself(child, high, signals) is False
        child.kill()
    for end in (pipe, high, signals, note):
        os.close(end)


@pytest.mark.parametrize(
    ("script", "status"),
    [("exit 0", 0), ("exit 7", 7), ("exit 255", 255), ("kill -KILL $$", 137)],
)
def test_the_status_of_the_program(script: str, status: int, tmp_path: Path) -> None:
    with held("sh", "-c", script, folder=tmp_path) as (process, _):
        assert process.communicate(timeout=LIMIT_S) == ("", "")
        assert process.returncode == status


@pytest.mark.parametrize("option", ["--ignore-signal=CHLD", "--block-signal=CHLD"])
def test_the_end_is_seen_when_the_caller_hears_of_none(
    option: str, tmp_path: Path
) -> None:
    # The program ends only after its start, when the keeper already waits.
    script = "echo > ready; until [ -e go ]; do sleep 0.01; done; exit 7"
    starter = ("env", option)
    with held("sh", "-c", script, folder=tmp_path, starter=starter) as (process, _):
        wait_until((tmp_path / "ready").exists)
        (tmp_path / "go").touch()
        assert process.wait(LIMIT_S) == 7


@pytest.mark.parametrize(
    ("mode", "reason"),
    [(None, "No such file or directory"), (0o644, "Permission denied")],
)
def test_a_program_that_cannot_start(
    mode: int | None, reason: str, tmp_path: Path
) -> None:
    program = tmp_path / "program"
    if mode is not None:
        program.touch(mode)
    with held(str(program), folder=tmp_path) as (process, _):
        assert process.communicate(timeout=LIMIT_S) == ("", f"{program}: {reason}\n")
        assert process.returncode == 127


def test_the_keeper_stops_when_nobody_holds_the_pipe(mark: str, tmp_path: Path) -> None:
    with held("bash", "-c", JOBS, mark, folder=tmp_path) as (process, pipe):
        wait_until((tmp_path / "ready").exists)
        wait_until(lambda: len(marked(mark)) == 4)  # a job may be in its `exec`
        pipe.close()
        assert process.wait(LIMIT_S) == 143
        assert marked(mark) == []


@pytest.mark.parametrize(
    "starter", [(), ("env", "--block-signal")], ids=["plain", "blocked"]
)
@pytest.mark.parametrize("number", REQUESTS)
def test_the_keeper_stops_after_a_signal(
    number: signal.Signals, starter: tuple[str, ...], mark: str, tmp_path: Path
) -> None:
    # The program ends with 0 when it is asked, which must not look like a success.
    script = "trap 'exit 0' TERM; echo > ready; sleep \"$0\" & wait"
    program = ("sh", "-c", script, mark)
    with held(*program, folder=tmp_path, starter=starter) as (process, _):
        wait_until((tmp_path / "ready").exists)
        process.send_signal(number)
        assert process.wait(LIMIT_S) == 143
        assert marked(mark) == []


def signals_of(line: str) -> set[signal.Signals]:
    """Return the signals of a mask in `/proc/PID/status` that matter to a program."""
    mask = int(line.split()[1], 16)
    heeded = (*REQUESTS, signal.SIGCHLD, signal.SIGPIPE)
    return {number for number in heeded if mask & 1 << number - 1}


@pytest.mark.parametrize(
    ("starter", "ignored"),
    [
        ((), set()),
        (("env", "--block-signal"), set()),
        (("env", "--ignore-signal=HUP"), {signal.SIGHUP}),  # as under `nohup`
    ],
    ids=["plain", "blocked", "nohup"],
)
def test_the_signals_of_the_program(
    starter: tuple[str, ...], ignored: set[signal.Signals], tmp_path: Path
) -> None:
    """It can be stopped, and it keeps only what the caller has ignored on purpose."""
    program = ("grep", "-E", "^Sig(Blk|Ign):", "/proc/self/status")
    with held(*program, folder=tmp_path, starter=starter) as (process, _):
        blocked, not_heeded = process.communicate(timeout=LIMIT_S)[0].splitlines()
    # A blocked SIGPIPE stops nothing, so it stays as the caller has it.
    assert signals_of(blocked) - {signal.SIGPIPE} == set()
    assert signals_of(not_heeded) == ignored


def processor_time(process: subprocess.Popen[str]) -> tuple[int, float]:
    """Wait for a process; return its status and the seconds it has had a processor."""
    _, status, usage = os.wait4(process.pid, 0)
    process.returncode = os.waitstatus_to_exitcode(status)
    return process.returncode, usage.ru_utime + usage.ru_stime


def test_the_keeper_waits_without_the_processor(tmp_path: Path) -> None:
    with held("sleep", "1", folder=tmp_path) as (process, _):
        status, seconds = processor_time(process)
    assert status == 0
    assert seconds < 0.5


def test_the_grace_of_the_keeper(mark: str, tmp_path: Path) -> None:
    program = ("bash", "-c", STUBBORN, mark)
    with held(*program, folder=tmp_path, grace="1") as (process, pipe):
        wait_until((tmp_path / "ready").exists)
        begin = time.monotonic()
        pipe.close()
        status = process.wait(LIMIT_S)
    assert 1 <= time.monotonic() - begin < 20
    assert (status, marked(mark)) == (143, [])


def test_a_fault_of_the_keeper_leaves_no_jobs(mark: str, tmp_path: Path) -> None:
    arguments = (sys.executable, "-c", FAULT, "0", "30", "bash", "-c", JOBS, mark)
    with started(*arguments, cwd=tmp_path, own_session=True) as process:
        # Not its output, which the jobs would keep open.
        assert process.wait(LIMIT_S) == 1
        assert marked(mark) == []
        assert process.stderr is not None
        assert "RuntimeError: a fault of the keeper" in process.stderr.read()


def test_a_request_to_stop_wins_over_a_success(mark: str, tmp_path: Path) -> None:
    # Its input is at its end from the start, like a pipe that the tool has closed.
    script = 'sleep "$0" & exit 0'
    arguments = (sys.executable, "-c", LATE, "0", "30", "sh", "-c", script, mark)
    with started(*arguments, cwd=tmp_path, own_session=True) as process:
        assert process.wait(LIMIT_S) == 143
        assert marked(mark) == []


def test_a_program_that_fails_leaves_no_jobs(mark: str, tmp_path: Path) -> None:
    # So does CMake with 1, when a closed pipe has killed Ninja, but not its jobs.
    script = 'sleep "$0" & exit 1'
    with held("sh", "-c", script, mark, folder=tmp_path) as (process, _):
        assert process.wait(LIMIT_S) == 1
        assert marked(mark) == []


def test_a_program_that_succeeds_may_leave_a_server(mark: str, tmp_path: Path) -> None:
    script = 'sleep "$0" & echo $! > server'
    with held("sh", "-c", script, mark, folder=tmp_path) as (process, _):
        assert process.wait(LIMIT_S) == 0
        server = int((tmp_path / "server").read_text("utf-8"))
        wait_until(lambda: marked(mark) == [server])  # it may be in its `exec`
        os.kill(server, signal.SIGKILL)
        wait_until(lambda: marked(mark) == [])

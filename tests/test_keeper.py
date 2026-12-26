"""The program that holds another one and everything below it."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from io import FileIO
from pathlib import Path

import pytest

from devflow4qt import keeper
from devflow4qt.keeper import end_session, ends_itself, session_members
from tests.processes import LIMIT_S, marked, started, unique_mark, wait_until

# Two jobs in process groups of their own, as Ninja starts them. The mark is `$0`.
JOBS = 'set -m; sleep "$0" & sleep "$0" & echo > ready; wait'
STUBBORN = 'trap "" TERM; echo > ready; sleep "$0"; sleep "$0"'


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
    *program: str, folder: Path, starter: tuple[str, ...] = ()
) -> Generator[tuple[subprocess.Popen[str], FileIO]]:
    """Start the keeper as `run()` does; give it and the end of the pipe that holds it."""
    reader, writer = os.pipe()
    arguments = (sys.executable, "-I", "-S", keeper.__file__, str(reader), "30")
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


@pytest.mark.parametrize("proc", ["/proc", "/none"], ids=["proc", "ps"])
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
        assert marked(mark) == [leader]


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
    for name, stat in {"self": "5 (a) S 1 5 5 0", "7": "7 (b) S 5 5 5 0"}.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "stat").write_text(stat, encoding="utf-8")
    (tmp_path / "6").mkdir()  # its `stat` is gone
    monkeypatch.setattr(keeper, "PROC", tmp_path)
    assert session_members(5) == [7]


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
        assert len({os.getpgid(pid) for pid in marked(mark)}) == 3
        end_session(leader, 30)
        assert marked(mark) == [leader]


def test_the_end_reaches_processes_that_appear_later(mark: str, tmp_path: Path) -> None:
    # The request makes this member start another one, and wait for it.
    script = '(trap \'sleep "$0"; echo > asked\' TERM; echo > ready; sleep "$0") & wait'
    with session(script, mark, tmp_path) as leader:
        end_session(leader, 30)
        assert (tmp_path / "asked").exists()
        assert marked(mark) == [leader]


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


def test_a_process_that_appears_later_is_asked_only_once_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A list of processes made here, since a real one could be asked before it is ready.
    looks = iter([[7], [7, 8], [7, 8], []])
    requests = []
    monkeypatch.setattr(keeper, "session_members", lambda session: next(looks))
    monkeypatch.setattr(os, "kill", lambda *request: requests.append(request))
    end_session(6, 30)
    assert requests == [(7, signal.SIGTERM), (8, signal.SIGTERM)]


def test_a_process_that_ignores_the_request_is_killed_after_the_grace(
    mark: str, tmp_path: Path
) -> None:
    with session(f"({STUBBORN}) & wait", mark, tmp_path) as leader:
        begin = time.monotonic()
        end_session(leader, 0.5)
        assert 0.5 <= time.monotonic() - begin < 5
        assert marked(mark) == [leader]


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
        assert marked(mark) == [leader]


@pytest.mark.parametrize(
    ("noted", "is_held", "seconds", "expected"),
    [
        (signal.SIGTERM, True, "5", False),
        (signal.SIGCHLD, False, "5", False),
        (signal.SIGCHLD, True, "0", True),
    ],
)
def test_what_ends_the_wait(
    noted: signal.Signals, is_held: bool, seconds: str, expected: bool
) -> None:
    pipe, holder = os.pipe()
    signals, note = os.pipe()
    os.write(note, bytes([noted]))
    os.close(note)  # so that nothing blocks, whatever is read
    if not is_held:
        os.close(holder)
    with subprocess.Popen(["sleep", seconds]) as child:
        assert ends_itself(child, pipe, signals) is expected
        child.kill()
    for end in (pipe, signals, *([holder] if is_held else [])):
        os.close(end)


@pytest.mark.parametrize(
    ("script", "status"),
    [("exit 0", 0), ("exit 7", 7), ("exit 255", 255), ("kill -KILL $$", 137)],
)
def test_the_status_of_the_program(script: str, status: int, tmp_path: Path) -> None:
    with held("sh", "-c", script, folder=tmp_path) as (process, _):
        assert process.communicate(timeout=LIMIT_S) == ("", "")
        assert process.returncode == status


def test_the_end_is_seen_when_the_caller_ignores_ended_programs(tmp_path: Path) -> None:
    starter = ("env", "--ignore-signal=CHLD")
    with held("sh", "-c", "exit 7", folder=tmp_path, starter=starter) as (process, _):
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
        assert len(marked(mark)) == 4
        pipe.close()
        assert process.wait(LIMIT_S) == 143
        assert marked(mark) == []


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_the_keeper_stops_after_a_signal(
    number: signal.Signals, mark: str, tmp_path: Path
) -> None:
    # The program ends with 0 when it is asked, which must not look like a success.
    script = "trap 'exit 0' TERM; echo > ready; sleep \"$0\" & wait"
    with held("sh", "-c", script, mark, folder=tmp_path) as (process, _):
        wait_until((tmp_path / "ready").exists)
        process.send_signal(number)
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
        assert marked(mark) == [server]
        os.kill(server, signal.SIGKILL)
        wait_until(lambda: marked(mark) == [])

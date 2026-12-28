"""What both formatters share: several questions at once, reading, and an error."""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Barrier, Event, Lock
from typing import Final

import pytest

from devflow4qt.at_once import at_once
from devflow4qt.formatters import Refusal, read_all, wrong_settings
from devflow4qt.output import Status, ToolError
from devflow4qt.process import Command, NoAnswerError, ask_bytes
from devflow4qt.programs import Program
from devflow4qt.replacing import Original
from tests.processes import LIMIT_S, marked, started, unique_mark, wait_until
from tests.support import not_as_root

# The tool with a command that asks twenty programs, on a computer with twenty processors.
# Each writes a file and then sleeps. The file `stop` lets a thread of the tool, and not
# the main one, get the signal.
MANY_QUESTIONS: Final = """
import os
import signal
import sys
import time
from pathlib import Path
from threading import Thread, get_ident

from devflow4qt import cli
from devflow4qt.at_once import at_once
from devflow4qt.process import Command, ask_bytes

os.sched_getaffinity = lambda process: set(range(20))
SCRIPT = 'echo >"ready$1"; exec sleep "$0"'


def ask_many(arguments, project, output):
    def ask(number):
        ask_bytes(Command(("sh", "-c", SCRIPT, sys.argv[1], str(number)), Path.cwd()))

    at_once(ask, range(20))
    return "went on"


def stop_when_told():
    while not Path("stop").exists():
        time.sleep(0.01)
    signal.pthread_kill(get_ident(), signal.SIGTERM)


Thread(target=stop_when_told, daemon=True).start()
cli.COMMANDS = {"format": ask_many}
cli.find_project = lambda start, named: start
raise SystemExit(cli.main(["format"]))
"""


@pytest.fixture
def mark() -> Iterator[str]:
    with unique_mark() as number:
        yield number


def has_processors(count: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """Let the tool have as many processors as the test needs."""
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: set(range(count)))


# --- Several questions at the same time


def test_the_results_have_the_order_of_the_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    has_processors(2, monkeypatch)
    is_last_done = Event()

    def work(number: int) -> str:
        if number == 0:
            assert is_last_done.wait(LIMIT_S)
        elif number == 3:
            is_last_done.set()
        return f"result {number}"

    assert at_once(work, range(4)) == [f"result {number}" for number in range(4)]
    assert at_once(work, ()) == []


@pytest.mark.parametrize(("processors", "most"), [(20, 8), (8, 8), (3, 3), (1, 1)])
def test_as_many_at_the_same_time_as_there_are_processors(
    processors: int, most: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """But never more than eight."""
    has_processors(processors, monkeypatch)
    together, lock, running = Barrier(most), Lock(), set[int]()
    seen = []

    def work(number: int) -> None:
        with lock:
            running.add(number)
            seen.append(len(running))
        together.wait(LIMIT_S)  # goes on only when `most` have come here
        time.sleep(0.2)  # stay, so that one more than `most` would be seen
        with lock:
            running.remove(number)

    at_once(work, range(2 * most))
    assert max(seen) == most


def test_a_system_that_does_not_tell_the_processors_of_a_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(os, "sched_getaffinity")  # as on macOS
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    together = Barrier(2)
    assert sorted(at_once(lambda _: together.wait(LIMIT_S), range(2))) == [0, 1]


def test_the_error_is_that_of_the_first_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also when a later one comes to its error first."""
    has_processors(2, monkeypatch)
    has_failed = Event()

    def work(number: int) -> None:
        if number == 0:
            assert has_failed.wait(LIMIT_S)
        else:
            has_failed.set()
        raise ValueError(number)

    with pytest.raises(ValueError, match=r"^0$"):
        at_once(work, range(2))


def test_after_an_error_nothing_is_running(monkeypatch: pytest.MonkeyPatch) -> None:
    has_processors(2, monkeypatch)
    has_begun, has_ended = Event(), Event()

    def work(number: int) -> None:
        if number == 0:
            assert has_begun.wait(LIMIT_S)
            raise ValueError(number)
        has_begun.set()
        time.sleep(0.5)  # still at work when the other one has failed
        has_ended.set()

    with pytest.raises(ValueError, match=r"^0$"):
        at_once(work, range(2))
    assert has_ended.is_set()


def test_a_system_that_does_not_know_how_many_processors_it_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(os, "sched_getaffinity")
    monkeypatch.setattr(os, "cpu_count", lambda: None)
    assert at_once(str, range(2)) == ["0", "1"]


def test_a_program_that_cannot_start_ends_all(
    mark: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    has_processors(2, monkeypatch)
    begun = []

    def ask(program: str) -> int:
        begun.append(program)
        # The mark is `$0` of a shell that stays until `sleep` has ended.
        command = Command((program, "-c", "sleep 0.1; :", mark), tmp_path)
        return ask_bytes(command).returncode

    with pytest.raises(ToolError) as error:
        at_once(ask, ["/none/program", *["sh"] * 200])
    assert str(error.value).startswith("cannot start /none/program: No such file")
    assert len(begun) < 200
    assert marked(mark) == []


def test_a_program_without_an_answer_leaves_the_others_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    has_processors(3, monkeypatch)

    def ask(script: str) -> bytes | None:
        limit = 1 if "sleep" in script else LIMIT_S
        command = Command(("sh", "-c", script), tmp_path)
        try:
            return ask_bytes(command, limit=limit).stdout
        except NoAnswerError:
            return None

    answers = at_once(ask, ["echo a", "sleep 60", "echo b", "echo c"])
    assert answers == [b"a\n", None, b"b\n", b"c\n"]


def from_outside(tool: subprocess.Popen[str], _folder: Path) -> None:
    tool.terminate()


def from_a_thread(_tool: subprocess.Popen[str], folder: Path) -> None:
    time.sleep(0.5)  # until the main thread has looked several times
    (folder / "stop").touch()


@pytest.mark.parametrize("stop", [from_outside, from_a_thread])
def test_a_request_to_stop_ends_all(
    stop: Callable[[subprocess.Popen[str], Path], None], mark: str, tmp_path: Path
) -> None:
    """Also when the signal does not wake the main thread, which waits for the others."""
    with started(sys.executable, "-c", MANY_QUESTIONS, mark, cwd=tmp_path) as tool:
        wait_until(lambda: len(list(tmp_path.glob("ready*"))) == 8)
        begin = time.monotonic()
        stop(tool, tmp_path)
        out, err = tool.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert time.monotonic() - begin < 20  # each program would sleep for a minute
    assert (tool.returncode, out, err) == (
        1,
        "",
        "devflow4qt: stopped by SIGTERM\n",
    )
    assert len(list(tmp_path.glob("ready*"))) == 8  # and no other one has begun


# --- Reading


def test_reading_files(tmp_path: Path) -> None:
    """A file that cannot be read does not keep the others from it."""
    files = {name: tmp_path / name for name in ("a.cpp", "b.cpp")}
    files["a.cpp"].write_bytes(b"int a;\r\n\xff")
    files["b.cpp"].touch(0o751)
    gone, link = tmp_path / "gone.cpp", tmp_path / "link.cpp"
    link.symlink_to("a.cpp")
    originals, refusals = read_all([files["a.cpp"], gone, link, files["b.cpp"]])
    assert originals == [
        Original(files["a.cpp"], b"int a;\r\n\xff", files["a.cpp"].stat()),
        Original(files["b.cpp"], b"", files["b.cpp"].stat()),
    ]
    assert refusals == [
        Refusal(gone, "No such file or directory"),
        Refusal(link, "Too many levels of symbolic links"),
    ]


@not_as_root
def test_reading_a_file_without_the_right_to_it(tmp_path: Path) -> None:
    closed = tmp_path / "closed.cpp"
    closed.touch(0)
    assert read_all([closed]) == ([], [Refusal(closed, "Permission denied")])


# --- Settings


@pytest.mark.parametrize("name", ["src", "a\nb"])
def test_wrong_settings(name: str, tmp_path: Path) -> None:
    settings = tmp_path / name / ".clang-format"
    program = Program("clang-format", "23.1.8", Path("/x"), "devflow4qt")
    error = wrong_settings(settings, program)
    shown = str(settings) if name == "src" else repr(str(settings))
    assert error.status == Status.WRONG
    assert str(error) == (
        f"clang-format 23.1.8 does not accept {shown}; correct what is reported above, "
        "or choose another version: name clang-format in the group dev of "
        "pyproject.toml, and run uv lock"
    )

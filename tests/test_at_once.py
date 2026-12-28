"""`at_once()`: how many run at the same time, and what the caller hears meanwhile."""

import sys
import time
from pathlib import Path
from threading import Barrier, Event, Lock, current_thread, main_thread
from typing import Final

import pytest

from devflow4qt.at_once import at_once
from devflow4qt.output import ToolError
from devflow4qt.process import Command, ask_bytes
from tests.processes import LIMIT_S, marked, started, unique_mark, wait_until

LOOK_S: Final = 0.1  # how often `waiting` is called
# The tool with a command that asks forty programs, twelve at a time. The first one ends
# at once, and each other one writes a file and then sleeps.
MANY_QUESTIONS: Final = """
import sys
from pathlib import Path

from devflow4qt import cli
from devflow4qt.at_once import at_once
from devflow4qt.process import Command, ask_bytes

SCRIPT = 'echo >"ready$1"; exec sleep "$0"'


def ask_many(arguments, project, output):
    def ask(number):
        words = ("sh", "-c", SCRIPT, sys.argv[1], str(number)) if number else ("true",)
        ask_bytes(Command(words, Path.cwd()))

    def done(number, _):
        output.notice(f"done {number}")

    at_once(ask, range(40), jobs=12, each=done, waiting=lambda count: None)
    return "went on"


cli.COMMANDS = {"format": ask_many}
cli.find_project = lambda start, named: start
raise SystemExit(cli.main(["format"]))
"""


def has_processors(count: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """Let the tool have as many processors as the test needs."""
    monkeypatch.setattr("devflow4qt.at_once.processors", lambda: count)


# --- How many at the same time


@pytest.mark.parametrize(
    ("processors", "jobs"), [(2, 12), (16, 3), (4, 1)], ids=["more", "fewer", "one"]
)
def test_the_jobs_say_how_many_run_at_the_same_time(
    processors: int, jobs: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not the processors, and also more than eight."""
    has_processors(processors, monkeypatch)
    together, lock, running = Barrier(jobs), Lock(), set[int]()
    seen = []

    def work(number: int) -> None:
        with lock:
            running.add(number)
            seen.append(len(running))
        together.wait(LIMIT_S)  # goes on only when `jobs` have come here
        time.sleep(0.2)  # stay, so that one more than `jobs` would be seen
        with lock:
            running.remove(number)

    at_once(work, range(2 * jobs), jobs=jobs)
    assert max(seen) == jobs


# --- Each result, in the order of the items


def test_each_gets_the_results_in_the_order_of_the_items() -> None:
    """Each as soon as all before it are there, and in the main thread."""
    is_second_done, are_first_two_passed = Event(), Event()
    passed = []

    def work(number: int) -> int:
        if number == 0:
            assert is_second_done.wait(LIMIT_S)
        elif number == 1:
            is_second_done.set()
        elif number == 2:
            assert are_first_two_passed.wait(LIMIT_S)
        return 10 * number

    def each(number: int, result: int) -> None:
        passed.append((number, result, current_thread() is main_thread()))
        if number == 1:
            are_first_two_passed.set()

    assert at_once(work, range(4), jobs=4, each=each) == [0, 10, 20, 30]
    assert passed == [(0, 0, True), (1, 10, True), (2, 20, True), (3, 30, True)]


def test_each_gets_the_results_before_the_first_error() -> None:
    passed: list[int] = []

    def work(number: int) -> None:
        if number == 2:
            raise ValueError(number)

    with pytest.raises(ValueError, match=r"^2$"):
        at_once(work, range(4), each=lambda number, _: passed.append(number))
    assert passed == [0, 1]


# --- While it waits


def test_waiting_counts_what_is_done_behind_a_slow_first_item() -> None:
    are_the_others_counted = Event()
    passed: list[int] = []
    seen = []

    def work(number: int) -> None:
        if number == 0:
            assert are_the_others_counted.wait(LIMIT_S)

    def waiting(done: int) -> None:
        seen.append((done, list(passed), current_thread() is main_thread()))
        if done == 9:
            are_the_others_counted.set()

    def each(number: int, _: None) -> None:
        passed.append(number)

    at_once(work, range(10), jobs=2, each=each, waiting=waiting)
    assert (9, [], True) in seen
    assert passed == list(range(10))


def test_waiting_is_called_at_its_pace_also_when_items_end_quickly() -> None:
    counts: list[int] = []

    def work(_: int) -> None:
        if len(counts) < 4:
            time.sleep(0.02)

    begin = time.monotonic()
    # Far more than are done until the fourth call.
    at_once(work, range(2000), jobs=1, waiting=counts.append)
    elapsed = time.monotonic() - begin
    assert 4 <= len(counts) <= elapsed / LOOK_S + 1
    assert counts == sorted(counts)


# --- An end before all are done


def test_an_error_of_each_ends_all(monkeypatch: pytest.MonkeyPatch) -> None:
    has_processors(2, monkeypatch)
    is_second_at_work, has_second_ended = Event(), Event()
    begun = []

    def work(number: int) -> None:
        begun.append(number)
        if number == 0:
            assert is_second_at_work.wait(LIMIT_S)
        elif number == 1:
            is_second_at_work.set()
            time.sleep(0.5)  # still at work when `each` raises
            has_second_ended.set()
        else:
            time.sleep(0.2)

    def each(number: int, _: None) -> None:
        raise KeyError(number)

    with pytest.raises(KeyError):
        at_once(work, range(20), jobs=2, each=each)
    assert has_second_ended.is_set()
    assert len(begun) < 20


def test_an_error_of_waiting_ends_all() -> None:
    is_called = Event()
    begun, ended = [], []

    def work(number: int) -> None:
        begun.append(number)
        assert is_called.wait(LIMIT_S)
        time.sleep(0.2)  # still at work when `waiting` raises
        ended.append(number)

    def waiting(done: int) -> None:
        is_called.set()
        raise KeyError(done)

    with pytest.raises(KeyError, match=r"^0$"):
        at_once(work, range(200), jobs=1, waiting=waiting)
    assert begun == ended  # also the one that was running
    assert len(begun) < 200


def test_an_error_of_work_ends_all_with_more_jobs_than_processors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    has_processors(2, monkeypatch)
    begun = []
    with unique_mark() as mark:

        def ask(program: str) -> None:
            begun.append(program)
            # The mark is `$0` of a shell that stays until `sleep` has ended.
            ask_bytes(Command((program, "-c", "sleep 0.1; :", mark), tmp_path))

        with pytest.raises(ToolError, match=r"^cannot start /none/program: "):
            at_once(ask, ["/none/program", *["sh"] * 200], jobs=12)
        assert len(begun) < 200
        assert marked(mark) == []


@pytest.mark.parametrize("place", ["work", "each", "waiting"])
def test_an_error_stops_the_programs_that_are_running(
    place: str, tmp_path: Path
) -> None:
    """Nobody waits for their answers any more, and each would take a minute."""

    def begun() -> int:
        return len(list(tmp_path.glob("ready*")))

    def fail_at(where: str) -> None:
        if where == place:
            wait_until(lambda: begun() == 2)
            raise KeyError(where)

    with unique_mark() as mark:

        def work(number: int) -> None:
            if number == 0:
                fail_at("work")
                return
            words = ("sh", "-c", 'echo > "ready$1"; sleep "$0"; :', mark, str(number))
            ask_bytes(Command(words, tmp_path))

        begin = time.monotonic()
        with pytest.raises(KeyError, match=place):
            at_once(
                work,
                range(20),
                jobs=3 if place == "work" else 2,
                each=lambda *_: fail_at("each"),
                waiting=lambda _: fail_at("waiting"),
            )
        assert time.monotonic() - begin < 20
        assert marked(mark) == []
    # A thread that has failed takes one more item before anybody hears of it.
    assert begun() <= 3


def test_a_request_to_stop_ends_all_with_twelve_jobs(tmp_path: Path) -> None:
    with (
        unique_mark() as mark,
        started(sys.executable, "-c", MANY_QUESTIONS, mark, cwd=tmp_path) as tool,
    ):
        wait_until(lambda: len(list(tmp_path.glob("ready*"))) == 12)
        begin = time.monotonic()
        tool.terminate()
        out, err = tool.communicate(timeout=LIMIT_S)
        assert marked(mark) == []
    assert time.monotonic() - begin < 20  # each program would sleep for a minute
    assert (tool.returncode, out, err) == (
        1,
        "",
        "devflow4qt: notice: done 0\ndevflow4qt: stopped by SIGTERM\n",
    )
    assert len(list(tmp_path.glob("ready*"))) == 12  # and no other one has begun

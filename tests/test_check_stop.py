"""A request to stop the full check also stops the step that it is running.

The check runs as a process of its own, with one program of the test in place of every
step. That program starts one more, and both have the mark of the test in their
arguments. A test signals the check only.

What no real group of processes can show, such as a request at one fixed place, is tried
in this process: a stand-in calls the handler, so that the test gets no signal.
"""

import importlib.util
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import FrameType, ModuleType
from typing import Any, Final

import pytest

from tests.processes import (
    LIMIT_S,
    marked,
    requests_heard,
    unique_mark,
    wait_until,
)
from tests.support import git

SCRIPT: Final = Path(__file__).parents[1] / "scripts/check.py"
# So long that only a repeated request can explain a quick end.
LONG_STOP_WAIT_S: Final = 3 * LIMIT_S
# So short that a test can let it pass twice.
SHORT_STOP_WAIT_S: Final = 2.0
REQUESTS: Final = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
# A step of a test that calls `_run_command`.
SLEEPER: Final = f"""\
import signal, time

signal.signal(signal.SIGINT, signal.SIG_DFL)
time.sleep({LIMIT_S})
"""
SUMMARY: Final = re.compile(r"Failed steps|All checks passed\.")

# The check of `scripts/check.py`, with the step of the test in place of each of its own.
CHECK: Final = """\
import importlib.util, sys

script, root, stop_wait, *step = sys.argv[1:]
spec = importlib.util.spec_from_file_location("check_of_a_test", script)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)
check.__file__ = f"{root}/scripts/check.py"
check.STOP_WAIT_S = float(stop_wait)
run_command = check._run_command
check._run_command = lambda args, folder: run_command(
    [sys.executable, "-S", "-c", *step], folder
)
raise SystemExit(check.main([]))
"""
# Starts a program, says that both are ready and waits for the file `go`. A stubborn
# step and its program end at no request; the step says which signals it got.
STEP: Final = """\
import os, signal, subprocess, sys, time

go, kind, mark = sys.argv[1:]
if os.path.exists(go):
    raise SystemExit
if kind == "fails":
    raise SystemExit(1)
stubborn = kind == "stubborn"
requests = (signal.SIGINT, signal.SIGTERM)
for number in requests:
    signal.signal(number, signal.SIG_IGN if stubborn else signal.SIG_DFL)
program = subprocess.Popen(["sleep", mark])
if stubborn:
    for number in requests:
        signal.signal(number, lambda got, _: os.write(1, f"got {got}\\n".encode()))
print("ready", flush=True)
while not os.path.exists(go) and program.poll() is None:
    time.sleep(0.01)
program.kill()
program.wait()
"""


class Kind(Enum):
    """What the step does."""

    PLAIN = "plain"
    STUBBORN = "stubborn"
    FAILS = "fails"


@dataclass
class Running:
    """A check that is running, and what it has written so far."""

    process: subprocess.Popen[bytes]
    folder: Path

    @property
    def out(self) -> str:
        return (self.folder / "out").read_text("utf-8")

    @property
    def err(self) -> str:
        return (self.folder / "err").read_text("utf-8")

    def wait_for(self, line: str) -> None:
        def written() -> bool:
            assert self.process.poll() is None, self.out + self.err
            return f"{line}\n" in self.out

        wait_until(written, limit_s=LIMIT_S)

    def send(self, number: signal.Signals) -> None:
        self.process.send_signal(number)

    def end(self) -> int:
        return self.process.wait(timeout=LIMIT_S)


@dataclass
class Checkout:
    """A checkout of a test, and the mark of the processes of its step."""

    folder: Path
    mark: str

    @property
    def go(self) -> Path:
        return self.folder / "go"

    @property
    def record(self) -> Path:
        return self.folder / "project/.git/full-check.json"

    @contextmanager
    def check(
        self,
        kind: Kind = Kind.PLAIN,
        *,
        stop_wait: float = LIMIT_S,
        before: tuple[str, ...] = (),
    ) -> Generator[Running]:
        """Start the check; `before` is a program that starts it, such as `env`."""
        step = (STEP, str(self.go), kind.value, self.mark)
        arguments = (str(SCRIPT), str(self.folder / "project"), str(stop_wait))
        with (
            (self.folder / "out").open("wb") as out,
            (self.folder / "err").open("wb") as err,
            requests_heard(),
        ):
            process = subprocess.Popen(
                [*before, sys.executable, "-c", CHECK, *arguments, *step],
                cwd=self.folder,
                env={**os.environ, "HOME": str(self.folder)},
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
            )
        try:
            yield Running(process, self.folder)
        finally:
            process.kill()
            process.wait()


@pytest.fixture
def checkout(tmp_path: Path) -> Generator[Checkout]:
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "--quiet")
    (root / "a.py").write_text("a = 1\n", encoding="utf-8")
    with unique_mark() as mark:
        yield Checkout(tmp_path, mark)


def status_after(number: signal.Signals) -> int:
    """Return how the check ends after a first request with this signal."""
    # An uncaught KeyboardInterrupt ends Python by SIGINT itself.
    return -number if number is signal.SIGINT else 128 + number


def assert_stopped(
    checkout: Checkout, running: Running, *first: signal.Signals
) -> None:
    """Wait for the check, whose first request was one of these signals."""
    status = running.end()
    assert marked(checkout.mark) == [], "the step has outlived the check"
    assert status in map(status_after, first), running.err
    assert not SUMMARY.search(running.out)
    if status == status_after(signal.SIGINT):
        # Ctrl-C ends as it always did: the exception has nothing to say.
        assert running.err.endswith("\nKeyboardInterrupt\n"), running.err
    else:
        assert "Traceback" not in running.err


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_request_stops_the_step(checkout: Checkout, number: signal.Signals) -> None:
    with checkout.check() as running:
        running.wait_for("ready")
        running.send(number)
        assert_stopped(checkout, running, number)
    assert not checkout.record.exists()


@pytest.mark.parametrize(
    "requests",
    [
        (signal.SIGINT, signal.SIGTERM, signal.SIGHUP),
        (signal.SIGTERM, signal.SIGHUP, signal.SIGINT),
        (signal.SIGHUP, signal.SIGINT, signal.SIGTERM),
    ],
    ids=lambda requests: "-".join(number.name for number in requests),
)
def test_repeated_requests_do_not_wait(
    checkout: Checkout, requests: tuple[signal.Signals, ...]
) -> None:
    first, second, third = requests
    with checkout.check(Kind.STUBBORN, stop_wait=LONG_STOP_WAIT_S) as running:
        running.wait_for("ready")
        running.send(first)
        running.wait_for(f"got {signal.SIGINT:d}")
        running.send(second)
        running.wait_for(f"got {signal.SIGTERM:d}")
        running.send(third)
        assert_stopped(checkout, running, first)


def test_one_request_is_enough(checkout: Checkout) -> None:
    """A step that ends at no request gets each signal for its time, then the next."""
    with checkout.check(Kind.STUBBORN, stop_wait=SHORT_STOP_WAIT_S) as running:
        running.wait_for("ready")
        began = time.monotonic()
        running.send(signal.SIGTERM)
        assert_stopped(checkout, running, signal.SIGTERM)
    assert time.monotonic() - began >= 2 * SHORT_STOP_WAIT_S
    assert f"got {signal.SIGINT:d}\ngot {signal.SIGTERM:d}\n" in running.out


def request() -> None:
    """Call the handler of SIGTERM as the signal would, but send no signal."""
    handler = signal.getsignal(signal.SIGTERM)
    assert callable(handler)
    handler(signal.SIGTERM, None)


@dataclass
class Group:
    """Stands in for `os.killpg` and the group of a step.

    It ends at the signal `ends_at`, or at any. A request comes as the signal `asks_at`
    is about to be sent.
    """

    alive: bool
    ends_at: int | None = None
    asks_at: int | None = None
    sent: list[int] = field(default_factory=list)

    def __call__(self, group: int, number: int) -> None:
        if number == self.asks_at:
            request()
        if number:
            self.sent.append(number)
        if not self.alive:
            raise ProcessLookupError
        if number and self.ends_at in (None, number):
            self.alive = False


@dataclass
class Clock:
    """Stands in for `time` in the script: each look at it is one second later.

    A request comes with the look number `asks_at`.
    """

    asks_at: int = 0
    looks: int = 0
    slept: int = 0

    def monotonic(self) -> float:
        self.looks += 1
        if self.looks == self.asks_at:
            request()
        return float(self.looks)

    def sleep(self, seconds: float) -> None:
        self.slept += 1


def stop_after_a_request(
    script: ModuleType, process: subprocess.Popen[bytes], *, more: int = 0
) -> None:
    """Stop a step as the check does after a request, with `more` before it begins."""
    # A KeyboardInterrupt that gets out of a test would end all of pytest.
    try:
        with requests_heard(), script._requests_heard():
            try:
                request()
            except KeyboardInterrupt as stop:
                for _ in range(more):
                    request()
                script._stop(process, *stop.args)
            else:
                pytest.fail("the first request has not raised")
    except KeyboardInterrupt:
        pytest.fail("a later request has got out of the stop")


@pytest.mark.parametrize("line", [0, 1, 2, 3])
def test_a_request_while_the_first_one_is_noted(script: ModuleType, line: int) -> None:
    """Python can call the handler again between any two lines of itself."""
    lines = 0

    def look(frame: FrameType, event: str, _: object) -> Callable[..., Any] | None:
        nonlocal lines
        if frame.f_code.co_name != "note":
            return None
        if event == "line":
            lines += 1
            if lines == line + 1:
                sys.settrace(None)
                request()
        return look

    with requests_heard(), script._requests_heard():
        before = sys.gettrace()
        sys.settrace(look)
        try:
            with pytest.raises(KeyboardInterrupt) as stop:
                request()
        finally:
            sys.settrace(before)
    assert lines > line, "the handler has fewer lines"
    [asked] = stop.value.args
    assert asked[0] == signal.SIGTERM


@pytest.fixture
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_of_a_test", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def ended() -> subprocess.Popen[bytes]:
    with subprocess.Popen(["true"], start_new_session=True) as process:
        process.wait()
    return process


@pytest.mark.parametrize("alive", [True, False], ids=["ends", "has-ended"])
def test_a_group_that_is_gone_gets_no_further_signal(
    script: ModuleType,
    ended: subprocess.Popen[bytes],
    monkeypatch: pytest.MonkeyPatch,
    alive: bool,
) -> None:
    group = Group(alive)
    monkeypatch.setattr(os, "killpg", group)
    script._stop(ended)
    assert group.sent == [signal.SIGINT]


def test_stopping_passes_over_no_other_error(
    script: ModuleType,
    ended: subprocess.Popen[bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(group: int, number: int) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "killpg", refuse)
    with pytest.raises(PermissionError):
        script._stop(ended)


# Each round of a stop below looks at the clock twice: for its end, and after the signal.
@pytest.mark.parametrize(
    ("asks_at_look", "asks_at_signal"),
    [(1, None), (0, signal.SIGINT), (3, None), (0, signal.SIGKILL)],
    ids=["before-the-first", "as-the-first-is-sent", "between-two", "as-the-last"],
)
def test_a_request_at_any_place_of_the_stop_leaves_out_no_signal(
    script: ModuleType,
    ended: subprocess.Popen[bytes],
    monkeypatch: pytest.MonkeyPatch,
    asks_at_look: int,
    asks_at_signal: int | None,
) -> None:
    group = Group(alive=True, ends_at=signal.SIGKILL, asks_at=asks_at_signal)
    monkeypatch.setattr(os, "killpg", group)
    monkeypatch.setattr(script, "time", Clock(asks_at_look))
    monkeypatch.setattr(script, "STOP_WAIT_S", 0.5)
    stop_after_a_request(script, ended)
    assert group.sent == [signal.SIGINT, signal.SIGTERM, signal.SIGKILL]


def test_requests_before_a_round_do_not_shorten_it(
    script: ModuleType,
    ended: subprocess.Popen[bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock()
    monkeypatch.setattr(os, "killpg", Group(alive=True, ends_at=signal.SIGKILL))
    monkeypatch.setattr(script, "time", clock)
    monkeypatch.setattr(script, "STOP_WAIT_S", 2.5)
    stop_after_a_request(script, ended, more=3)
    # Two rounds of 4 looks each; the step ends at the signal of the third.
    assert clock.looks == 2 * 4 + 1


def test_a_request_shortens_its_own_round_only(
    script: ModuleType,
    ended: subprocess.Popen[bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock()
    group = Group(alive=True, ends_at=signal.SIGKILL, asks_at=signal.SIGINT)
    monkeypatch.setattr(os, "killpg", group)
    monkeypatch.setattr(script, "time", clock)
    monkeypatch.setattr(script, "STOP_WAIT_S", 2.5)
    stop_after_a_request(script, ended)
    # The first round ends at once; the second one has its whole time, two pauses.
    assert clock.slept == 2


@pytest.fixture
def mark() -> Generator[str]:
    with unique_mark() as number:
        yield number


def test_a_request_while_the_time_limit_is_handled_stops_the_step(
    script: ModuleType,
    mark: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    sent: list[int] = []
    killpg = os.killpg

    def ask_first(group: int, number: int) -> None:
        sent.append(number)
        if sent == [signal.SIGKILL]:
            request()
        killpg(group, number)

    monkeypatch.setattr(os, "killpg", ask_first)
    monkeypatch.setattr(script, "COMMAND_TIMEOUT_S", 0.1)
    with requests_heard(), script._requests_heard(), pytest.raises(KeyboardInterrupt):
        script._run_command([sys.executable, "-S", "-c", SLEEPER, mark], tmp_path)
    assert signal.SIGINT in sent, "the step was not stopped"
    assert marked(mark) == []


def test_a_step_past_its_time_limit_is_waited_for(
    script: ModuleType,
    mark: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    groups: list[int] = []
    killpg = os.killpg

    def note_group(group: int, number: int) -> None:
        groups.append(group)
        killpg(group, number)

    monkeypatch.setattr(os, "killpg", note_group)
    monkeypatch.setattr(script, "COMMAND_TIMEOUT_S", 0.1)
    with pytest.raises(subprocess.TimeoutExpired) as failed:
        script._run_command([sys.executable, "-S", "-c", SLEEPER, mark], tmp_path)
    # The traceback keeps the `Popen` of the step, so nothing else has waited for it.
    assert failed.traceback
    [group] = groups
    assert not Path(f"/proc/{group}").exists(), "nobody has waited for the step"


def test_a_step_that_survives_sigkill_is_not_waited_for(
    script: ModuleType,
    mark: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    steps: list[subprocess.Popen[bytes]] = []
    popen = subprocess.Popen

    def keep(
        args: list[str], cwd: Path, env: dict[str, str], start_new_session: bool
    ) -> subprocess.Popen[bytes]:
        steps.append(popen(args, cwd=cwd, env=env, start_new_session=start_new_session))
        return steps[-1]

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", keep)
        patch.setattr(os, "killpg", lambda group, number: None)
        patch.setattr(script, "COMMAND_TIMEOUT_S", 0.1)
        patch.setattr(script, "STOP_WAIT_S", 0.1)
        try:
            with pytest.raises(subprocess.TimeoutExpired):
                script._run_command(
                    [sys.executable, "-S", "-c", SLEEPER, mark], tmp_path
                )
            assert marked(mark), "the check has waited for the step to end"
        finally:
            for step in steps:
                step.kill()
                step.wait()


@pytest.mark.parametrize("stopped", [False, True], ids=["passed", "stopped"])
def test_a_request_while_the_handlers_are_put_back(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, stopped: bool
) -> None:
    set_handler = signal.signal
    with requests_heard():
        before = [signal.getsignal(number) for number in REQUESTS]
        try:
            with script._requests_heard():
                note = signal.getsignal(signal.SIGTERM)
                assert callable(note)

                def ask_and_set(number: int, handler: signal.Handlers) -> None:
                    note(signal.SIGTERM, None)
                    set_handler(number, handler)

                if stopped:
                    with pytest.raises(KeyboardInterrupt):
                        request()
                monkeypatch.setattr(signal, "signal", ask_and_set)
            assert [signal.getsignal(number) for number in REQUESTS] == before
        except KeyboardInterrupt:
            pytest.fail("a request has got out while the handlers were put back")
        finally:
            monkeypatch.undo()
            for number, handler in zip(REQUESTS, before, strict=True):
                set_handler(number, handler)


# Any of them can be the first that Python handles: it looks for the next signal before
# the first line of a handler (tried: once in 3000 times).
@pytest.mark.parametrize(
    "burst",
    [
        (signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGHUP),
        (signal.SIGINT, signal.SIGTERM, signal.SIGINT, signal.SIGTERM),
    ],
    ids=["hup-first", "ctrl-c-first"],
)
def test_several_requests_at_once(
    checkout: Checkout, burst: tuple[signal.Signals, ...]
) -> None:
    with checkout.check(Kind.STUBBORN, stop_wait=SHORT_STOP_WAIT_S) as running:
        running.wait_for("ready")
        for number in burst:
            running.send(number)
        assert_stopped(checkout, running, *burst)


@pytest.mark.parametrize("name", ["INT", "TERM", "HUP"])
def test_an_ignored_signal_stays_ignored(checkout: Checkout, name: str) -> None:
    """So it is under `nohup`, and for a job that a script has put in the background."""
    with checkout.check(before=("env", f"--ignore-signal={name}")) as running:
        running.wait_for("ready")
        running.send(signal.Signals[f"SIG{name}"])
        checkout.go.touch()
        assert running.end() == 0, running.err
    assert running.out.endswith("All checks passed.\n")
    assert running.err == ""


def test_a_stopped_check_leaves_the_record(checkout: Checkout) -> None:
    checkout.go.touch()
    with checkout.check() as running:
        assert running.end() == 0, running.err
    before = checkout.record.read_bytes()
    checkout.go.unlink()
    with checkout.check() as running:
        running.wait_for("ready")
        running.send(signal.SIGTERM)
        assert_stopped(checkout, running, signal.SIGTERM)
    assert checkout.record.read_bytes() == before
    assert running.err == ""


def test_a_failed_step_is_seen_when_sigchld_is_ignored(checkout: Checkout) -> None:
    """Python gets no status of a child then, and takes 0 for one that has failed."""
    with checkout.check(Kind.FAILS, before=("env", "--ignore-signal=CHLD")) as running:
        assert running.end() == 1, running.out + running.err
    assert running.out.endswith("Failed steps: sync\n")
    assert not checkout.record.exists()

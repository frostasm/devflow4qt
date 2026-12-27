"""A request to stop the full check also stops the step that it is running.

The check runs as a process of its own, with one program of the test in place of every
step. That program starts one more, and both have the mark of the test in their
arguments. A test signals the check only.

What no real group of processes can show is tried on the function that stops a step, with
a stand-in for `os.killpg`, so that no signal is sent.
"""

import importlib.util
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

from tests.processes import marked, requests_heard, unique_mark, wait_until
from tests.support import git

SCRIPT: Final = Path(__file__).parents[1] / "scripts/check.py"
# Only a test that fails waits so long.
SOON_S: Final = 20.0
# So long that only a repeated request can explain a quick end.
LONG_STOP_WAIT_S: Final = 60.0
# So short that a test can let it pass twice.
SHORT_STOP_WAIT_S: Final = 0.5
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
stubborn = kind == "stubborn"
requests = (signal.SIGINT, signal.SIGTERM)
for number in requests:
    signal.signal(number, signal.SIG_IGN if stubborn else signal.SIG_DFL)
program = subprocess.Popen(["sleep", mark])
if stubborn:
    for number in requests:
        signal.signal(number, lambda got, _: os.write(1, f"got {got}\\n".encode()))
print("ready", flush=True)
while not os.path.exists(go):
    time.sleep(0.01)
program.kill()
program.wait()
"""


class Kind(Enum):
    """How the step takes a request to stop."""

    PLAIN = "plain"
    STUBBORN = "stubborn"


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

        wait_until(written, limit_s=SOON_S)

    def send(self, number: signal.Signals) -> None:
        self.process.send_signal(number)

    def end(self) -> int:
        return self.process.wait(timeout=SOON_S)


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
        stop_wait: float = SOON_S,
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


def assert_stopped(checkout: Checkout, running: Running, first: signal.Signals) -> None:
    status = running.end()
    assert marked(checkout.mark) == [], "the step has outlived the check"
    assert status == status_after(first), running.err
    assert not SUMMARY.search(running.out)
    if first is not signal.SIGINT:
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


@dataclass
class Group:
    """Stands in for `os.killpg` and the group of a step, which ends at a signal."""

    alive: bool
    sent: list[int] = field(default_factory=list)

    def __call__(self, group: int, number: int) -> None:
        if number:
            self.sent.append(number)
        if not self.alive:
            raise ProcessLookupError
        if number:
            self.alive = False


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


@pytest.mark.parametrize("name", ["INT", "HUP"])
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

"""Processes that a test starts: each has a mark in its arguments, and none is left."""

import os
import signal
import subprocess
import time
from collections.abc import Callable, Collection, Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

from devflow4qt.output import limit_writing

LIMIT_S = 60.0  # only a test that fails waits so long, or one on a busy computer
REQUESTS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


@contextmanager
def unique_mark() -> Generator[str]:
    """Give a number of seconds for `sleep` that nobody else uses.

    At the end no process with it may be running. One that is left is ended here, so that
    a test that fails leaves nothing behind either.
    """
    mark = f"60.{uuid4().int}"
    try:
        yield mark
    finally:
        left = marked(mark)
        for pid in left:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        assert left == [], "processes of this test were still running"


def marked(mark: str) -> list[int]:
    """Return the running processes that have the mark in their arguments."""
    found = []
    for folder in Path("/proc").iterdir():
        if folder.name.isdecimal():
            with suppress(OSError):  # ended meanwhile
                if mark.encode() in (folder / "cmdline").read_bytes():
                    found.append(int(folder.name))
    return found


def wait_until(
    condition: Callable[[], bool], *, pause_s: float = 0.01, limit_s: float = LIMIT_S
) -> None:
    """Wait until something has happened, and fail when it takes too long."""
    deadline = time.monotonic() + limit_s
    while not condition():
        assert time.monotonic() < deadline, "it has not happened"
        time.sleep(pause_s)


@contextmanager
def requests_restored() -> Generator[None]:
    """Let no stop of an earlier test count, nor one of this test for later ones.

    It leaves the requests ignored, also for each new program, and writing limited.
    """
    before = {number: signal.getsignal(number) for number in REQUESTS}
    try:
        with requests_heard():
            yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
        limit_writing(limited=False)


@contextmanager
def requests_heard() -> Generator[None]:
    """Let no request to stop be ignored, as the caller of the tests can have it.

    So does `nohup` with SIGHUP, and a shell with SIGINT for a job in the background. A
    program inherits it.
    """
    ignored = [n for n in REQUESTS if signal.getsignal(n) is signal.SIG_IGN]
    for number in ignored:
        signal.signal(number, signal.SIG_DFL)
    try:
        yield
    finally:
        for number in ignored:
            signal.signal(number, signal.SIG_IGN)


@contextmanager
def started(
    *arguments: str,
    cwd: Path,
    own_session: bool = False,
    pass_fds: Collection[int] = (),
    stdin: int = subprocess.DEVNULL,
) -> Generator[subprocess.Popen[str]]:
    """Start a program and wait for its end; a test that fails kills it."""
    with requests_heard():
        process = subprocess.Popen(
            arguments,
            cwd=cwd,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            start_new_session=own_session,
            pass_fds=pass_fds,
        )
    with process:
        try:
            yield process
        except BaseException:
            process.kill()
            raise

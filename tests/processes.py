"""Processes that a test starts: each has a mark in its arguments, and none is left."""

import os
import select
import signal
import subprocess
import time
from collections.abc import Callable, Collection, Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO, NamedTuple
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


class Process(NamedTuple):
    """A process as `/proc` shows it."""

    name: str
    parent: int
    state: str
    start: str  # tells it from a later one with the same number


def all_processes() -> dict[int, Process]:
    found = {}
    for folder in Path("/proc").iterdir():
        if folder.name.isdecimal():
            with suppress(OSError):  # ended meanwhile
                stat = (folder / "stat").read_text("utf-8", errors="replace")
                head, _, tail = stat.rpartition(")")
                fields = tail.split()
                found[int(folder.name)] = Process(
                    head.partition("(")[2], int(fields[1]), fields[0], fields[19]
                )
    return found


class Below:
    """Every process below one, as far as a look has seen them."""

    def __init__(self, top: int) -> None:
        self.top = top
        self.seen: dict[int, Process] = {}

    def look(self) -> dict[int, Process]:
        """Return the processes that are below the top one now, and remember them."""
        processes = all_processes()
        found: dict[int, Process] = {}
        parents = {self.top}
        while parents:
            children = {
                number: process
                for number, process in processes.items()
                if process.parent in parents
            }
            found |= children
            parents = set(children)
        self.seen |= found
        return found

    def running(self) -> dict[int, str]:
        """Return the number and name of those seen that have not ended."""
        processes = all_processes()
        return {
            number: seen.name
            for number, seen in self.seen.items()
            if (now := processes.get(number)) is not None
            and now.start == seen.start
            and now.state != "Z"
        }


def read_until(pipe: IO[str] | IO[bytes], text: bytes) -> bytes:
    """Return what comes through a pipe up to a text and perhaps some of what follows.

    It fails when the text takes too long, or when the other end is closed before.
    """
    found = b""
    deadline = time.monotonic() + LIMIT_S
    while text not in found:
        left = max(0, deadline - time.monotonic())
        assert select.select([pipe], [], [], left)[0], f"{text!r} is not in {found!r}"
        given = os.read(pipe.fileno(), 65536)
        assert given, f"nothing comes any more, and {text!r} is not in {found!r}"
        found += given
    return found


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

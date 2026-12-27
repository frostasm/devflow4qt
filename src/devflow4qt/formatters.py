"""What the formatters of `format` have in common."""

import os
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Final, NamedTuple, Protocol

from devflow4qt.output import Status, ToolError, shown
from devflow4qt.process import stop_if_asked
from devflow4qt.programs import Program
from devflow4qt.replacing import Original, read
from devflow4qt.sources import Group, LeftOut, Selection

_MOST_AT_ONCE: Final = 8
_NEXT_LOOK: Final = 0.1  # seconds


class Change(NamedTuple):
    """A file that its formatter would change: the new content is never the old one."""

    original: Original
    content: bytes


class Refusal(NamedTuple):
    """A file that cannot be formatted.

    Attributes:
        path: Its absolute path.
        message: What the formatter says, or the system for a file that cannot be read.
        line: A command that shows the message again and changes nothing; empty when no
            command does it.
    """

    path: Path
    message: str
    line: str = ""


class Result(NamedTuple):
    """What a formatter has found out about its files.

    Attributes:
        looked_at: The number of its files, also those that stay as they are and those
            that cannot be formatted, but not those in `left_out`.
        changes: The files that it would change.
        refusals: The files that cannot be formatted.
        left_out: The files that its settings leave out, which only formatting has shown.
        notices: What the user should know besides, each for a line of its own.
    """

    looked_at: int
    changes: tuple[Change, ...] = ()
    refusals: tuple[Refusal, ...] = ()
    left_out: tuple[LeftOut, ...] = ()
    notices: tuple[str, ...] = ()


class Formatter(Protocol):
    """A program that formats files of some languages; it gets only groups of these."""

    def check(self, groups: Sequence[Group]) -> Selection:
        """Look at the settings before any file is formatted.

        Args:
            groups: Those of a run that have a language of this formatter.

        Returns:
            The groups that the settings let through, and what they leave out.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: With `Status.WRONG` for settings that the formatter cannot read or
                that have a key which it does not know, below its printed message; or the
                formatter cannot be started.
        """
        ...

    def format(self, groups: Sequence[Group]) -> Result:
        """Format files; write nothing in the project, and print nothing.

        Args:
            groups: Those that `check()` has returned.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: The formatter cannot be started, or its temporary files cannot be
                written.
        """
        ...


def at_once[T, R](work: Callable[[T], R], items: Sequence[T]) -> list[R]:
    """Call a function for each item, several at the same time.

    They run in threads: as many as the tool has processors, at most eight.

    Args:
        work: Only asks programs, with `ask()` or `ask_bytes()` and without a lock, and
            returns a value. It prints nothing and starts nothing else, because writing
            and a keeper work only in the main thread.
        items: What it gets, one after the other.

    Returns:
        The results in the order of the items.

    Raises:
        Stopped: A signal has asked the tool to stop, and no program is left.
        Exception: What `work` has raised for the first item with an error. Those that
            wait then never begin, and nothing is running any more.
    """
    pool = ThreadPoolExecutor(min(_processors(), _MOST_AT_ONCE))
    try:
        futures = [pool.submit(work, item) for item in items]
        return [_result_of(future) for future in futures]
    finally:
        pool.shutdown(cancel_futures=True)


def _processors() -> int:
    """Return how many processors the tool may use, which can be fewer than there are."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1  # macOS


def _result_of[R](future: Future[R]) -> R:
    """Wait for a thread, and return or raise what it has come to.

    A signal that comes just before the wait, or to another thread, does not interrupt it,
    and is noted only afterwards. So there is a look from time to time.
    """
    while wait((future,), _NEXT_LOOK).not_done:
        pass
    return future.result()


def read_all(paths: Iterable[Path]) -> tuple[list[Original], list[Refusal]]:
    """Read files, and tell for each one that cannot be read what the system says.

    Raises:
        Stopped: A signal has asked the tool to stop.
    """
    originals, refusals = [], []
    for path in paths:
        stop_if_asked()
        try:
            originals.append(read(path))
        except OSError as error:
            refusals.append(Refusal(path, str(error.strerror)))
    return originals, refusals


def no_room(folder: Path, reason: str) -> ToolError:
    """Return the end of a run that cannot write or read a temporary file.

    Args:
        folder: Where it stands.
        reason: What the system says.
    """
    return ToolError(
        f"cannot write into the temporary folder {shown(folder)}: {reason}; make room "
        "there, or set TMPDIR to another folder"
    )


def wrong_settings(settings: Path, program: Program) -> ToolError:
    """Return the end of a run whose settings a formatter does not accept.

    Args:
        settings: The settings file. The message of the formatter stands above.
        program: The formatter.
    """
    name = program.name
    return ToolError(
        f"{name} {program.version} does not accept {shown(settings)}; correct what is "
        f"reported above, or choose another version: name {name} in the group dev of "
        "pyproject.toml, and run uv lock",
        Status.WRONG,
    )

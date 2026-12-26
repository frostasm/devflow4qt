"""What the tool writes itself, and how a command ends early."""

import errno
import os
import signal
import sys
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from signal import Signals
from typing import Final, TextIO

COMMAND: Final = "devflow4qt"
_MARK: Final = f"{COMMAND}: "


class Status(IntEnum):
    """Exit status of the tool (adr-0002)."""

    DONE = 0
    FAILED = 1
    WRONG = 2  # arguments or settings
    MISSING = 3


class ToolError(Exception):
    """An expected failure that ends the command."""

    def __init__(self, message: str, status: Status = Status.FAILED) -> None:
        """Say what is wrong and what helps.

        Args:
            message: The last line of the run, without its mark.
            status: The exit status of the tool.
        """
        super().__init__(message)
        self.status = status


class Stopped(BaseException):
    """A signal asked the tool to stop; no `except Exception` catches it."""

    def __init__(self, signal: Signals) -> None:
        """Keep the signal that stopped the tool."""
        super().__init__(signal)
        self.signal = signal


@dataclass(frozen=True)
class Output:
    """The standard streams as a run uses them.

    Attributes:
        verbose: Whether details are shown.
        dry_run: Whether the command lines are what the user has asked for.
    """

    verbose: bool = False
    dry_run: bool = False

    @property
    def short(self) -> bool:
        """Whether programs should print little: nobody watches and no details."""
        return not self.verbose and not sys.stdout.isatty()

    def command(self, line: str) -> None:
        """Print a command line without a mark, so that it can be pasted."""
        _write(sys.stdout if self.dry_run else sys.stderr, f"{line}\n")

    def failure(self, line: str, text: str) -> None:
        """Show a question to a program that has failed.

        It goes to standard error also in a dry run, which keeps standard output for the
        lines of a real run.

        Args:
            line: A command line that shows the same failure.
            text: The error output of the program.
        """
        _write(sys.stderr, "\n".join(filter(None, (line, text.rstrip()))) + "\n")

    def notice(self, text: str) -> None:
        """Tell something that the user should know."""
        self.last(f"notice: {text}")

    def detail(self, text: str) -> None:
        """Tell something that only `--verbose` shows."""
        if self.verbose:
            self.last(f"detail: {text}")

    def unknown(self, text: str) -> None:
        """Name what a dry run cannot know."""
        self.notice(f"only a real run can find out {text}")

    def last(self, text: str) -> None:
        """Print a line of the tool to standard error, such as the last one of a run."""
        _write(sys.stderr, f"{_MARK}{text}\n")


def shown(path: Path | str) -> str:
    """Return a path for a message, which has to stay one line."""
    text = str(path)
    return text if text.isprintable() else repr(text)


def unreadable(error: OSError) -> ToolError:
    """Return the end of a command that could not read a file or a folder."""
    return ToolError(
        f"cannot read {shown(error.filename)}: {error.strerror}; allow reading it",
        Status.WRONG,
    )


def flush() -> None:
    """Write out what the standard streams still hold; stop when nobody reads it."""
    for stream in (sys.stdout, sys.stderr):
        _write(stream, "")


def _write(stream: TextIO, text: str) -> None:
    try:
        stream.write(text)
        stream.flush()
    except OSError as error:
        # A closed pipe, or a terminal that is gone: stop as after a signal.
        if error.errno not in (errno.EPIPE, errno.EIO):
            raise
        _discard_output()
        raise Stopped(signal.SIGPIPE) from None


def _discard_output() -> None:
    """Lead both streams to nothing, so that Python does not complain when it ends."""
    with Path(os.devnull).open("wb") as null:
        for stream in (sys.stdout, sys.stderr):
            os.dup2(null.fileno(), stream.fileno())

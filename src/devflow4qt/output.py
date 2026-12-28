"""What the tool writes itself, and how a command ends early."""

import codecs
import errno
import os
import signal
import stat
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import IntEnum
from io import RawIOBase, TextIOWrapper
from pathlib import Path
from signal import Signals
from types import FrameType
from typing import Any, Final, TextIO, override

COMMAND: Final = "devflow4qt"
PATIENCE: Final = 1.0  # seconds
_MARK: Final = f"{COMMAND}: "
# The numbers of the standard streams; standard error is the last one.
_STDOUT: Final = 1
_STDERR: Final = 2
_KEEP_BYTES: Final = f"{COMMAND}-keep-bytes"  # an error handler of codecs


class Status(IntEnum):
    """Exit status of the tool (adr-0002)."""

    DONE = 0
    FAILED = 1
    WRONG = 2  # arguments or settings
    MISSING = 3


class ToolError(Exception):
    """An expected failure that ends the command.

    Attributes:
        status: The exit status of the tool.
        reason: The message without what helps, for a line that says this in its own way;
            empty when there is no difference.
        needs_other_arguments: Whether the same run can only fail again, because what
            helps is an argument.
    """

    def __init__(
        self,
        message: str,
        status: Status = Status.FAILED,
        *,
        reason: str = "",
        needs_other_arguments: bool = False,
    ) -> None:
        """Say what is wrong and what helps.

        Args:
            message: The last line of the run, without its mark.
            status: As the attribute.
            reason: As the attribute.
            needs_other_arguments: As the attribute.
        """
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.needs_other_arguments = needs_other_arguments


class PassingError(ToolError):
    """What stood in the way can be gone in the next run, so it tells nothing about it."""


class LostOutputError(ToolError):
    """What the tool has to say cannot be written, so nobody can trust its output."""


class Stopped(BaseException):
    """A signal asked the tool to stop; no `except Exception` catches it."""

    def __init__(self, signal: Signals, text: str = "") -> None:
        """Say what has stopped the tool.

        Args:
            signal: The signal.
            text: What the last line says besides, such as "; still running: net".
        """
        super().__init__(signal, text)
        self.signal = signal
        self.text = text


@dataclass(frozen=True)
class Output:
    """The standard streams as a run uses them.

    Attributes:
        verbose: Whether details are shown.
        dry_run: Whether the command lines are what the user has asked for.
        starts_program: Whether the command starts a program of the project, to which
            standard output belongs.
    """

    verbose: bool = False
    dry_run: bool = False
    starts_program: bool = False

    @property
    def short(self) -> bool:
        """Whether programs should print little: nobody watches and no details."""
        watched = sys.stderr if self.starts_program else sys.stdout
        return not self.verbose and not watched.isatty()

    def command(self, line: str) -> None:
        """Print a command line without a mark, so that it can be pasted."""
        write(sys.stdout if self.dry_run else sys.stderr, f"{line}\n")

    def result(self, line: str) -> None:
        """Print a line of the result to the standard output of the caller.

        It is the one that `keep_output()` has kept before. A reader who has seen enough,
        such as `head -n 1`, does not end the work of which the lines tell.
        """
        encoding = sys.stdout.encoding
        with open(
            _Kept.number, "w", encoding=encoding, errors=_KEEP_BYTES, closefd=False
        ) as kept:
            write(kept, f"{line}\n", needs_reader=False)

    def failure(self, line: str, text: str) -> None:
        """Show a question to a program that has failed.

        It goes to standard error also in a dry run, which keeps standard output for the
        lines of a real run.

        Args:
            line: A command line that shows the same failure.
            text: The error output of the program.
        """
        write(sys.stderr, "\n".join(filter(None, (line, text.rstrip()))) + "\n")

    def notice(self, text: str) -> None:
        """Tell something that the user should know."""
        self.last(f"notice: {text}")

    def detail(self, text: str) -> None:
        """Tell something that only `--verbose` shows.

        It must not hold the value of a variable of the environment, which can be a
        secret.
        """
        if self.verbose:
            self.last(f"detail: {text}")

    def unknown(self, text: str) -> None:
        """Name what a dry run cannot know."""
        self.notice(f"only a real run can find out {text}")

    def last(self, text: str) -> None:
        """Print a line of the tool to standard error, such as the last one of a run."""
        write(sys.stderr, f"{_MARK}{text}\n")


@dataclass(frozen=True)
class Once(Output):
    """The output of a run, which tells nothing twice.

    Several steps ask the same program, such as git, and get the same answer.
    """

    _told: set[str] = field(default_factory=set, init=False)

    @override
    def failure(self, line: str, text: str) -> None:
        """Show a question to a program that has failed, unless its message is known.

        The command line of the first question shows the same message. Without a message
        the line is all that there is to tell.
        """
        if self._is_new(text or line):
            super().failure(line, text)

    @override
    def notice(self, text: str) -> None:
        """Tell something that the user should know, unless it was told before."""
        if self._is_new(text):
            super().notice(text)

    def _is_new(self, text: str) -> bool:
        if text in self._told:
            return False
        self._told.add(text)
        return True


def shown(path: Path | str) -> str:
    """Return a path for a message, which has to stay one line."""
    text = str(path)
    return text if text.isprintable() else repr(text)


def listed(names: Sequence[str]) -> str:
    """Return one or more names for a message: `A`, `A and B` or `A, B and C`."""
    *others, last = names
    return f"{', '.join(others)} and {last}" if others else last


def unreadable(error: OSError) -> ToolError:
    """Return the end of a command that could not read a file or a folder."""
    return ToolError(
        f"cannot read {shown(error.filename)}: {error.strerror}; allow reading it",
        Status.WRONG,
    )


def _keep_bytes(error: Any) -> tuple[str | bytes, int]:  # noqa: ANN401 - passed on
    """Write the bytes of a path as they are, and escape a letter without an encoding."""
    try:
        return codecs.lookup_error("surrogateescape")(error)
    except UnicodeError:
        return codecs.lookup_error("backslashreplace")(error)


codecs.register_error(_KEEP_BYTES, _keep_bytes)


def open_streams() -> None:
    """Prepare the standard streams, before anything else is opened.

    Those that the caller has closed lead to nothing. Otherwise the next pipe or file gets
    the number of one, and a program takes it for its output. All of them write the bytes
    of a path as they are, also when these are no text.
    """
    while (null := os.open(os.devnull, os.O_RDWR)) <= _STDERR:
        pass
    # Python gives None for a closed one. A module can have got its number meanwhile: with
    # OpenSSL it is often /dev/urandom.
    for number, stream in enumerate((sys.stdin, sys.stdout, sys.stderr)):
        if stream is None:
            os.dup2(null, number)
    os.close(null)
    sys.stdout = _prepared(sys.stdout, _STDOUT)
    sys.stderr = _prepared(sys.stderr, _STDERR)


def _prepared(stream: TextIO | None, number: int) -> TextIO:
    """Return a standard stream to which `write()` can write everything.

    Args:
        stream: The one of Python, None when the caller has closed it.
        number: Its number.
    """
    if stream is None:
        stream = open(number, "w", encoding="utf-8", closefd=False)  # noqa: SIM115
    elif isinstance(stream, TextIOWrapper) and isinstance(stream.buffer, RawIOBase):
        # As with `python -u`. Without a buffer a write that is woken takes only a part,
        # and Python does not say so.
        number, encoding = stream.fileno(), stream.encoding
        stream = open(number, "w", encoding=encoding, closefd=False)  # noqa: SIM115
    if isinstance(stream, TextIOWrapper):
        stream.reconfigure(errors=_KEEP_BYTES)
    return stream


class _Kept:
    """The standard output of the caller, after `keep_output()`."""

    number: int


def keep_output() -> None:
    """Keep the standard output of the caller for a later program, or for the result.

    That of the tool and of the programs that it starts leads to standard error from now
    on. The tool never gets it back, so nothing of the tool gets into the data of a user,
    also when standard error cannot be written.

    Raises:
        LostOutputError: No more files can be open.
    """
    try:
        _Kept.number = os.dup(_STDOUT)
    except OSError as error:
        raise LostOutputError(
            f"cannot keep standard output: {error.strerror}; "
            "allow more of them with ulimit -n, or close other programs"
        ) from error
    os.dup2(_STDERR, _STDOUT)


@contextmanager
def output_of_caller() -> Generator[None]:
    """Give standard output its place back, for a program that takes the place of the tool.

    It has to be kept before. At the end it leads to standard error again.
    """
    os.dup2(_Kept.number, _STDOUT)
    try:
        yield
    finally:
        os.dup2(_STDERR, _STDOUT)


class _StuckError(Exception):
    """A stream has not taken a text, and the tool has to stop."""


class _Patience:
    """Whether a stream gets only `PATIENCE` for a text, or as long as it wants."""

    is_limited = False


def limit_writing(*, limited: bool) -> None:
    """Say whether the tool has to stop, so that no stream may hold it up any more.

    A pipe that nobody empties, or a terminal that is held, blocks a write for ever. A
    handler of signals can call this at any time, also in the middle of a write.
    """
    _Patience.is_limited = limited


class _Fallback:
    """Whether standard output may get what standard error cannot take."""

    is_allowed = True


def allow_fallback(*, allowed: bool) -> None:
    """Say whether standard output may tell that standard error cannot be written.

    Not for a command that starts a program or has a result, to which it belongs.
    """
    _Fallback.is_allowed = allowed


def _look(_number: int, _frame: FrameType | None) -> None:
    """Give up a write that has to end; the handler for the timer of `_watched()`."""
    if _Patience.is_limited:
        signal.setitimer(signal.ITIMER_REAL, 0)  # or it could raise once more later
        raise _StuckError


@contextmanager
def _watched() -> Generator[None]:
    """Wake a write from time to time, and end it with `_StuckError` when it has to.

    Only a timer reaches every write that blocks. `poll()` calls a terminal ready that
    does not take a whole line, and a request to stop that comes just before the system
    begins to write does not interrupt it. A write that goes on loses nothing.

    A process has only one such timer. When the caller has set it, as with `alarm()`, or
    its signal waits already, it stays as it is, and nothing watches the write: the
    deadline of the caller ends it, as without the tool. Until then, a write that nobody
    takes can hold up a request to stop.
    """
    left, _ = signal.getitimer(signal.ITIMER_REAL)
    if left or signal.SIGALRM in signal.sigpending():
        yield
        return
    handler = signal.signal(signal.SIGALRM, _look)
    # A caller can have blocked it, and then nothing would wake the write.
    mask = signal.pthread_sigmask(signal.SIG_UNBLOCK, (signal.SIGALRM,))
    signal.setitimer(signal.ITIMER_REAL, PATIENCE, PATIENCE)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        signal.signal(signal.SIGALRM, handler)


def flush() -> None:
    """Write out what the standard streams still hold, as `write()` does."""
    for stream in (sys.stdout, sys.stderr):
        write(stream, "")


def write(stream: TextIO, text: str | bytes, *, needs_reader: bool = True) -> None:
    """Write a text out at once, or bytes as they are.

    After a request to stop, a stream that does not take the text within `PATIENCE`, or
    that nobody reads any more, leads to nothing from then on.

    Args:
        stream: Has a buffer, as `open_streams()` leaves the standard ones.
        text: What to write.
        needs_reader: Whether the tool stops when nobody reads the stream any more.
            Otherwise the stream leads to nothing from then on.

    Raises:
        Stopped: Nobody reads the output any more.
        LostOutputError: It cannot be written for another reason, such as a full disk.
            From then on standard error leads to where it can still be told, or to
            nothing, see `allow_fallback()`.
    """
    try:
        with _watched():
            if isinstance(text, bytes):
                stream.buffer.write(text)
            else:
                stream.write(text)
            stream.flush()
    except _StuckError:
        _discard(stream)
    except OSError as error:
        if _has_no_reader(stream, error):
            # Ctrl-C ends `tee` too, and the last line may still reach a terminal.
            if _Patience.is_limited or not needs_reader:
                _discard(stream)
                return
            # A closed pipe, or a terminal that is gone: stop as after a signal.
            _discard(stream, sys.stdout, sys.stderr)
            raise Stopped(signal.SIGPIPE) from None
        _discard(stream)
        title = "standard output"
        if stream is sys.stderr:
            title = "standard error"
            if _Fallback.is_allowed:
                sys.stderr = sys.stdout
        raise LostOutputError(
            f"cannot write to {title}: {error.strerror}; "
            "make room, or lead it to another place"
        ) from error


def _has_no_reader(stream: TextIO, error: OSError) -> bool:
    """Whether a write has failed because of a closed pipe or a terminal that is gone.

    For a file the number of the second one means an error of the disk.
    """
    if error.errno == errno.EIO:
        return stat.S_ISCHR(os.fstat(stream.fileno()).st_mode)
    return error.errno == errno.EPIPE


def _discard(*streams: TextIO) -> None:
    """Lead streams to nothing, so that Python does not complain when it ends."""
    with Path(os.devnull).open("wb") as null:
        for stream in streams:
            os.dup2(null.fileno(), stream.fileno())

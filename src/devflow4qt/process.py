"""Commands as data, their text for a shell, their start and their end."""

import errno
import os
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from io import FileIO
from pathlib import Path
from signal import Signals
from types import FrameType
from typing import Final

from devflow4qt.keeper import REQUESTS, end_session, shell_status
from devflow4qt.output import (
    Output,
    Stopped,
    ToolError,
    flush,
    limit_writing,
    shown,
)

GRACE: Final = 30.0  # seconds
QUESTION_LIMIT: Final = 60.0  # seconds
_NEXT_LOOK: Final = 0.1  # seconds
_KEEPER: Final = Path(__file__).with_name("keeper.py")


@dataclass(frozen=True)
class Variable:
    """Stands for the value of a variable of the caller, which is empty without it."""

    name: str


type Value = tuple[str | Variable, ...]


@dataclass(frozen=True)
class Command:
    """A program with everything that its start needs.

    Attributes:
        args: The program and its arguments.
        folder: Where it starts, the folder of the project.
        changes: The variables that it gets besides those of the caller. None removes one.
        untold: Names in `changes` that `text()` must not show.
    """

    args: tuple[str, ...]
    folder: Path
    changes: Mapping[str, Value | None] = field(default_factory=dict)
    untold: tuple[str, ...] = ()

    def environment(self, caller: Mapping[str, str]) -> dict[str, str]:
        """Return the variables of the program, made from those of the caller."""
        environment = dict(caller)
        for name, value in self.changes.items():
            if value is None:
                environment.pop(name, None)
            else:
                environment[name] = "".join(
                    caller.get(part.name, "") if isinstance(part, Variable) else part
                    for part in value
                )
        return environment

    def text(self) -> str:
        """Return the command for a POSIX shell in `folder`; a variable is only named."""
        words = [shlex.quote(argument) for argument in self.args]
        removed, changed = [], []
        for name, value in self.changes.items():
            if name in self.untold:
                continue
            if value is None:
                removed += ["-u", shlex.quote(name)]
            else:
                changed.append(f"{shlex.quote(name)}={_quote(value)}")
        if removed or changed:
            # For `env`, a program with `=` in its path would be one more variable.
            start = ["sh", "-c", """'"$0" "$@"'"""] if "=" in self.args[0] else []
            words = ["env", *removed, *changed, *start, *words]
        return " ".join(words)


def _quote(value: Value) -> str:
    return "".join(
        f'"${part.name}"' if isinstance(part, Variable) else shlex.quote(part)
        for part in value
    )


class _Request:
    """The first signal that asks the tool to stop, and the pipe that passes it on.

    The handler raises nothing: an exception could hit `Popen()` when the process is there
    and nobody knows it yet.
    """

    signal: Signals | None = None
    pipe: FileIO | None = None

    def note(self, number: int, _frame: FrameType | None) -> None:
        """Keep the signal and let the running keeper stop; a handler of signals."""
        self.signal = self.signal or Signals(number)
        limit_writing(limited=True)
        if self.pipe is not None:
            self.pipe.close()

    def check(self) -> None:
        """Raise `Stopped` when there was a signal."""
        if self.signal is not None:
            raise Stopped(self.signal)


_request: Final = _Request()


@contextmanager
def stop_by_signals() -> Generator[None]:
    """Let Ctrl-C, SIGTERM and SIGHUP stop what runs inside, and then raise `Stopped`.

    A signal that was ignored before, as SIGHUP under `nohup`, stays ignored. After a stop
    they all are: the tool is about to end, and another Ctrl-C must not disturb that.
    """
    limit_writing(limited=False)
    # Ignored by the caller, it would turn every status of a program into 0.
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    handlers = {
        number: signal.signal(number, _request.note)
        for number in REQUESTS
        if signal.getsignal(number) is not signal.SIG_IGN
    }
    try:
        yield
    finally:
        for number, handler in handlers.items():
            signal.signal(number, signal.SIG_IGN if _request.signal else handler)
        stopped_by, _request.signal = _request.signal, None
        if stopped_by is not None:
            raise Stopped(stopped_by)


def stop_if_asked() -> None:
    """Raise `Stopped` when a signal has asked for it inside of `stop_by_signals()`."""
    _request.check()


def run(
    command: Command,
    output: Output,
    *,
    lock: int | None = None,
    grace: float | None = None,
    what: str = "",
) -> int:
    """Print a command and run it to its end; a dry run only prints it.

    Args:
        command: What to run. Its input is empty.
        output: Where the command is printed.
        lock: An open folder with a lock. The keeper keeps it until it has ended, also when
            the tool is killed; the program does not get it.
        grace: The seconds between the request to stop and the end by force; None is `GRACE`.
        what: What the command does, for the detail that tells its status and duration;
            empty for the name of the program.

    Returns:
        The status of the program as a shell says it, 0 in a dry run.

    Raises:
        Stopped: A signal has asked the tool to stop, and nothing is running any more.
        ToolError: The system refuses the folder, the arguments or the variables. When it
            refuses only the program, the keeper says why, and the status is 127.
    """
    _request.check()
    output.command(command.text())
    if output.dry_run:
        return 0
    flush()
    grace = GRACE if grace is None else grace
    start = time.monotonic()
    reader, writer = os.pipe()
    # The handler closes the pipe, so it has to know it before the keeper starts.
    with os.fdopen(reader), FileIO(writer, "w") as _request.pipe:
        _request.check()
        try:
            keeper = subprocess.Popen(
                [
                    *(sys.executable, "-I", "-S", _KEEPER, str(reader), str(grace)),
                    *command.args,
                ],
                cwd=command.folder,
                env=command.environment(os.environ),
                stdin=subprocess.DEVNULL,
                pass_fds=[reader] if lock is None else [reader, lock],
                start_new_session=True,
            )
        except OSError as error:
            raise _cannot_start(command, error) from error
        keeper.wait()
    if keeper.returncode < 0:  # killed itself, so it could not end the others
        end_session(keeper.pid, grace)
    _request.check()
    status, seconds = shell_status(keeper.returncode), time.monotonic() - start
    what = what or shown(Path(command.args[0]).name)
    output.detail(f"{what} ended with status {status} after {seconds:.1f} seconds")
    return status


def ask(
    command: Command, *, limit: float | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a short program that changes nothing, and return its answer.

    The user sees neither the command nor its output. It has a session of its own. When
    it takes too long or the tool has to stop, everything in this session is killed.

    Args:
        command: What to run. Its input is empty.
        limit: The seconds that the program may take; None is `QUESTION_LIMIT`.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: The program cannot start or takes too long.
    """
    _request.check()
    try:
        program = subprocess.Popen(
            command.args,
            cwd=command.folder,
            env=command.environment(os.environ),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError as error:
        raise _cannot_start(command, error) from error
    with program:
        try:
            limit = QUESTION_LIMIT if limit is None else limit
            answer = _answer_of(program, Path(command.args[0]).name, limit)
        finally:
            if program.returncode is None:
                os.kill(program.pid, signal.SIGKILL)
                end_session(program.pid, grace=0)
    _request.check()
    return subprocess.CompletedProcess(command.args, program.returncode, *answer)


def _answer_of(
    program: subprocess.Popen[str], name: str, limit: float
) -> tuple[str, str]:
    """Wait for the end of a question, and return its output and its errors."""
    deadline = time.monotonic() + limit
    while True:
        try:
            return program.communicate(timeout=_NEXT_LOOK)
        except subprocess.TimeoutExpired:
            _request.check()
            if time.monotonic() >= deadline:
                raise ToolError(
                    f"{name} gave no answer within {limit:g} seconds; try it again"
                ) from None


def _cannot_start(command: Command, error: OSError) -> ToolError:
    """Return the end of a tool whose program the system has not started."""
    what = shown(command.args[0])
    if error.errno == errno.E2BIG:
        helps = "give shorter arguments, or unset long variables of the environment"
    elif error.filename == command.folder:
        what += f" in {shown(command.folder)}"
        helps = "make sure that this folder is there and can be opened"
    else:
        helps = "make sure that this program is there and can be started"
    return ToolError(f"cannot start {what}: {error.strerror}; {helps}")

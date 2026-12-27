"""Commands as data, their text for a shell, their start and their end."""

import errno
import os
import select
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from io import BytesIO, FileIO, TextIOWrapper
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
    write,
)

GRACE: Final = 30.0  # seconds
QUESTION_LIMIT: Final = 60.0  # seconds
_NEXT_LOOK: Final = 0.1  # seconds
_WHOLE_PIPE: Final = 1 << 20  # bytes; only root can make a pipe that holds more
_KEEPER: Final = Path(__file__).with_name("keeper.py")


@dataclass(frozen=True)
class Variable:
    """Stands for the value of a variable of the caller, which is empty without it."""

    name: str


type Value = tuple[str | Variable, ...]
# Gets a line without its end, and returns whether it is printed.
type Lines = Callable[[str], bool]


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
        self.stop_keeper()

    def stop_keeper(self) -> None:
        """Let the running keeper stop."""
        if self.pipe is not None:
            self.pipe.close()

    def check(self) -> None:
        """Raise `Stopped` when there was a signal."""
        if self.signal is not None:
            raise Stopped(self.signal)

    @contextmanager
    def passed_on(self) -> Generator[int]:
        """Give the end of the pipe that a keeper reads, unless there was a signal."""
        reader, writer = os.pipe()
        # The handler closes the pipe, so it has to know it before the keeper starts.
        with os.fdopen(reader), FileIO(writer, "w") as self.pipe:
            self.check()
            yield reader


_request: Final = _Request()


@contextmanager
def stop_by_signals() -> Generator[None]:
    """Let Ctrl-C, SIGTERM and SIGHUP stop what runs inside, and then raise `Stopped`.

    A signal that was ignored before, as SIGHUP under `nohup`, stays ignored. After a stop
    they all are: the tool is about to end, and another Ctrl-C must not disturb that.
    """
    text = ""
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
    except Stopped as stopped:
        text = stopped.text
        raise
    finally:
        for number, handler in handlers.items():
            signal.signal(number, signal.SIG_IGN if _request.signal else handler)
        stopped_by, _request.signal = _request.signal, None
        if stopped_by is not None:
            raise Stopped(stopped_by, text)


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
    lines: Lines | None = None,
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
        lines: Gets each line of the standard output, and says whether it is printed; the
            bytes stay as they are. None lets the program write itself. What this function
            raises stops the program and is raised again.

    Returns:
        The status of the program as a shell says it, 0 in a dry run.

    Raises:
        Stopped: A signal has asked the tool to stop, or nobody reads the lines any more.
            Nothing is running any more.
        ToolError: The system refuses the folder, the arguments or the variables. When it
            refuses only the program, the keeper says why, and the status is 127. Or the
            lines cannot be written, and nothing is running any more.
    """
    _request.check()
    output.command(command.text())
    if output.dry_run:
        return 0
    flush()
    grace = GRACE if grace is None else grace
    start = time.monotonic()
    with _request.passed_on() as pipe:
        held = [pipe] if lock is None else [pipe, lock]
        if lines is None:
            keeper = _start_keeper(command, grace, held)
            keeper.wait()
        else:
            with _captured(command, grace, held, count=1) as (keeper, looks):
                _print_lines((data for (data,) in looks), lines)
    if keeper.returncode < 0:  # killed itself, so it could not end the others
        end_session(keeper.pid, grace)
    _request.check()
    status, seconds = shell_status(keeper.returncode), time.monotonic() - start
    what = what or shown(Path(command.args[0]).name)
    output.detail(f"{what} ended with status {status} after {seconds:.1f} seconds")
    return status


def _start_keeper(
    command: Command,
    grace: float,
    held: Sequence[int],
    stdout: int | None = None,
    stderr: int | None = None,
) -> subprocess.Popen[bytes]:
    """Start a command below a keeper, in a session of its own.

    Args:
        command: What the keeper runs.
        grace: The seconds between the request to stop and the end by force.
        held: Open files that the keeper gets and the program does not; the first one is
            the pipe that passes a request to stop on.
        stdout: Where the standard output leads; None is where that of the tool does.
        stderr: The same for standard error.
    """
    try:
        return subprocess.Popen(
            [
                *(sys.executable, "-I", "-S", _KEEPER, str(held[0]), str(grace)),
                *command.args,
            ],
            cwd=command.folder,
            env=command.environment(os.environ),
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            pass_fds=held,
            start_new_session=True,
        )
    except OSError as error:
        raise _cannot_start(command, error) from error


@contextmanager
def _captured(
    command: Command, grace: float, held: Sequence[int], *, count: int
) -> Generator[tuple[subprocess.Popen[bytes], Iterator[list[bytes]]]]:
    """Run a command below a keeper, whose end is the end of the block.

    When the block raises, or a signal has asked to stop, nothing of the session is
    running any more afterwards, also when the program had succeeded.

    Args:
        command: As for `_start_keeper()`.
        grace: As for `_start_keeper()`.
        held: As for `_start_keeper()`.
        count: 1 to capture standard output, 2 for standard error too.

    Yields:
        The keeper, and what the outputs give, as `_looks()` does.
    """
    with ExitStack() as readers:
        with ExitStack() as writers:
            pipes = [os.pipe() for _ in range(count + 1)]
            for reader, writer in pipes:
                readers.callback(os.close, reader)
                writers.callback(os.close, writer)
            # Only the keeper has the last pipe open, so it tells when the keeper has
            # ended. To ask the system would collect the keeper, and its number could then
            # belong to another session before `end_session()` gets it.
            *outputs, (life, held_for_life) = pipes
            keeper = _start_keeper(
                command, grace, [*held, held_for_life], *(end for _, end in outputs)
            )
        texts = [text for text, _ in outputs]
        try:
            yield keeper, _looks(life, texts)
            _request.check()
        except BaseException:
            _request.stop_keeper()
            for _ in _looks(life, texts):
                pass  # or the program could wait for a reader instead of ending
            readers.close()  # so could one that the keeper has left
            end_session(keeper.pid, grace)
            raise
        finally:
            keeper.wait()


def _looks(life: int, texts: Sequence[int]) -> Iterator[list[bytes]]:
    """Yield what each pipe has given since the last look, until the keeper has ended.

    There is a look at least every `_NEXT_LOOK` seconds, also when nothing has come: a
    signal just before `poll()` does not interrupt it, and is handled only afterwards.

    Args:
        life: The pipe that closes when the keeper has ended.
        texts: The pipes with the output.
    """
    events = select.poll()  # `select()` takes no number above 1023
    for number in (life, *texts):
        events.register(number, select.POLLIN)

    def look(seconds: float) -> tuple[bool, list[bytes]]:
        ready = {number for number, _ in events.poll(seconds * 1000)}
        given = [os.read(n, _WHOLE_PIPE) if n in ready else b"" for n in texts]
        return life not in ready, given

    is_running = True
    while is_running:
        is_running, given = look(_NEXT_LOOK)
        yield given
    # All that the program has written is in the pipes now. This takes it, and no more:
    # another program can hold a pipe for ever, or go on writing.
    yield look(0)[1]


def _print_lines(outputs: Iterable[bytes], lines: Lines) -> None:
    """Print the lines that a function chooses, all that have come together at once."""
    for together in _split(outputs):
        chosen = [
            line
            for line in together
            if lines(line.removesuffix(b"\n").decode("utf-8", errors="replace"))
        ]
        if chosen:
            write(sys.stdout, b"".join(chosen))


def _split(outputs: Iterable[bytes]) -> Iterator[list[bytes]]:
    """Yield the lines that have ended with each part of an output, and then the rest."""
    begun: list[bytes] = []
    for output in outputs:
        *ended, rest = output.split(b"\n")
        if ended:
            ended[0] = b"".join((*begun, ended[0]))
            begun = []
            yield [line + b"\n" for line in ended]
        if rest:
            begun.append(rest)
    if begun:
        yield [b"".join(begun)]


def ask(
    command: Command, *, limit: float = QUESTION_LIMIT, lock: int | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a short program that changes nothing, and return its answer.

    The user sees neither the command nor its output. It has a session of its own. When
    it takes too long or the tool has to stop, everything in this session is killed.

    Args:
        command: What to run. Its input is empty.
        limit: The seconds that it may take.
        lock: An open folder with a lock. With it the program has a keeper as in `run()`,
            so it also ends when the tool is killed, and gets time to end after a request
            to stop. Then the status is as a shell says it, and 127 when the program cannot
            start.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: The program cannot start or takes too long.
    """
    if lock is not None:
        return _ask_below_keeper(command, limit, lock)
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
            answer = _answer_of(program, command, limit)
        finally:
            if program.returncode is None:
                os.kill(program.pid, signal.SIGKILL)
                end_session(program.pid, grace=0)
    _request.check()
    return subprocess.CompletedProcess(command.args, program.returncode, *answer)


def _ask_below_keeper(
    command: Command, limit: float, lock: int
) -> subprocess.CompletedProcess[str]:
    """Do what `ask()` does with a lock."""
    deadline = time.monotonic() + limit
    answer = (bytearray(), bytearray())
    with (
        _request.passed_on() as pipe,
        _captured(command, GRACE, [pipe, lock], count=2) as (keeper, looks),
    ):
        for look in looks:
            for text, part in zip(answer, look, strict=True):
                text.extend(part)
            _request.check()
            if time.monotonic() >= deadline:
                raise _no_answer(command, limit)
    if keeper.returncode < 0:  # killed itself, so it could not end the others
        end_session(keeper.pid, GRACE)
    status = shell_status(keeper.returncode)
    # Read as `subprocess` does it without a lock.
    texts = [
        TextIOWrapper(BytesIO(text), "utf-8", errors="replace").read()
        for text in answer
    ]
    return subprocess.CompletedProcess(command.args, status, *texts)


def _answer_of(
    program: subprocess.Popen[str], command: Command, limit: float
) -> tuple[str, str]:
    """Wait for the end of a question, and return its output and its errors."""
    deadline = time.monotonic() + limit
    while True:
        try:
            return program.communicate(timeout=_NEXT_LOOK)
        except subprocess.TimeoutExpired:
            _request.check()
            if time.monotonic() >= deadline:
                raise _no_answer(command, limit) from None


def _no_answer(command: Command, limit: float) -> ToolError:
    """Return the end of a tool that has waited long enough for a question."""
    name = Path(command.args[0]).name
    return ToolError(f"{name} gave no answer within {limit:g} seconds; try it again")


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

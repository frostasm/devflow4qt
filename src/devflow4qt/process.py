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
from typing import IO, Final, NoReturn

from devflow4qt.keeper import PROC, REQUESTS, end_session, shell_status
from devflow4qt.output import (
    Output,
    PassingError,
    Stopped,
    ToolError,
    flush,
    limit_writing,
    output_of_caller,
    shown,
    write,
)

GRACE: Final = 30.0  # seconds
QUESTION_LIMIT: Final = 60.0  # seconds
_NEXT_LOOK: Final = 0.1  # seconds
_WHOLE_PIPE: Final = 1 << 20  # bytes; only root can make a pipe that holds more
_KEEPER: Final = Path(__file__).with_name("keeper.py")
# Python ignores them, and does not tell what the caller had set.
_IGNORED_BY_PYTHON: Final = (signal.SIGPIPE, signal.SIGXFSZ)


class NoAnswerError(PassingError):
    """A program has given no answer in time."""


class _QuestionStoppedError(BaseException):
    """`stop_questions()` has ended a question; no `except Exception` catches it."""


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
        """Return the command for a POSIX shell in `folder`; a variable is only named.

        The shell has the variables of the caller, also those that `ignore_of_caller()` has
        taken out of this process, so the line changes them too.
        """
        words = [shlex.quote(argument) for argument in self.args]
        removed, changed = [], []
        for name, value in {**_Caller.changes, **self.changes}.items():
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
    def passed_on(self, command: Command) -> Generator[int]:
        """Give the end of the pipe that a keeper reads, unless there was a signal."""
        reader, writer = _open_pipe(command)
        # The handler closes the pipe, so it has to know it before the keeper starts.
        with os.fdopen(reader), FileIO(writer, "w") as self.pipe:
            self.check()
            yield reader


_request: Final = _Request()


class _Questions:
    """The questions of `ask_bytes()` in all threads."""

    have_to_stop = False


class _Caller:
    """What the caller has set, and the tool changes for the whole run."""

    ignores_ended_programs = False
    # By `ignore_of_caller()`, in the form of `Command.changes`.
    changes: Mapping[str, Value | None] = {}


def ignore_of_caller(names: Iterable[str], added: Mapping[str, str] = {}) -> list[str]:
    """Take variables of the caller out of this process, and set others.

    That holds until `stop_by_signals()` ends. Neither the tool nor a program that it
    starts sees them, unless the command of the program sets one itself.

    Args:
        names: The variables of the caller that do not count.
        added: The variables that this process gets instead, with their values.

    Returns:
        The names for which the caller had a value; an empty one is none.
    """
    there = {name: os.environ.pop(name) for name in names if name in os.environ}
    os.environ.update(added)
    set_by_the_tool = {name: (value,) for name, value in added.items()}
    _Caller.changes = {**dict.fromkeys(there), **set_by_the_tool}
    return [name for name, value in there.items() if value]


@contextmanager
def stop_by_signals() -> Generator[None]:
    """Let Ctrl-C, SIGTERM and SIGHUP stop what runs inside, and then raise `Stopped`.

    A signal that was ignored before, as SIGHUP under `nohup`, stays ignored. After a stop
    they all are: the tool is about to end, and another Ctrl-C must not disturb that. What
    `ignore_of_caller()` has changed inside is as before at the end.
    """
    text = ""
    variables = dict(os.environ)
    limit_writing(limited=False)
    # Ignored by the caller, it would turn every status of a program into 0.
    before = signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    _Caller.ignores_ended_programs = before is signal.SIG_IGN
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
        if _Caller.changes:
            _Caller.changes = {}
            os.environ.clear()
            os.environ.update(variables)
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
            Nothing is running any more, unless the signal has come after a success: what
            that has left behind stays.
        ToolError: The system refuses the folder, the arguments, the variables or another
            open file. When it refuses only the program, the keeper says why, and the
            status is 127. Or the lines cannot be written, and nothing is running any more.
    """
    _request.check()
    output.command(command.text())
    if output.dry_run:
        return 0
    flush()
    grace = GRACE if grace is None else grace
    start = time.monotonic()
    count = 0 if lines is None else 1
    with _below_keeper(command, grace, lock, count=count) as (keeper, looks):
        if lines is None:
            for _ in looks:
                pass
        else:
            _print_lines((data for (data,) in looks), lines)
    status, seconds = shell_status(keeper.returncode), time.monotonic() - start
    what = what or shown(Path(command.args[0]).name)
    output.detail(f"{what} ended with status {status} after {seconds:.1f} seconds")
    return status


def become(args: Sequence[str], line: str, output: Output) -> NoReturn:
    """Print a line, and let the process of the tool become a program.

    The program starts in the current folder as if the user had typed its path in the
    shell: with the variables, the signals and the open files of the caller, and with the
    standard output that `keep_output()` has kept.

    Args:
        args: The path of the program, with a `/`, and its arguments.
        line: The command of the program, as it is printed.
        output: Where the line is printed.

    Raises:
        Stopped: A signal has asked the tool to stop. One that comes just before the start
            ends the process itself.
        ToolError: The system refuses the file. All is then as before the call.
    """
    # All that can fail in Python comes before anything changes.
    arguments = [os.fsencode(argument) for argument in args]
    variables = _variables_of_caller()
    _request.check()
    flush()  # what the streams still hold would be lost
    output.command(line)
    with output_of_caller(), _signals_of_caller():
        try:
            os.execve(arguments[0], arguments, variables)  # noqa: S606 - no shell needed
        except OSError as error:
            raise _cannot_start(Command(tuple(args), Path()), error) from error


def _variables_of_caller() -> dict[bytes, bytes]:
    """Return the variables that the tool has got.

    Python sets `LC_CTYPE` where there is no locale, so they are not those of
    `os.environ`, unless the system does not tell them. `os.execve()` takes no entry
    without a name or without `=`. Of two with the same name the first counts, as in
    Python.
    """
    try:
        entries = (PROC / "self" / "environ").read_bytes().split(b"\0")
    except OSError:
        entries = [b"=".join(entry) for entry in os.environb.items()]
    variables: dict[bytes, bytes] = {}
    for entry in entries:
        name, equals, value = entry.partition(b"=")
        if name and equals:
            variables.setdefault(name, value)
    return variables


@contextmanager
def _signals_of_caller() -> Generator[None]:
    """Let the signals do what the caller has set, for a program; then as before.

    A signal that asks the tool to stop either raises `Stopped` or ends the process, before
    the block begins as well as in it.
    """
    handlers = {
        number: signal.SIG_DFL
        for number in REQUESTS
        if signal.getsignal(number) is not signal.SIG_IGN
    }
    handlers |= dict.fromkeys(_IGNORED_BY_PYTHON, signal.SIG_DFL)
    if _Caller.ignores_ended_programs:
        handlers[Signals.SIGCHLD] = signal.SIG_IGN
    before = {number: signal.getsignal(number) for number in handlers}
    # A signal that has come before is noted now, and one that comes later has to wait.
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, REQUESTS)
    try:
        for number, handler in handlers.items():
            signal.signal(number, handler)
        _request.check()
        # One that waits ends the process here, and not the program.
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        yield
    finally:
        for number, own in before.items():
            signal.signal(number, own)
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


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
def _below_keeper(
    command: Command, grace: float, lock: int | None, *, count: int
) -> Generator[tuple[subprocess.Popen[bytes], Iterator[list[bytes]]]]:
    """Run a command below a keeper, whose end is the end of the block.

    When the block raises, or a signal has asked to stop, nothing of the session is
    running any more afterwards, also when the program had succeeded.

    Args:
        command: As for `_start_keeper()`.
        grace: As for `_start_keeper()`.
        lock: As for `run()`.
        count: 0 to capture nothing, 1 for standard output, 2 for standard error too.

    Yields:
        The keeper, and what the outputs give, as `_looks()` does. The block has to take
        it to its end.
    """
    with _request.passed_on(command) as request, ExitStack() as readers:
        with ExitStack() as writers:
            pipes = []
            for _ in range(count + 1):
                reader, writer = _open_pipe(command)
                readers.callback(os.close, reader)
                writers.callback(os.close, writer)
                pipes.append((reader, writer))
            # Only the keeper has the last one open, so it tells when the keeper has ended.
            *outputs, (life, held_for_life) = pipes
            held = [request, held_for_life, *([] if lock is None else [lock])]
            keeper = _start_keeper(command, grace, held, *(end for _, end in outputs))
        texts = [text for text, _ in outputs]
        has_failed = True
        try:
            yield keeper, _looks(life, texts)
            has_failed = False
        finally:
            if has_failed:
                _request.stop_keeper()
                for _ in _looks(life, texts):
                    pass  # or the program could wait for a reader instead of ending
            readers.close()  # so could one that the keeper has left
            _collect(keeper, grace, has_failed=has_failed)
    _request.check()


def _open_pipe(command: Command) -> tuple[int, int]:
    """Return the two ends of a pipe that the start of a command needs."""
    try:
        return os.pipe()
    except OSError as error:
        raise _cannot_start(command, error) from error


def _collect(
    keeper: subprocess.Popen[bytes], grace: float, *, has_failed: bool
) -> None:
    """Wait for the end of a keeper, end what a failure has left, and then collect it.

    A success may leave something behind. That stays also when a signal comes only after
    the look at how the keeper has ended.
    """
    if hasattr(os, "waitid"):
        # Leaves the keeper its number, or `end_session()` could hit another session.
        ended = os.waitid(os.P_PID, keeper.pid, os.WEXITED | os.WNOWAIT)
        was_killed = ended is not None and ended.si_code != os.CLD_EXITED
    else:  # Python 3.12 on macOS
        was_killed = keeper.wait() < 0
    # A keeper that was killed could not end the others.
    if has_failed or was_killed or _request.signal is not None:
        end_session(keeper.pid, grace)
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
    command: Command,
    *,
    limit: float = QUESTION_LIMIT,
    lock: int | None = None,
    helps: str = "try it again",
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
        helps: What the message says that helps when it takes too long.

    Raises:
        NoAnswerError: The program takes too long.
        Stopped: A signal has asked the tool to stop.
        ToolError: The program cannot start.
    """
    if lock is None:
        answer = ask_bytes(command, limit=limit, helps=helps)
    else:
        answer = _ask_below_keeper(command, limit, lock, helps)
    # Read as `subprocess` does it for a text.
    texts = [
        TextIOWrapper(BytesIO(output), "utf-8", errors="replace").read()
        for output in (answer.stdout, answer.stderr)
    ]
    return subprocess.CompletedProcess(answer.args, answer.returncode, *texts)


@contextmanager
def stop_questions() -> Generator[None]:
    """Stop the questions of `ask_bytes()` in all threads, as a signal does it.

    One that is running ends at once, with everything in its session. For one that begins
    inside of the block no program starts. Whoever asks gets an error that is no
    `Exception`. After the block questions are possible again.
    """
    _Questions.have_to_stop = True
    try:
        yield
    finally:
        _Questions.have_to_stop = False


def _check_questions() -> None:
    """End a question when there was a signal, or when `stop_questions()` asks for it."""
    _request.check()
    if _Questions.have_to_stop:
        raise _QuestionStoppedError


def ask_bytes(
    command: Command,
    *,
    limit: float = QUESTION_LIMIT,
    helps: str = "try it again",
    stdin: IO[bytes] | int = subprocess.DEVNULL,
    lock: int | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Do what `ask()` does without a keeper, and leave the answer as it is.

    Nothing is decoded, and the ends of the lines stay. The errors are those of `ask()`.
    Several threads can ask at the same time.

    Args:
        command: As for `ask()`.
        limit: As for `ask()`.
        helps: As for `ask()`.
        stdin: An open file that the program can read; by default its input is empty.
        lock: An open folder with a lock. The program itself keeps it as long as it is
            running, also when the tool is killed: then nothing ends the program.
    """
    _check_questions()
    try:
        program = subprocess.Popen(
            command.args,
            cwd=command.folder,
            env=command.environment(os.environ),
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=() if lock is None else (lock,),
            start_new_session=True,
        )
    except OSError as error:
        raise _cannot_start(command, error) from error
    with program:
        try:
            answer = _answer_of(program, command, limit, helps)
        finally:
            if program.returncode is None:
                os.kill(program.pid, signal.SIGKILL)
                end_session(program.pid, grace=0)
    _request.check()
    return subprocess.CompletedProcess(command.args, program.returncode, *answer)


def _ask_below_keeper(
    command: Command, limit: float, lock: int, helps: str
) -> subprocess.CompletedProcess[bytes]:
    """Do what `ask()` does with a lock, and leave the answer as it is."""
    deadline = time.monotonic() + limit
    answer = (bytearray(), bytearray())
    with _below_keeper(command, GRACE, lock, count=2) as (keeper, looks):
        for look in looks:
            for text, part in zip(answer, look, strict=True):
                text.extend(part)
            _request.check()
            if time.monotonic() >= deadline:
                raise _no_answer(command, limit, helps)
    status = shell_status(keeper.returncode)
    return subprocess.CompletedProcess(command.args, status, *map(bytes, answer))


def _answer_of(
    program: subprocess.Popen[bytes], command: Command, limit: float, helps: str
) -> tuple[bytes, bytes]:
    """Wait for the end of a question, and return its output and its errors."""
    deadline = time.monotonic() + limit
    while True:
        try:
            return program.communicate(timeout=_NEXT_LOOK)
        except subprocess.TimeoutExpired:
            _check_questions()
            if time.monotonic() >= deadline:
                raise _no_answer(command, limit, helps) from None


def _no_answer(command: Command, limit: float, helps: str) -> NoAnswerError:
    """Return the end of a tool that has waited long enough for a question."""
    name = Path(command.args[0]).name
    return NoAnswerError(f"{name} gave no answer within {limit:g} seconds; {helps}")


def _cannot_start(command: Command, error: OSError) -> ToolError:
    """Return the end of a tool whose program the system has not started."""
    what = shown(command.args[0])
    if error.errno == errno.E2BIG:
        helps = "give shorter arguments, or unset long variables of the environment"
    elif error.errno in (errno.EMFILE, errno.ENFILE):
        helps = "allow more of them with ulimit -n, or close other programs"
    elif error.filename == command.folder:
        what += f" in {shown(command.folder)}"
        helps = "make sure that this folder is there and can be opened"
    else:
        helps = "make sure that this program is there and can be started"
    return ToolError(f"cannot start {what}: {error.strerror}; {helps}")

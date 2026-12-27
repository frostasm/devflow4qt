"""The process of the tool becomes a program, as if it had been started alone."""

import json
import os
import pty
import signal
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from importlib.metadata import version
from pathlib import Path

import pytest

from tests.processes import LIMIT_S, REQUESTS
from tests.support import Result, not_as_root, read_terminal, told_start

type Arguments = tuple[str, ...]

# What `cli.main()` does with a command that starts a program: PROGRAM ARG... A test
# replaces MEANWHILE by what happens before the start, and ARGUMENTS by other ones. It ends
# with 3 instead of 1, which is the status of a traceback.
TOOL = """
import contextlib
import os
import signal
import sys

from devflow4qt.output import Output, Stopped, ToolError, keep_output, open_streams
from devflow4qt.process import become, stop_by_signals

open_streams()
try:
    with stop_by_signals():
        keep_output()
        MEANWHILE
        become(ARGUMENTS, "the line", Output())
except Stopped as stopped:
    last = f"stopped by {stopped.signal.name}"
except ToolError as error:
    last = str(error)
with contextlib.suppress(Stopped, ToolError):
    Output().last(last)
raise SystemExit(3)
"""
# Goes on after the end of `become()`, and looks whether all is as it was.
GOES_ON = """
import os
import signal
import sys

from devflow4qt.output import Output, Stopped, ToolError, keep_output, open_streams
from devflow4qt.process import become, stop_by_signals


def leads_to(number):
    try:
        return os.readlink(f"/proc/self/fd/{number}")
    except OSError:
        return None


def state():
    return (
        {number: signal.getsignal(number) for number in signal.valid_signals()},
        signal.pthread_sigmask(signal.SIG_BLOCK, []),
        [leads_to(number) for number in range(64)],
    )


open_streams()
try:
    with stop_by_signals():
        keep_output()
        before = state()
        try:
            MEANWHILE
            become(ARGUMENTS, "the line", Output())
        except (Stopped, ToolError, ValueError) as end:
            # Not `assert`: the `Stopped` of `stop_by_signals()` would take its place.
            if state() != before:
                print("not as before", file=sys.stderr, flush=True)
                os._exit(4)
            if not isinstance(end, Stopped):
                Output().last(str(end))
                print("on standard output", flush=True)
                signal.raise_signal(signal.SIGINT)
                Output().last("went on")
except Stopped as stopped:
    Output().last(f"stopped by {stopped.signal.name}")
raise SystemExit(3)
"""
# Runs SCRIPT again and again, each time with a SIGTERM at the next line of the two modules,
# from `become()` on, until there is no further line. The file `ends` gets how each run
# has ended; the last one is that without a signal.
AT_EACH_LINE = """
import json
import os
import signal
from itertools import count
from sys import monitoring

from devflow4qt import output, process

MODULES = (output.__file__, process.__file__)
raised = os.open("raised", os.O_CREAT | os.O_APPEND | os.O_WRONLY)


def interrupt_at(place):
    places = count()

    def look(code, _line):
        if code.co_filename not in MODULES:
            return monitoring.DISABLE
        if next(places) == place:
            os.write(raised, b"x")
            signal.raise_signal(signal.SIGTERM)

    monitoring.use_tool_id(monitoring.PROFILER_ID, "interrupt")
    monitoring.register_callback(monitoring.PROFILER_ID, monitoring.events.LINE, look)
    monitoring.set_events(monitoring.PROFILER_ID, monitoring.events.LINE)


# A run that the computer pauses would drop its line, which the test counts.
output.PATIENCE = 3600.0
ends = []
while os.fstat(raised).st_size == len(ends):
    child = os.fork()
    if not child:
        try:
            exec(SCRIPT)
        except SystemExit as end:
            os._exit(end.code)  # much faster than the end of the interpreter
    _, status = os.waitpid(child, 0)
    ends.append(os.waitstatus_to_exitcode(status))
with open("ends", "w") as file:
    json.dump(ends, file)
"""
# Starts a program with variables as no shell would give them: PROGRAM ARG...
WITH_VARIABLES = """
import ctypes
import os
import sys


def texts(values):
    return (ctypes.c_char_p * (len(values) + 1))(*values)


program = [os.fsencode(argument) for argument in sys.argv[1:]]
ctypes.CDLL(None).execve(program[0], texts(program), texts(VARIABLES))
"""
MARK = "devflow4qt: stopped by "
# One text of an argument may have 32 pages, with its end (`man execve`).
TOO_LONG = '["/bin/true", "x" * (32 * os.sysconf("SC_PAGE_SIZE"))]'


def script(
    text: str = TOOL, *, meanwhile: str = "pass", arguments: str = "sys.argv[1:]"
) -> str:
    """Return one of the scripts above with what a test changes."""
    return text.replace("MEANWHILE", meanwhile).replace("ARGUMENTS", arguments)


def python(text: str, *arguments: str, options: Sequence[str] = ()) -> Arguments:
    """Return the arguments that start a script."""
    return (sys.executable, *options, "-c", text, *arguments)


def caller(*options: str) -> Arguments:
    """Return the arguments that start a program with signals as a caller has set them."""
    return ("env", "--default-signal", *options)


def execute(
    *arguments: str,
    cwd: Path,
    env: Mapping[str, str] | None = None,
) -> Result:
    """Run a program with an empty input to its end."""
    result = subprocess.run(
        arguments,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=LIMIT_S,
        check=False,
    )
    return Result(result.returncode, result.stdout, result.stderr)


# --- What the tests of a program are made of


def test_a_program_tells_how_it_was_started(tell_start: Path, tmp_path: Path) -> None:
    folder = tmp_path / "it's \u00fc"
    folder.mkdir()
    reader, writer = os.pipe()
    variables = {"A": "1=2", "EMPTY": "", "BYTES": "\udcff", "TELL_STATUS": "42"}
    arguments = (str(tell_start), "a b", "", '"\\\n', "\udcff\u00fc")
    result = subprocess.run(
        [
            *caller("--ignore-signal=HUP,CHLD", "--block-signal=TERM"),
            *arguments,
        ],
        cwd=folder,
        env=variables,
        stdin=reader,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        pass_fds=[writer],
        check=False,
    )
    pipe = os.readlink(f"/proc/self/fd/{writer}")  # noqa: PTH115 - no path
    os.close(reader)
    os.close(writer)
    told = told_start(result.stdout.decode())
    assert result.returncode == 42
    assert told.arguments == list(arguments)
    assert told.variables == variables
    assert told.folder == str(folder)
    assert told.files == {0: pipe, 1: told.files[1], 2: os.devnull, writer: pipe}
    assert told.files[1].startswith("pipe:")
    assert told.terminals == []
    assert (told.ignored, told.blocked, told.caught) == (
        {signal.SIGHUP, signal.SIGCHLD},
        {signal.SIGTERM},
        set(),
    )


def test_the_tool_as_a_process_of_its_own(
    alone: Callable[..., Result], tmp_path: Path
) -> None:
    told = f"devflow4qt {version('devflow4qt')}\n"
    assert alone("--version", cwd=tmp_path) == (0, told, "")
    result = alone("none", cwd=tmp_path)
    assert (result.status, result.out) == (2, "")
    assert result.last.endswith("; see devflow4qt --help")


# --- The start


@pytest.mark.parametrize(
    "options",
    [
        (),
        ("--ignore-signal=HUP,INT,TERM,CHLD,ALRM,USR1",),
        ("--block-signal=HUP,INT,TERM,CHLD,ALRM,USR1,PIPE",),
    ],
    ids=["default", "ignored", "blocked"],
)
def test_as_if_the_program_was_started_alone(
    options: Arguments,
    tell_start: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only its process is that of the tool, whose files are not open in it."""
    monkeypatch.setenv("TELL_STATUS", "42")
    (tmp_path / "build").mkdir()
    (tmp_path / "build/app").symlink_to(tell_start)
    program = ("build/app", "a b", "", "--", "-n", "\n", "\udcff")
    reader, writer = os.pipe()
    ways = {
        "alone": program,
        "tool": python(script(meanwhile="lock = open('build/lock', 'w')"), *program),
    }
    starts, errors = {}, {}
    for way, arguments in ways.items():
        with (
            (tmp_path / "out").open("w+b") as out,
            (tmp_path / "err").open("w+b") as err,
        ):
            process = subprocess.Popen(
                [*caller(*options), *arguments],
                cwd=tmp_path,
                stdin=reader,
                stdout=out,
                stderr=err,
                pass_fds=[writer],
            )
            assert process.wait(LIMIT_S) == 42
        told = told_start((tmp_path / "out").read_text("utf-8"))
        assert told.process == process.pid
        # `coverage` adds it, when it looks at the tests.
        told.variables.pop("COVERAGE_PROCESS_CONFIG", None)
        starts[way] = told._replace(process=0)
        errors[way] = (tmp_path / "err").read_text("utf-8")
    os.close(reader)
    os.close(writer)
    assert starts["tool"] == starts["alone"]
    assert errors == {"alone": "", "tool": "the line\n"}


def test_a_program_keeps_the_deadline_of_the_caller(tmp_path: Path) -> None:
    """As with `perl -e 'alarm 600; exec ...'`."""
    program = python("import signal; print(500 < signal.alarm(0) <= 600)")
    tool = python(script(meanwhile="signal.alarm(600)"), *program)
    result = execute(*caller(), *tool, cwd=tmp_path)
    assert result == (0, "True\n", "the line\n")


def test_the_signals_that_python_ignores(tell_start: Path, tmp_path: Path) -> None:
    """The program gets their default; nobody can tell what the caller had set."""
    result = execute(
        *caller("--ignore-signal=PIPE,XFSZ,HUP"),
        *python(script(), str(tell_start)),
        cwd=tmp_path,
    )
    assert told_start(result.out).ignored == {signal.SIGHUP}


def test_the_terminal_of_the_caller(tell_start: Path, tmp_path: Path) -> None:
    reader, writer = pty.openpty()
    with subprocess.Popen(
        python(script(), str(tell_start)),
        cwd=tmp_path,
        stdin=writer,
        stdout=writer,
        stderr=writer,
    ) as process:
        os.close(writer)
        line, told = b"".join(read_terminal(reader)).decode().splitlines()
        assert process.wait(LIMIT_S) == 0
    os.close(reader)
    assert line == "the line"
    assert told_start(told).terminals == [0, 1, 2]


def test_what_the_streams_still_hold_comes_first(tmp_path: Path) -> None:
    program = ("/bin/sh", "-c", "echo program")
    result = execute(
        *python(script(meanwhile='sys.stdout.write("held\\n")'), *program), cwd=tmp_path
    )
    assert result == (0, "program\n", "held\nthe line\n")


# --- Its variables

ODD_VARIABLES = (
    *(b"A=1", b"no equals sign", b"=no name", b"=", b"A=2", b"EMPTY=", b"C=x=y"),
    *(b"BYTES=\xff\xc3\xbc", b"a b;=\n"),
)
VARIABLES = {
    "A": "1",
    "EMPTY": "",
    "C": "x=y",
    "BYTES": "\udcff\u00fc",
    "a b;": "\n",
}


@pytest.mark.parametrize(
    ("own", "expected"),
    # Python sets the variable LC_CTYPE in both cases.
    [((), {}), ((b"LC_CTYPE=C",), {"LC_CTYPE": "C"})],
    ids=["no locale", "locale"],
)
def test_the_variables_are_those_of_the_caller(
    own: tuple[bytes, ...],
    expected: Mapping[str, str],
    tell_start: Path,
    tmp_path: Path,
) -> None:
    variables = repr([*ODD_VARIABLES, *own])
    tool = python(
        script(meanwhile='print(os.environ["LC_CTYPE"], os.environ["A"])'),
        str(tell_start),
    )
    result = execute(
        *python(WITH_VARIABLES.replace("VARIABLES", variables), *tool), cwd=tmp_path
    )
    assert (result.status, result.err) == (0, "C.UTF-8 1\nthe line\n")
    assert told_start(result.out).variables == {**VARIABLES, **expected}


@pytest.mark.parametrize(
    "hidden",
    [
        # PR_SET_DUMPABLE: from then on only root reads the variables of the process.
        pytest.param(
            "import ctypes; ctypes.CDLL(None).prctl(4, 0)",
            marks=not_as_root,
            id="not allowed",
        ),
        # As on a system without /proc.
        pytest.param(
            "from devflow4qt import process; process.PROC = process.Path('none')",
            id="no such file",
        ),
    ],
)
def test_variables_that_the_system_does_not_tell(
    hidden: str, tell_start: Path, tmp_path: Path
) -> None:
    tool = python(script(meanwhile=hidden), str(tell_start))
    result = execute(
        *python(WITH_VARIABLES.replace("VARIABLES", repr(list(ODD_VARIABLES))), *tool),
        cwd=tmp_path,
    )
    assert (result.status, result.err) == (0, "the line\n")
    # The one of Python stays, because nobody can tell that it is from Python.
    assert told_start(result.out).variables == {**VARIABLES, "LC_CTYPE": "C.UTF-8"}


# --- A file that the system refuses


@pytest.mark.parametrize(
    ("content", "mode", "arguments", "reason"),
    [
        (
            "#!/bin/sh\n",
            0o644,
            "sys.argv[1:]",
            "cannot start ./app: Permission denied; "
            "make sure that this program is there and can be started",
        ),
        (
            "no program\n",
            0o755,
            "sys.argv[1:]",
            "cannot start ./app: Exec format error; "
            "make sure that this program is there and can be started",
        ),
        (
            None,
            0,
            "sys.argv[1:]",
            "cannot start ./app: No such file or directory; "
            "make sure that this program is there and can be started",
        ),
        (
            None,
            0,
            TOO_LONG,
            "cannot start /bin/true: Argument list too long; "
            "give shorter arguments, or unset long variables of the environment",
        ),
        (None, 0, '["/bin/true", "\\0"]', "embedded null byte"),
    ],
    ids=["no right", "wrong form", "not there", "too long", "other failure"],
)
def test_all_is_as_before_when_the_program_does_not_start(
    content: str | None, mode: int, arguments: str, reason: str, tmp_path: Path
) -> None:
    app = tmp_path / "app"
    if content is not None:
        app.write_text(content, encoding="utf-8")
        app.chmod(mode)
    result = execute(
        *caller("--ignore-signal=HUP,CHLD", "--block-signal=USR1,TERM"),
        *python(script(GOES_ON, arguments=arguments), "./app"),
        cwd=tmp_path,
    )
    assert result == (
        3,
        "",
        f"the line\ndevflow4qt: {reason}\n"
        # Ctrl-C works as before, and does not end the process itself.
        "on standard output\ndevflow4qt: went on\ndevflow4qt: stopped by SIGINT\n",
    )


@pytest.mark.parametrize("options", [(), ("-u",)], ids=["buffered", "unbuffered"])
@pytest.mark.parametrize("errors", ["full", "gone"])
def test_the_line_cannot_be_written(
    errors: str, options: Arguments, tmp_path: Path
) -> None:
    """The program does not start, and its standard output gets nothing of the tool."""
    if errors == "full":
        number = os.open("/dev/full", os.O_WRONLY)
    else:
        reader, number = os.pipe()
        os.close(reader)
    result = subprocess.run(
        python(script(), "/bin/echo", "started", options=options),
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=number,
        timeout=LIMIT_S,
        check=False,
    )
    os.close(number)
    assert (result.returncode, result.stdout) == (3, b"")


# --- Signals


@pytest.mark.parametrize("number", REQUESTS)
def test_nothing_starts_after_a_request_to_stop(
    number: signal.Signals, tmp_path: Path
) -> None:
    raised = f"signal.raise_signal({int(number)})"
    tool = python(script(meanwhile=raised), "/bin/echo", "started")
    assert execute(*caller(), *tool, cwd=tmp_path) == (
        3,
        "",
        f"devflow4qt: stopped by {number.name}\n",
    )


@pytest.mark.parametrize("how", ["ignore", "block"])
@pytest.mark.parametrize("number", REQUESTS)
def test_a_signal_that_the_caller_does_not_want(
    number: signal.Signals, how: str, tmp_path: Path
) -> None:
    raised = f"signal.raise_signal({int(number)})"
    tool = python(script(meanwhile=raised), "/bin/echo", "started")
    result = execute(*caller(f"--{how}-signal={int(number)}"), *tool, cwd=tmp_path)
    assert result == (0, "started\n", "the line\n")


@pytest.fixture(scope="module")
def signal_at_default(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A library that raises a signal while `signal.signal()` sets its default."""
    library = tmp_path_factory.mktemp("signal_at_default") / "signal_at_default.so"
    source = Path(__file__).with_name("data") / "signal_at_default.c"
    subprocess.run(
        ["cc", "-Wall", "-Werror", "-shared", "-fPIC", source, "-o", library, "-ldl"],
        check=True,
    )
    return library


@pytest.mark.parametrize("number", REQUESTS)
def test_a_request_to_stop_while_the_signals_change(
    number: signal.Signals, signal_at_default: Path, tmp_path: Path
) -> None:
    """It waits, and ends the process: Python does not lose it."""
    meanwhile = f'os.environ["RAISE_AT_DEFAULT"] = "{int(number)}"'
    result = execute(
        *caller(),
        *python(script(meanwhile=meanwhile), "/bin/echo", "started"),
        cwd=tmp_path,
        env={**os.environ, "LD_PRELOAD": str(signal_at_default)},
    )
    assert result == (-number, "", "the line\n")


def test_a_second_request_to_stop_while_the_signals_change(
    signal_at_default: Path, tmp_path: Path
) -> None:
    """The first one counts, and the tool ends in order."""
    # SIGHUP comes before the signals change, SIGTERM meanwhile.
    meanwhile = "; ".join(
        (
            "from devflow4qt import process",
            'os.environ["RAISE_AT_DEFAULT"] = str(int(signal.SIGTERM))',
            "flush = process.flush",
            "process.flush = lambda: (flush(), signal.raise_signal(signal.SIGHUP))",
        )
    )
    result = execute(
        *caller(),
        *python(script(meanwhile=meanwhile), "/bin/echo", "started"),
        cwd=tmp_path,
        env={**os.environ, "LD_PRELOAD": str(signal_at_default)},
    )
    assert result == (3, "", "the line\ndevflow4qt: stopped by SIGHUP\n")


def ends_at_each_line(
    tested: str, *program: str, folder: Path
) -> tuple[Result, list[int]]:
    """Run a script with a signal at each line; return what is told and how each ended."""
    interrupted = tested.replace("MEANWHILE", "interrupt_at(len(ends))")
    text = AT_EACH_LINE.replace("SCRIPT", repr(script(interrupted)))
    # Few variables, since the tool looks at each of them.
    result = execute(*caller(), *python(text, *program), cwd=folder, env={"A": "1"})
    assert result.status == 0, result.err
    assert "Traceback" not in result.err
    return result, json.loads((folder / "ends").read_text("utf-8"))


def test_a_request_to_stop_at_each_place(tmp_path: Path) -> None:
    """The program never starts: the tool notices the signal, or ends by it."""
    program = ("/bin/sh", "-c", "echo started; exit 7")
    result, ends = ends_at_each_line(TOOL, *program, folder=tmp_path)
    noticed, ended = ends.count(3), ends.count(-signal.SIGTERM)
    assert ends == [3] * noticed + [-signal.SIGTERM] * ended + [7]
    assert min(noticed, ended) > 0
    assert result.out == "started\n"  # only the last one, without a signal
    assert result.err.count("devflow4qt: stopped by SIGTERM\n") == noticed


def test_a_request_to_stop_at_each_place_of_a_refusal(tmp_path: Path) -> None:
    result, ends = ends_at_each_line(GOES_ON, "./app", folder=tmp_path)
    assert set(ends) == {3, -signal.SIGTERM}
    assert result.out == ""
    told = [line for line in result.err.splitlines() if "stopped by" in line]
    # The script itself raises a SIGINT later, and the first signal counts.
    noticed, later = told.count(f"{MARK}SIGTERM"), told.count(f"{MARK}SIGINT")
    assert told == [f"{MARK}SIGTERM"] * noticed + [f"{MARK}SIGINT"] * later
    assert min(noticed, later) > 0
    assert len(told) == ends.count(3)

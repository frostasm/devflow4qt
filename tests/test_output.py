"""What the tool writes itself, and where."""

import contextlib
import os
import pty
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TextIO

import pytest

from devflow4qt import output
from devflow4qt.output import (
    LostOutputError,
    Once,
    Output,
    Status,
    Stopped,
    ToolError,
    allow_fallback,
    limit_writing,
    shown,
    write,
)
from tests.processes import LIMIT_S

NULL: int = Path(os.devnull).stat().st_rdev

# Says something on both streams, lets a program do the same, and writes the
# descriptors that are open and the status of the program into the file `open`.
OPENED = """
import os
import subprocess

from devflow4qt.output import Output, open_streams

open_streams()
Output().last("told")
Output(dry_run=True).command("line")
status = subprocess.call(["sh", "-c", "echo out && echo err >&2"])
there = [n for n in range(1024) if os.path.exists(f"/proc/self/fd/{n}")]
with open("open", "w") as file:
    file.write(f"{there} {status}")
"""

# Keeps its standard output, lets everything write that writes before a program, and then
# a program. The last step runs when the system has refused the program.
KEPT = """
import subprocess
import sys

from devflow4qt.output import Output, keep_output, open_streams, output_of_caller, write

open_streams()
keep_output()
Output().last("told")
write(sys.stdout, b"line\\n")
subprocess.call(["sh", "-c", "echo step && echo err >&2"])
with output_of_caller():
    subprocess.call(["echo", "program"])
Output().last("refused")
subprocess.call(["echo", "after"])
"""
# Is ready to start a program, and ends as `cli.main()` when a line cannot be written.
UNWRITABLE = """
import contextlib
import sys

from devflow4qt.output import Output, Stopped, ToolError, keep_output, open_streams, write

open_streams()
keep_output()
try:
    LINE
    status = 0
except Stopped as stopped:
    last, status = f"stopped by {stopped.signal.name}", 3
except ToolError as error:
    last, status = str(error), 4
with contextlib.suppress(Stopped, ToolError):
    Output().last(last)
raise SystemExit(status)
"""
# Prints a line that no pipe takes as a whole, with 50 ms for the whole process.
WITH_DEADLINE = """
import signal

from devflow4qt.output import Output, open_streams

open_streams()
signal.signal(signal.SIGALRM, signal.SIG_DFL)
signal.pthread_sigmask(signal.SIG_UNBLOCK, (signal.SIGALRM,))
signal.setitimer(signal.ITIMER_REAL, 0.05)
Output().last("x" * 10_000_000)
"""
# Has a result and lines of the tool, and ends without writing out what still waits.
WITH_RESULT = """
import os

from devflow4qt.output import Output, keep_output, open_streams

open_streams()
keep_output()
output = Output(dry_run=DRY_RUN)
output.last("told")
output.command("line")
output.result("a \\udcff \\xfc")
output.result("b")
os._exit(0)
"""
# A line for a script above: only the three standard streams can be open meanwhile.
TOO_MANY_FILES = """
    import resource
    allowed, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (3, most))
    try:
        keep_output()
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (allowed, most))
"""


@pytest.fixture(autouse=True)
def no_limit() -> Iterator[None]:
    """Let no request to stop count but that of the test itself.

    Nor does a run of the tool in this process, which can have kept standard output from
    what standard error cannot take.
    """
    limit_writing(limited=False)
    allow_fallback(allowed=True)
    yield
    limit_writing(limited=False)


def pipe() -> tuple[int, TextIO]:
    """Return the end that reads a new pipe, and a stream that writes into it."""
    reader, writer = os.pipe()
    return reader, open(writer, "w", encoding="utf-8")  # noqa: PTH123


def terminal() -> tuple[int, TextIO]:
    """Return the end that reads a new pseudo terminal, and a stream that writes."""
    reader, writer = pty.openpty()
    return reader, open(writer, "w", encoding="utf-8")  # noqa: PTH123


def test_a_command_line_goes_to_standard_output_only_in_a_dry_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Output().command("cmake --build build/dev")
    assert capsys.readouterr() == ("", "cmake --build build/dev\n")
    Output(dry_run=True).command("cmake --build build/dev")
    assert capsys.readouterr() == ("cmake --build build/dev\n", "")


def test_notices_and_details_go_to_standard_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Output().notice("a")
    Output().detail("b")
    Output(verbose=True).detail("c")
    Output(dry_run=True).unknown("the Qt")
    Output().last("no Qt; install one")
    assert capsys.readouterr() == (
        "",
        "devflow4qt: notice: a\n"
        "devflow4qt: detail: c\n"
        "devflow4qt: notice: only a real run can find out the Qt\n"
        "devflow4qt: no Qt; install one\n",
    )


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_failed_question_goes_to_standard_error(
    dry_run: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    Output(dry_run=dry_run).failure("uv export", "  error: one\n  two\n\n")
    Output(dry_run=dry_run).failure("uv lock", "")
    assert capsys.readouterr() == ("", "uv export\n  error: one\n  two\nuv lock\n")


def test_an_output_that_tells_nothing_twice(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Only what two questions can have in common: commands and other lines stay."""
    once, another = Once(), Once()
    for line in ("git status", "git diff"):
        once.failure(line, "fatal: no\n")
        once.notice("a")
        once.command("cmake")
        once.last("b")
    once.notice("c")
    # Without a message the line is all that there is to tell.
    for line in ("git log", "git show", "git log"):
        once.failure(line, "")
    another.notice("a")
    assert capsys.readouterr() == (
        "",
        "git status\nfatal: no\n"
        "devflow4qt: notice: a\n"
        "cmake\ndevflow4qt: b\n"
        "cmake\ndevflow4qt: b\n"
        "devflow4qt: notice: c\n"
        "git log\ngit show\n"
        "devflow4qt: notice: a\n",
    )


def test_a_line_is_written_out_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, stream = pipe()
    monkeypatch.setattr(sys, "stdout", stream)
    Output(dry_run=True).command("cmake --version")
    os.set_blocking(reader, False)
    assert os.read(reader, 100) == b"cmake --version\n"
    # The timer that watches a write is gone, with its handler.
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)
    assert signal.getsignal(signal.SIGALRM) == signal.SIG_DFL
    stream.close()
    os.close(reader)


def test_a_deadline_of_the_caller_ends_a_line_that_nobody_takes() -> None:
    """As with `perl -e 'alarm 5; exec ...'`, and as without the tool."""
    reader, writer = os.pipe()
    result = subprocess.run(
        [sys.executable, "-c", WITH_DEADLINE],
        stdin=subprocess.DEVNULL,
        stderr=writer,
        timeout=LIMIT_S,
        check=False,
    )
    os.close(writer)
    os.close(reader)
    assert result.returncode == -signal.SIGALRM


def test_an_alarm_of_the_caller_that_waits_is_not_taken(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The program gets it, when it lets it through."""
    own = (signal.SIGALRM,)
    before = signal.pthread_sigmask(signal.SIG_BLOCK, own)
    try:
        signal.raise_signal(signal.SIGALRM)
        Output().last("a line")
        assert signal.sigtimedwait(own, 0) is not None
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)
    assert capsys.readouterr().err == "devflow4qt: a line\n"


@pytest.mark.parametrize(
    "arguments",
    [
        ("run", "--typo"),
        ("run", "-j", "0"),
        ("run",),
        ("run", "--dry-run"),
        ("--jobs=1", "run"),
        ("format", "--typo"),
        ("format",),
        ("format", "--dry-run"),
        ("--verbose", "format"),
    ],
    ids=[
        "wrong option",
        "wrong value",
        "no project",
        "no project, dry",
        "option before",
        "format, wrong option",
        "format, no project",
        "format, no project, dry",
        "format, option before",
    ],
)
def test_a_run_says_nothing_into_standard_output_when_errors_cannot_be_written(
    arguments: tuple[str, ...], home: Path, tmp_path: Path
) -> None:
    """Standard output is that of the program or the result, from the first line on."""
    with Path("/dev/full").open("wb") as full:
        result = subprocess.run(
            [sys.executable, "-m", "devflow4qt", *arguments],
            cwd=tmp_path,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=full,
            timeout=LIMIT_S,
            check=False,
        )
    assert (result.returncode, result.stdout) == (Status.FAILED, b"")


def test_bytes_are_written_as_they_are(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, stream = pipe()
    write(stream, "text\n")
    write(stream, b"no text \xff\r\n\r")
    os.set_blocking(reader, False)
    assert os.read(reader, 100) == b"text\nno text \xff\r\n\r"
    stream.close()
    os.close(reader)


@pytest.mark.parametrize(
    ("open_stream", "verbose", "short"),
    [(pipe, False, True), (pipe, True, False), (terminal, False, False)],
)
def test_short_output(
    open_stream: Callable[[], tuple[int, TextIO]],
    verbose: bool,
    short: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader, stream = open_stream()
    monkeypatch.setattr(sys, "stdout", stream)
    assert Output(verbose=verbose).short is short
    stream.close()
    os.close(reader)


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize(
    ("open_errors", "open_other", "short"),
    [(pipe, terminal, True), (terminal, pipe, False)],
)
def test_short_output_when_standard_output_is_that_of_a_program(
    open_errors: Callable[[], tuple[int, TextIO]],
    open_other: Callable[[], tuple[int, TextIO]],
    short: bool,
    dry_run: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ends = {"stderr": open_errors(), "stdout": open_other()}
    for name, (_, stream) in ends.items():
        monkeypatch.setattr(sys, name, stream)
    assert Output(dry_run=dry_run, starts_program=True).short is short
    assert Output(verbose=True, dry_run=dry_run, starts_program=True).short is False
    for reader, stream in ends.values():
        stream.close()
        os.close(reader)


@pytest.mark.parametrize("how", [signal.SIG_BLOCK, signal.SIG_UNBLOCK])
def test_the_caller_keeps_its_signals(how: int) -> None:
    own = {signal.SIGALRM}
    before = signal.pthread_sigmask(how, own)
    try:
        Output().last("a line")
        blocked = signal.pthread_sigmask(signal.SIG_BLOCK, [])
        assert blocked & own == (own if how == signal.SIG_BLOCK else set())
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


@pytest.mark.parametrize("open_stream", [pipe, terminal])
def test_a_reader_that_is_gone_stops_the_tool(
    open_stream: Callable[[], tuple[int, TextIO]], monkeypatch: pytest.MonkeyPatch
) -> None:
    streams = []
    for name in ("stdout", "stderr"):
        reader, stream = open_stream()
        os.close(reader)
        monkeypatch.setattr(sys, name, stream)
        streams.append(stream)
    with pytest.raises(Stopped) as stopped:
        Output().notice("a")
    assert stopped.value.signal == signal.SIGPIPE
    assert [os.fstat(stream.fileno()).st_rdev for stream in streams] == [NULL, NULL]
    for stream in streams:
        stream.close()


@pytest.mark.parametrize("open_stream", [pipe, terminal])
def test_a_reader_that_is_gone_and_that_nobody_needs(
    open_stream: Callable[[], tuple[int, TextIO]],
) -> None:
    reader, stream = open_stream()
    os.close(reader)
    write(stream, "a\n", needs_reader=False)
    assert os.fstat(stream.fileno()).st_rdev == NULL
    stream.close()


@pytest.mark.parametrize("needs_reader", [True, False])
def test_an_error_of_the_disk_is_no_reader_that_is_gone(
    needs_reader: bool,
) -> None:
    """The system has the same number for both. The memory of a process gives it too.

    Nothing is at the beginning of this memory, so nothing is written.
    """
    with Path("/proc/self/mem").open("w", encoding="utf-8") as stream:
        with pytest.raises(LostOutputError) as error:
            write(stream, "a\n", needs_reader=needs_reader)
        assert str(error.value) == (
            "cannot write to standard output: Input/output error; make room, or lead it "
            "to another place"
        )


def test_a_reader_that_is_gone_after_a_request_to_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The tool ends anyway, and its last line may still reach the other stream.
    gone, out = pipe()
    reader, err = pipe()
    os.close(gone)
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    limit_writing(limited=True)
    write(out, b"a line\n")
    Output().last("stopped by SIGINT")
    assert os.fstat(out.fileno()).st_rdev == NULL
    out.close()
    err.close()
    assert os.read(reader, 100) == b"devflow4qt: stopped by SIGINT\n"
    os.close(reader)


@pytest.mark.parametrize(
    ("full", "title"), [("stdout", "standard output"), ("stderr", "standard error")]
)
def test_a_full_disk_is_told_on_the_other_stream(
    full: str,
    title: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # What could not be written stays in the stream; closing it must not raise again.
    with Path("/dev/full").open("w", encoding="utf-8") as stream:
        monkeypatch.setattr(sys, full, stream)
        with pytest.raises(ToolError) as error:
            Output(dry_run=full == "stdout").command("cmake --version")
        assert error.value.status == Status.FAILED
        Output().last(str(error.value))
    told = (
        f"devflow4qt: cannot write to {title}: No space left on device; "
        "make room, or lead it to another place\n"
    )
    assert capsys.readouterr() == (("", told) if full == "stdout" else (told, ""))


@pytest.mark.parametrize("open_stream", [pipe, terminal])
def test_a_stream_that_takes_no_more_is_given_up_when_the_tool_has_to_stop(
    open_stream: Callable[[], tuple[int, TextIO]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A terminal can say that it is ready, and then take only a part of a line.
    reader, stream = open_stream()
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(output, "PATIENCE", 0.2)
    limit_writing(limited=True)
    try:
        lines, begin = 0, time.monotonic()
        while os.fstat(stream.fileno()).st_rdev != NULL:
            assert time.monotonic() - begin < LIMIT_S
            Output().last("stopped by SIGTERM")
            lines += 1
        assert lines > 1  # those before were taken
    finally:
        limit_writing(limited=False)
        os.close(reader)  # or closing the stream could block, when it was not given up
        stream.close()


@pytest.mark.parametrize(
    ("closed", "out", "err"),
    [
        ("<&-", "line\nout\n", "devflow4qt: told\nerr\n"),
        (">&-", "", "devflow4qt: told\nerr\n"),
        ("2>&-", "line\nout\n", ""),
        ("<&- >&- 2>&-", "", ""),
    ],
    ids=["input", "output", "errors", "all"],
)
def test_streams_that_the_caller_has_closed(
    closed: str, out: str, err: str, tmp_path: Path
) -> None:
    """Each leads to nothing, for the tool and for a program that it starts."""
    result = subprocess.run(
        ["sh", "-c", f'exec "$0" "$@" {closed}', sys.executable, "-c", OPENED],
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=LIMIT_S,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, out, err)
    # Nothing else is left open.
    assert (tmp_path / "open").read_text("utf-8") == "[0, 1, 2] 0"


@pytest.mark.parametrize("options", [(), ("-u",)], ids=["buffered", "unbuffered"])
def test_the_bytes_of_a_path(options: tuple[str, ...], tmp_path: Path) -> None:
    """They are written as they are; a letter without an encoding is escaped."""
    # A name with a byte that is no text, and a letter that ASCII does not have.
    script = """
from devflow4qt.output import Output, open_streams

open_streams()
Output().command("errors \\udcff \\xfc")
Output(dry_run=True).command("output \\udcff \\xfc")
"""
    result = subprocess.run(
        [sys.executable, *options, "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
        capture_output=True,
        timeout=LIMIT_S,
        check=True,
    )
    assert (result.stdout, result.stderr) == (
        b"output \xff \\xfc\n",
        b"errors \xff \\xfc\n",
    )


@pytest.mark.parametrize("options", [(), ("-u",)], ids=["buffered", "unbuffered"])
@pytest.mark.parametrize(
    ("closed", "out", "err"),
    [
        (
            "",
            "program\n",
            "devflow4qt: told\nline\nstep\nerr\ndevflow4qt: refused\nafter\n",
        ),
        (
            ">&-",
            "",
            "devflow4qt: told\nline\nstep\nerr\ndevflow4qt: refused\nafter\n",
        ),
        ("2>&-", "program\n", ""),
    ],
    ids=["open", "no output", "no errors"],
)
def test_standard_output_is_kept_for_a_program(
    closed: str, out: str, err: str, options: tuple[str, ...]
) -> None:
    result = subprocess.run(
        ["sh", "-c", f'exec "$0" "$@" {closed}', sys.executable, *options, "-c", KEPT],
        capture_output=True,
        encoding="utf-8",
        timeout=LIMIT_S,
        check=True,
    )
    assert (result.stdout, result.stderr) == (out, err)


def full_disk() -> int:
    """Return a file that takes nothing."""
    return os.open("/dev/full", os.O_WRONLY)


def unread_pipe() -> int:
    """Return the end of a pipe whose reader has gone."""
    reader, writer = os.pipe()
    os.close(reader)
    return writer


@pytest.mark.parametrize("options", [(), ("-u",)], ids=["buffered", "unbuffered"])
@pytest.mark.parametrize(
    "line", ['Output().last("told")', 'write(sys.stdout, b"line")'], ids=["own", "step"]
)
@pytest.mark.parametrize(
    ("open_errors", "status"), [(full_disk, 4), (unread_pipe, 3)], ids=["full", "gone"]
)
def test_errors_that_cannot_be_written_do_not_get_into_the_kept_output(
    open_errors: Callable[[], int], status: int, line: str, options: tuple[str, ...]
) -> None:
    """The data of the user stay clean, also when the interpreter ends."""
    errors = open_errors()
    result = subprocess.run(
        [sys.executable, *options, "-c", UNWRITABLE.replace("LINE", line)],
        stdout=subprocess.PIPE,
        stderr=errors,
        timeout=LIMIT_S,
        check=False,
    )
    os.close(errors)
    assert (result.returncode, result.stdout) == (status, b"")


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize(
    ("encoding", "letter"), [("utf-8", b"\xc3\xbc"), ("ascii", b"\\xfc")]
)
def test_only_the_result_goes_to_the_kept_output(
    dry_run: bool, encoding: str, letter: bytes
) -> None:
    """At once, and with the bytes of a path as they are."""
    result = subprocess.run(
        [sys.executable, "-c", WITH_RESULT.replace("DRY_RUN", str(dry_run))],
        env={**os.environ, "PYTHONIOENCODING": encoding},
        capture_output=True,
        timeout=LIMIT_S,
        check=True,
    )
    assert (result.stdout, result.stderr) == (
        b"a \xff " + letter + b"\nb\n",
        b"devflow4qt: told\nline\n",
    )


@pytest.mark.parametrize(
    ("open_output", "status", "told"),
    [
        (
            full_disk,
            4,
            "devflow4qt: cannot write to standard output: No space left on device; "
            "make room, or lead it to another place\n",
        ),
        # Such as `head`, which has seen enough: the work goes on.
        (unread_pipe, 0, "devflow4qt: done\n"),
    ],
    ids=["full", "gone"],
)
def test_a_result_that_cannot_be_written(
    open_output: Callable[[], int], status: int, told: str
) -> None:
    kept = open_output()
    lines = 'Output().result("a"); Output().result("b"); last = "done"'
    result = subprocess.run(
        [sys.executable, "-c", UNWRITABLE.replace("LINE", lines)],
        stdout=kept,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        timeout=LIMIT_S,
        check=False,
    )
    os.close(kept)
    assert (result.returncode, result.stderr) == (status, told)


def test_too_many_open_files_to_keep_standard_output() -> None:
    script = UNWRITABLE.replace("keep_output()\n", "").replace("LINE", TOO_MANY_FILES)
    result = subprocess.run(
        [sys.executable, "-c", script],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=LIMIT_S,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        4,
        "",
        "devflow4qt: cannot keep standard output: Too many open files; "
        "allow more of them with ulimit -n, or close other programs\n",
    )


def test_a_stop_is_no_ordinary_error() -> None:
    with pytest.raises(Stopped), contextlib.suppress(Exception):
        raise Stopped(signal.SIGINT)


@pytest.mark.parametrize(
    ("path", "text"),
    [("a b/it's \xfc", "a b/it's \xfc"), ("a\tb", "'a\\tb'")],
    ids=["as it is", "one line"],
)
def test_a_path_in_a_message(path: str, text: str) -> None:
    assert (shown(path), shown(Path(path))) == (text, text)

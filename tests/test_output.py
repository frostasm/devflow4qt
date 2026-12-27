"""What the tool writes itself, and where."""

import os
import pty
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

import pytest

from devflow4qt import output
from devflow4qt.output import Output, Status, Stopped, ToolError, limit_writing
from tests.processes import LIMIT_S

NULL: int = Path(os.devnull).stat().st_rdev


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
    Output(dry_run=dry_run).failure("uv export", "error: one\n  two\n\n")
    Output(dry_run=dry_run).failure("uv lock", "")
    assert capsys.readouterr() == ("", "uv export\nerror: one\n  two\nuv lock\n")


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

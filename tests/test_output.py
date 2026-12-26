"""What the tool writes itself, and where."""

import os
import pty
import signal
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

import pytest

from devflow4qt.output import Output, Status, Stopped, ToolError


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
    null = Path(os.devnull).stat().st_rdev
    assert [os.fstat(stream.fileno()).st_rdev for stream in streams] == [null, null]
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

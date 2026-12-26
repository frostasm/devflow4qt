import argparse
import os
import pty
import runpy
import signal
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pytest

from devflow4qt import cli
from devflow4qt.cli import Handler, main
from devflow4qt.output import Output, Status, Stopped, ToolError

DISTRIBUTION = "devflow4qt"
COMMAND = "devflow4qt"
PACKAGE = "devflow4qt"
# The tool with one command that goes on writing, for tests with a real process.
CHATTER = """
import sys

from devflow4qt import cli


def chatter(arguments, project, output):
    for number in range(100_000):
        output.command(f"line {number}")
    return "done"


cli.COMMANDS = {"chatter": chatter}
cli.find_project = lambda start, named: start
raise SystemExit(cli.main(sys.argv[1:]))
"""


def put_command(
    monkeypatch: pytest.MonkeyPatch, command: Handler, project: Path | None = None
) -> None:
    """Make `build` a command of the test, in the current folder or in `project`."""
    monkeypatch.setattr(cli, "COMMANDS", {"build": command})
    monkeypatch.setattr(cli, "find_project", lambda start, named: project or start)


def done(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    return "done"


def never(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    pytest.fail("the command was started")


def test_without_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert capsys.readouterr().out.startswith(f"usage: {COMMAND}")


def test_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"])
    assert exit_info.value.code == 0
    assert "--version" in capsys.readouterr().out


@pytest.mark.scenario("cli", "Version")
def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"{COMMAND} {version(DISTRIBUTION)}\n"


def test_unknown_option_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--unknown"])
    assert exit_info.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_module_entry_point(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", [PACKAGE])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module(PACKAGE, run_name="__main__")
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.startswith(f"usage: {COMMAND}")


def test_a_command_gets_what_the_user_gave(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    seen = []

    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        seen.append((arguments.jobs, project, output))
        return "built"

    put_command(monkeypatch, command)
    monkeypatch.chdir(tmp_path)
    assert main(["build"]) == 0
    assert main(["build", "-j", "3", "--verbose", "--dry-run"]) == 0
    assert seen == [
        (None, tmp_path, Output()),
        (3, tmp_path, Output(verbose=True, dry_run=True)),
    ]
    assert capsys.readouterr() == ("", "devflow4qt: built\n" * 2)


@pytest.mark.parametrize(
    ("options", "named"), [([], None), (["--project", "a b"], Path("a b"))]
)
def test_the_search_starts_in_the_current_folder(
    options: list[str],
    named: Path | None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    searches = []

    def find(start: Path, name: Path | None) -> Path:
        searches.append((start, name))
        return start

    put_command(monkeypatch, done)
    monkeypatch.setattr(cli, "find_project", find)
    monkeypatch.chdir(tmp_path)
    assert main(["build", *options]) == 0
    assert searches == [(tmp_path, named)]


def test_a_project_in_another_folder_is_named_first(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        output.notice("working")
        return "done"

    (tmp_path / "src").mkdir()
    put_command(monkeypatch, command, project=tmp_path)
    monkeypatch.chdir(tmp_path / "src")
    assert main(["build"]) == 0
    assert capsys.readouterr().err == (
        f"devflow4qt: notice: project: {tmp_path}\n"
        "devflow4qt: notice: working\n"
        "devflow4qt: done\n"
    )


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ToolError("no Qt; install one", Status.MISSING), 3),
        (ToolError("no Qt; install one"), 1),
    ],
)
def test_a_failure_ends_with_its_status(
    error: ToolError,
    status: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        raise error

    put_command(monkeypatch, command)
    assert main(["build"]) == status
    assert capsys.readouterr() == ("", "devflow4qt: no Qt; install one\n")


def stopped(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    raise Stopped(signal.SIGTERM)


def test_a_stopped_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    put_command(monkeypatch, stopped)
    assert main(["build"]) == 1
    assert capsys.readouterr() == ("", "devflow4qt: stopped by SIGTERM\n")


def test_a_stopped_command_whose_terminal_is_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    put_command(monkeypatch, stopped)
    streams = []
    for name in ("stdout", "stderr"):
        reader, writer = pty.openpty()
        os.close(reader)
        streams.append(open(writer, "w", encoding="utf-8"))  # noqa: PTH123, SIM115
        monkeypatch.setattr(sys, name, streams[-1])
    assert main(["build"]) == 1
    for stream in streams:
        stream.close()


def test_an_unexpected_error_keeps_its_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        raise RuntimeError("a fault of the tool")

    put_command(monkeypatch, command)
    with pytest.raises(RuntimeError, match="a fault of the tool"):
        main(["build"])


@pytest.mark.parametrize(
    ("argv", "problem", "help_of"),
    [
        (["build", "--dry"], "--dry (did you mean --dry-run?)", "build"),
        (["build", "--verbos"], "--verbos (did you mean --verbose?)", "build"),
        (["build", "--proj=x"], "--proj=x (did you mean --project?)", "build"),
        (["build", "--jbos", "2"], "--jbos 2 (did you mean --jobs?)", "build"),
        (["--dry", "build"], "--dry (did you mean --dry-run?)", "build"),
        (["build", "--xyz"], "--xyz", "build"),
        (["build", "--ab"], "--ab", "build"),
        (["build", "dry"], "dry", "build"),
        (["build", "-"], "-", "build"),
        (["--vers"], "--vers (did you mean --version?)", ""),
    ],
)
def test_a_shortened_option_is_refused(
    argv: list[str],
    problem: str,
    help_of: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    put_command(monkeypatch, never)
    with pytest.raises(SystemExit) as exit_info:
        main(argv)
    assert exit_info.value.code == 2
    pointer = " ".join(filter(None, (COMMAND, help_of, "--help")))
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage: ")
    assert err.splitlines()[-1] == (
        f"devflow4qt: unrecognized arguments: {problem}; see {pointer}"
    )


@pytest.mark.parametrize("number", ["0", "-1", "x", "1.5"])
def test_jobs_need_a_number_of_one_or_more(
    number: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    put_command(monkeypatch, never)
    with pytest.raises(SystemExit) as exit_info:
        main(["build", "--jobs", number])
    assert exit_info.value.code == 2
    assert capsys.readouterr().err.splitlines()[-1] == (
        "devflow4qt: argument -j/--jobs: "
        f"N has to be a number of 1 or more, not '{number}'; see devflow4qt build --help"
    )


def test_without_a_command_nothing_is_started(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    put_command(monkeypatch, never)
    assert main([]) == 0
    assert capsys.readouterr().out.startswith(f"usage: {COMMAND}")


@pytest.mark.parametrize(
    ("options", "errors"),
    [(["--dry-run"], subprocess.PIPE), ([], subprocess.STDOUT)],
    ids=["output", "both"],
)
def test_a_closed_pipe_is_no_traceback(
    options: list[str], errors: int, tmp_path: Path
) -> None:
    script = tmp_path / "chatter.py"
    script.write_text(CHATTER, encoding="utf-8")
    with subprocess.Popen(
        [sys.executable, str(script), "chatter", *options],
        stdout=subprocess.PIPE,
        stderr=errors,
    ) as process:
        assert process.stdout is not None
        assert process.stdout.readline() == b"line 0\n"
        process.stdout.close()
        rest = process.stderr.read() if process.stderr else b""
        assert process.wait(timeout=30) == 1
    assert rest == b""


@pytest.mark.parametrize(
    ("argv", "closed"),
    [
        (["--help"], "stdout"),
        (["--version"], "stdout"),
        ([], "stdout"),
        (["--unknown"], "stderr"),
    ],
)
def test_help_into_a_closed_pipe_is_no_traceback(argv: list[str], closed: str) -> None:
    reader, writer = os.pipe()
    os.close(reader)
    streams = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, closed: writer}
    result = subprocess.run(
        [sys.executable, "-m", PACKAGE, *argv],
        check=False,
        timeout=30,
        stdout=streams["stdout"],
        stderr=streams["stderr"],
    )
    os.close(writer)
    captured = result.stderr if closed == "stdout" else result.stdout
    assert (result.returncode, captured) == (1, b"")

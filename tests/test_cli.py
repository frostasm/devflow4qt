import argparse
import errno
import os
import pty
import runpy
import signal
import subprocess
import sys
from collections.abc import Callable, Sequence
from importlib.metadata import version
from pathlib import Path

import pytest

from devflow4qt import cli
from devflow4qt.cli import Handler, main
from devflow4qt.output import (
    LostOutputError,
    Output,
    PassingError,
    Status,
    Stopped,
    ToolError,
)
from devflow4qt.process import NoAnswerError
from tests.support import Result, end, write_project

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
# The tool with one command that prints one line, about a path that is no UTF-8.
SPEAK = """
import sys

from devflow4qt import cli


def speak(arguments, project, output):
    output.command("cat a\\udcff")
    return "done"


cli.COMMANDS = {"speak": speak}
cli.find_project = lambda start, named: start
raise SystemExit(cli.main(sys.argv[1:]))
"""

# The tool with commands that write to standard output as a program does that they start.
LET_WRITE = """
import os
import sys

from devflow4qt import cli


def let_write(arguments, project, output):
    os.write(1, b"from a program\\n")
    return "done"


cli.COMMANDS = {"build": let_write, "run": let_write}
raise SystemExit(cli.main(sys.argv[1:]))
"""

# The tool with a command that has a result, and other lines beside it.
WITH_RESULT = """
import os
import sys

from devflow4qt import cli


def tell(arguments, project, output):
    os.write(1, b"from a program\\n")
    output.command("a command")
    output.result("src/a.cpp")
    return "done"


cli.COMMANDS = {"format": tell}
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
    assert capsys.readouterr() == (
        "",
        "devflow4qt: built\n"
        f"devflow4qt: detail: project {tmp_path} (the current folder)\n"
        "devflow4qt: built\n",
    )


def test_a_notice_about_the_project_is_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    folder = tmp_path / "a\nb"
    folder.mkdir()
    put_command(monkeypatch, done)
    monkeypatch.setattr("devflow4qt.cli.find_project", lambda start, name: folder)
    monkeypatch.chdir(tmp_path)
    assert main(["build"]) == 0
    line = f"devflow4qt: notice: project: {str(folder)!r}"
    assert capsys.readouterr().err.splitlines()[0] == line


@pytest.mark.parametrize("command", ["build", "run"])
def test_a_command_knows_whether_it_starts_a_program(
    command: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen = []

    def look(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        seen.append(output)
        return "done"

    monkeypatch.setattr(cli, "COMMANDS", {command: look})
    monkeypatch.setattr(cli, "find_project", lambda start, named: start)
    monkeypatch.chdir(tmp_path)
    assert main([command, "--dry-run"]) == 0
    assert seen == [Output(dry_run=True, starts_program=command == "run")]


@pytest.mark.parametrize(
    ("argv", "is_kept"),
    [(["run"], True), (["run", "--dry-run"], False), (["build"], False)],
    ids=["run", "dry run", "build"],
)
def test_standard_output_is_kept_for_a_program(
    argv: list[str], is_kept: bool, tmp_path: Path
) -> None:
    """Only a real run of a command that starts one keeps it, from its first line on."""
    (tmp_path / "CMakeLists.txt").write_text("project(demo)\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", LET_WRITE, *argv, "--project", str(tmp_path)],
        capture_output=True,
        timeout=30,
        check=False,
    )
    notice = f"devflow4qt: notice: project: {tmp_path}\n".encode()
    written = b"from a program\n"
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        b"" if is_kept else written,
        notice + (written if is_kept else b"") + b"devflow4qt: done\n",
    )


@pytest.mark.parametrize("options", [[], ["--dry-run"]], ids=["real", "dry run"])
def test_standard_output_has_only_the_result(
    options: list[str], tmp_path: Path
) -> None:
    """In a dry run too, where another command prints its commands there."""
    (tmp_path / "CMakeLists.txt").write_text("project(demo)\n", encoding="utf-8")
    argv = ["format", *options, "--project", str(tmp_path)]
    result = subprocess.run(
        [sys.executable, "-c", WITH_RESULT, *argv],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "src/a.cpp\n",
        f"devflow4qt: notice: project: {tmp_path}\n"
        "from a program\n"
        "a command\n"
        "devflow4qt: done\n",
    )


@pytest.mark.parametrize(
    ("argv", "paths"),
    [
        ([], None),
        (["--dry-run"], None),
        (["--"], []),
        (["--dry-run", "--"], []),
        (["a.cpp"], ["a.cpp"]),
        (["a.cpp", "--"], ["a.cpp"]),
        (["a.cpp", "--dry-run", "b c.cpp"], ["a.cpp", "b c.cpp"]),
        (
            ["a.cpp", "--", "-b.cpp", "--", "--dry-run"],
            ["a.cpp", "-b.cpp", "--", "--dry-run"],
        ),
        ([""], [""]),
        (["--", ""], [""]),
    ],
)
def test_the_paths_of_format(
    argv: list[str],
    paths: list[str] | None,
    monkeypatch: pytest.MonkeyPatch,
    tool: Callable[..., Result],
    tmp_path: Path,
) -> None:
    """Nothing behind `--` is an empty list, and not the whole project."""
    seen = []

    def look(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        seen.append(arguments.paths)
        return "done"

    write_project(tmp_path)
    monkeypatch.setattr(cli, "COMMANDS", {"format": look})
    assert end(tool("format", *argv, cwd=tmp_path)) == (0, "devflow4qt: done")
    assert seen == [paths]


@pytest.mark.parametrize(
    ("argv", "problem"),
    [
        (["--dry"], "--dry (did you mean --dry-run?)"),
        (["-a.cpp"], "-a.cpp (a PATH that begins with a dash stands behind --)"),
        (["a.cpp", "-"], "- (a PATH that begins with a dash stands behind --)"),
        (["-j", "2"], "-j (a PATH that begins with a dash stands behind --)"),
    ],
)
def test_what_format_does_not_know_is_refused(
    argv: list[str],
    problem: str,
    monkeypatch: pytest.MonkeyPatch,
    tool: Callable[..., Result],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(cli, "COMMANDS", {"format": never})
    assert end(tool("format", *argv, cwd=tmp_path)) == (
        2,
        f"devflow4qt: unrecognized arguments: {problem}; see devflow4qt format --help",
    )


@pytest.mark.parametrize(
    ("argv", "names"),
    [
        ([], ()),
        (["format", "--jobs", "2", "test"], ["format", "test"]),
        (["--", "format"], ["format"]),
    ],
)
def test_the_steps_of_check(
    argv: list[str],
    names: Sequence[str],
    monkeypatch: pytest.MonkeyPatch,
    tool: Callable[..., Result],
    tmp_path: Path,
) -> None:
    seen = []

    def look(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        seen.append(arguments.names)
        return "done"

    write_project(tmp_path)
    monkeypatch.setattr(cli, "COMMANDS", {"check": look})
    assert end(tool("check", *argv, cwd=tmp_path)) == (0, "devflow4qt: done")
    assert [tuple(given) for given in seen] == [tuple(names)]


@pytest.mark.parametrize(
    ("argv", "problem"),
    [
        (["format", "--dry"], "--dry (did you mean --dry-run?)"),
        # No step begins with a dash, so there is no advice about `--`.
        (["--lint"], "--lint"),
    ],
)
def test_what_check_does_not_know_is_refused(
    argv: list[str],
    problem: str,
    monkeypatch: pytest.MonkeyPatch,
    tool: Callable[..., Result],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(cli, "COMMANDS", {"check": never})
    assert end(tool("check", *argv, cwd=tmp_path)) == (
        2,
        f"devflow4qt: unrecognized arguments: {problem}; see devflow4qt check --help",
    )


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


def test_the_current_folder_is_gone(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    put_command(monkeypatch, never)
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    assert main(["build"]) == 2
    assert capsys.readouterr() == (
        "",
        "devflow4qt: the current folder is gone; "
        "change into the folder of the project\n",
    )


def test_the_folder_of_the_project_needs_a_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    put_command(monkeypatch, never)
    with pytest.raises(SystemExit) as exit_info:
        main(["build", "--project", ""])
    assert exit_info.value.code == 2
    assert capsys.readouterr().err.splitlines()[-1] == (
        "devflow4qt: argument --project: "
        "FOLDER must not be empty; see devflow4qt build --help"
    )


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


@pytest.mark.parametrize(
    ("error", "status", "last"),
    [
        (ToolError("no Qt", Status.MISSING), 0, "a real run would fail: no Qt"),
        (ToolError("no Qt"), 0, "a real run would fail: no Qt"),
        (
            PassingError("a file has changed"),
            0,
            "this dry run could not find out what a real run does: a file has changed",
        ),
        (
            NoAnswerError("no answer"),
            0,
            "this dry run could not find out what a real run does: no answer",
        ),
        (ToolError("wrong", Status.WRONG), 2, "wrong"),
        (LostOutputError("no room"), 1, "no room"),
    ],
    ids=["missing", "failed", "passing", "no answer", "wrong", "output"],
)
def test_a_dry_run_that_cannot_go_on(
    error: ToolError,
    status: int,
    last: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        raise error

    put_command(monkeypatch, command)
    assert main(["build", "--dry-run"]) == status
    assert capsys.readouterr() == ("", f"devflow4qt: {last}\n")


@pytest.mark.parametrize("options", [[], ["--dry-run"]], ids=["real", "dry run"])
def test_standard_output_that_cannot_be_kept(
    options: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A dry run cannot give its own answer then."""

    def no_more(number: int) -> int:
        raise OSError(errno.EMFILE, os.strerror(errno.EMFILE))

    monkeypatch.chdir(write_project(tmp_path / "demo"))
    with monkeypatch.context() as patch:
        patch.setattr(os, "dup", no_more)
        status = main(["format", *options, "--"])
    assert (status, *capsys.readouterr()) == (
        1,
        "",
        "devflow4qt: cannot keep standard output: Too many open files; allow more of "
        "them with ulimit -n, or close other programs\n",
    )


def stopped(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    raise Stopped(signal.SIGTERM, "; still running: net")


def test_a_stopped_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    put_command(monkeypatch, stopped)
    assert main(["build"]) == 1
    last = "devflow4qt: stopped by SIGTERM; still running: net\n"
    assert capsys.readouterr() == ("", last)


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
        (["build", "--xyz"], "--xyz", "build"),
        (["build", "--ab"], "--ab", "build"),
        (["build", "dry"], "dry", "build"),
        (["build", "-"], "-", "build"),
        (["--vers"], "--vers (did you mean --version?)", ""),
        # argparse takes each word that begins so for `-h`, and the run ends with 0.
        (["build", "-help"], "-help (did you mean -h?)", "build"),
        (["build", "-hj2"], "-hj2 (did you mean -h?)", "build"),
        (["build", "-h=2"], "-h=2 (did you mean -h?)", "build"),
        (["build", "-h 2"], "-h 2 (did you mean -h?)", "build"),
        (["-host"], "-host (did you mean -h?)", ""),
    ],
)
def test_what_only_resembles_an_option_is_refused(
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


@pytest.mark.parametrize(
    ("argv", "early", "option"),
    [
        (["--verbose", "build"], "--verbose", "--verbose"),
        (["--verbose", "build", "--jobs", "2"], "--verbose", "--verbose"),
        (["--dry", "build"], "--dry", "--dry-run"),
        (["--jbos=2", "build"], "--jbos=2", "--jobs N"),
        (["--xyz", "--dry-run", "build"], "--dry-run", "--dry-run"),
        # The parser would take the value for the command.
        (["-j", "2", "build"], "-j", "-j N"),
        (["-j2", "build"], "-j2", "-j N"),
        (["--project", "src", "build"], "--project", "--project FOLDER"),
    ],
)
def test_an_option_before_the_command_is_refused(
    argv: list[str],
    early: str,
    option: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    put_command(monkeypatch, never)
    with pytest.raises(SystemExit) as exit_info:
        main(argv)
    assert exit_info.value.code == 2
    out, err = capsys.readouterr()
    assert (out, err.splitlines()[-1]) == (
        "",
        f"devflow4qt: {early} belongs after the command, "
        f"as in devflow4qt build {option}; see devflow4qt build --help",
    )


@pytest.mark.parametrize("option", ["-h", "--help"])
def test_the_help_of_a_command(
    option: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    put_command(monkeypatch, never)
    with pytest.raises(SystemExit) as exit_info:
        main(["build", "--unknown", option])
    assert exit_info.value.code == 0
    out, err = capsys.readouterr()
    assert (out.partition(" [-h]")[0], err) == ("usage: devflow4qt build", "")


@pytest.mark.parametrize(
    ("argv", "start"),
    [
        (["-h", "build"], "usage: "),
        (["--help", "build"], "usage: "),
        (["--version", "--dry", "build"], "devflow4qt "),
    ],
)
def test_help_and_version_win_over_what_follows(
    argv: list[str],
    start: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    put_command(monkeypatch, never)
    with pytest.raises(SystemExit) as exit_info:
        main(argv)
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.startswith(start)


def test_an_unknown_command_after_an_option(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    put_command(monkeypatch, never)
    with pytest.raises(SystemExit) as exit_info:
        main(["--verbose", "compile"])
    assert exit_info.value.code == 2
    assert "invalid choice: 'compile'" in capsys.readouterr().err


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
@pytest.mark.parametrize("unbuffered", ["", "1"], ids=["buffered", "unbuffered"])
def test_help_into_a_closed_pipe_is_no_traceback(
    argv: list[str], closed: str, unbuffered: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONUNBUFFERED", unbuffered)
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


def redirected(
    argv: list[str], redirection: str = ""
) -> subprocess.CompletedProcess[bytes]:
    """Run the tool with the command `speak` as a process of its own."""
    start = f'exec "$0" "$@" {redirection}'
    return subprocess.run(
        ["sh", "-c", start, sys.executable, "-c", SPEAK, *argv],
        capture_output=True,
        timeout=30,
        check=False,
    )


FULL_OUTPUT = (
    b"devflow4qt: cannot write to standard output: No space left on device; "
    b"make room, or lead it to another place\n"
)
FULL_ERROR = FULL_OUTPUT.replace(b"standard output", b"standard error")
SPOKEN = b"cat a\xff\n"
DONE = b"devflow4qt: done\n"


@pytest.mark.parametrize("unbuffered", ["", "1"], ids=["buffered", "unbuffered"])
@pytest.mark.parametrize(
    ("argv", "redirection", "output"),
    [
        (["--help"], ">/dev/full", (b"", FULL_OUTPUT)),
        (["--version"], ">/dev/full", (b"", FULL_OUTPUT)),
        ([], ">/dev/full", (b"", FULL_OUTPUT)),
        (["--unknown"], "2>/dev/full", (FULL_ERROR, b"")),
        (["speak"], "2>/dev/full", (FULL_ERROR, b"")),
        (["speak", "--dry-run"], ">/dev/full", (b"", FULL_OUTPUT)),
        (["speak", "--dry-run"], "2>/dev/full", (SPOKEN + FULL_ERROR, b"")),
        (["speak"], ">/dev/full 2>&1", (b"", b"")),
    ],
)
def test_a_full_disk_is_a_failure(
    argv: list[str],
    redirection: str,
    output: tuple[bytes, bytes],
    unbuffered: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PYTHONUNBUFFERED", unbuffered)
    result = redirected(argv, redirection)
    assert (result.stdout, result.stderr) == output
    assert result.returncode == 1


@pytest.mark.parametrize(
    ("argv", "output", "errors"),
    [
        (["--version"], f"{COMMAND} {version(DISTRIBUTION)}\n".encode(), b""),
        (["speak"], b"", SPOKEN + DONE),
        (["speak", "--dry-run"], SPOKEN, DONE),
    ],
)
@pytest.mark.parametrize("closed", ["<&-", ">&-", "2>&-", "<&- >&-", "<&- >&- 2>&-"])
def test_a_closed_stream_is_no_traceback(
    argv: list[str], output: bytes, errors: bytes, closed: str
) -> None:
    result = redirected(argv, closed)
    streams = closed.split()
    assert result.stdout == (b"" if ">&-" in streams else output)
    assert result.stderr == (b"" if "2>&-" in streams else errors)
    assert result.returncode == 0


@pytest.mark.parametrize(
    ("options", "output"),
    [
        ([], (b"", SPOKEN + DONE)),
        (["--dry-run"], (SPOKEN, DONE)),
    ],
)
def test_a_printed_command_keeps_the_bytes_of_a_path(
    options: list[str],
    output: tuple[bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # As in a locale such as de_DE.UTF-8; in others Python is less strict.
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8:strict")
    result = redirected(["speak", *options])
    assert (result.stdout, result.stderr) == output


def test_a_letter_that_the_encoding_lacks_is_escaped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "ascii")
    result = redirected(["\u00fc"])
    assert result.returncode == 2
    assert b"invalid choice: '\\xfc'" in result.stderr.splitlines()[-1]

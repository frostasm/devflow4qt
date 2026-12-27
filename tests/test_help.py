"""The help of the tool and of its commands: all that a user needs, without documents."""

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Callable
from importlib.metadata import metadata
from pathlib import Path

import pytest

from devflow4qt.cli import COMMANDS, OWN, build_parser
from devflow4qt.output import Status
from tests.support import (
    BROKEN,
    ISOLATED,
    NOTED_TESTS,
    STEP,
    Result,
    cmake_lines,
    fake_qt,
    write_project,
)

type Tool = Callable[..., Result]

HELPED = [(), *((name,) for name in COMMANDS)]
# With this mark for the command whose examples cannot work yet.
WITH_EXAMPLES = [
    pytest.param(
        command,
        marks=pytest.mark.xfail(reason="format does nothing yet")
        if command == ("format",)
        else (),
    )
    for command in HELPED
]


def examples(text: str) -> list[str]:
    """Return the command lines of the part `examples` of a help."""
    part = text.partition("\nexamples")[2]
    # A command is indented by two spaces, and can begin with a variable.
    return [line[2:] for line in part.splitlines() if re.match(r"  \S", line)]


def descriptions(text: str) -> dict[str, str]:
    """Return what a help says about each argument, by the words that name it.

    An argument is described by its line, which begins at two spaces, and by the lines
    below that are indented more.
    """
    arguments = text.partition("\nexit status:")[0]
    found: dict[str, str] = {}
    for block in re.findall(r"^  (\S.*(?:\n    .*)*)$", arguments, re.MULTILINE):
        names = block.partition("\n")[0].split("  ")[0]
        for word in re.split(r"[ ,]+", names):
            # Behind an option, NAME is its value and not an argument of its own.
            found.setdefault(word, " ".join(block.split()))
    return found


def parser_of(command: tuple[str, ...]) -> argparse.ArgumentParser:
    parser = build_parser()
    return parser.commands[command[0]] if command else parser


@pytest.mark.scenario("cli", "Overview")
def test_the_overview(tool: Tool, tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    # Outside of a project and without uv.
    asked = tool("--help", cwd=empty, env={"PATH": ""})
    bare = tool(cwd=empty, env={"PATH": ""})
    assert (asked.status, asked.err) == (0, "")
    assert bare == asked
    assert list(empty.iterdir()) == []
    assert "devflow4qt run" in examples(asked.out)
    summary = metadata("devflow4qt")["Summary"]
    assert summary in " ".join(asked.out.split())
    # The lines below the one that describes COMMAND itself.
    listed = asked.out.partition("\n  COMMAND ")[2].partition("\n\n")[0]
    listed = listed.partition("\n")[2]
    assert re.findall(r"^    (\S+) +(.+)$", listed, re.MULTILINE) == [
        (name, OWN[name].summary) for name in COMMANDS
    ]
    # Who has seen that a build can remove files wants to know who removes a folder.
    assert "It never removes a build folder" in " ".join(asked.out.split())
    statuses = asked.out.partition("\nexit status:\n")[2].partition("\n\n")[0]
    assert re.findall(r"^  (\d)  \S", statuses, re.MULTILINE) == [
        str(status.value) for status in Status
    ]


@pytest.mark.parametrize("command", HELPED)
@pytest.mark.scenario("cli", "Nothing is left out")
def test_nothing_is_left_out(
    command: tuple[str, ...], tool: Tool, tmp_path: Path
) -> None:
    said = descriptions(tool(*command, "--help", cwd=tmp_path).out)
    for action in parser_of(command)._actions:
        names = action.option_strings or str(action.metavar).split()
        for name in names:
            assert name in said, f"{name} is not described"
            text = said[name]
            if action.default is argparse.SUPPRESS:  # as for --help
                continue
            assert "(default: " in text, name
            if action.default is False:
                assert "(default: off)" in text, name
            if isinstance(action.default, str):
                assert f"(default: {action.default})" in text, name
            if action.default == []:
                assert "(default: none)" in text, name
            for choice in action.choices or ():
                assert choice in text.split(), f"{name}: {choice}"


@pytest.mark.parametrize(
    ("command", "argument", "allowed"),
    [
        ("build", "--preset", "dev (a Debug build), release (a Release build) or asan"),
        ("build", "-j", "N of 1 or more"),
        ("build", "-D", "NAME=VALUE"),
        ("test", "NAME", "the whole name of a test"),
        ("test", "NAME", "(default: all tests)"),
        ("test", "--label", "with exactly this label"),
        ("test", "--label", "one that begins with a dash as --label=-x"),
    ],
)
def test_the_allowed_values(
    command: str, argument: str, allowed: str, tool: Tool, tmp_path: Path
) -> None:
    """What the parser does not know as a choice."""
    said = descriptions(tool(command, "--help", cwd=tmp_path).out)
    assert allowed in said[argument]


def test_what_differs_in_the_options_of_format(tool: Tool, tmp_path: Path) -> None:
    said = descriptions(tool("format", "--help", cwd=tmp_path).out)
    assert "paths of the files that a real run would replace" in said["--dry-run"]
    assert {"-h", "--project", "--dry-run", "--verbose"} <= said.keys()
    assert said.keys().isdisjoint({"-j", "--jobs"})


@pytest.mark.parametrize("command", HELPED)
def test_every_help_has_the_statuses_and_an_example(
    command: tuple[str, ...], tool: Tool, tmp_path: Path
) -> None:
    text = tool(*command, "--help", cwd=tmp_path).out
    for status in Status:
        assert re.search(rf"^  {status.value}  \S", text, re.MULTILINE), status
    assert examples(text)


@pytest.mark.parametrize("command", HELPED)
def test_a_help_fits_a_terminal(
    command: tuple[str, ...], tool: Tool, tmp_path: Path
) -> None:
    text = tool(*command, "--help", cwd=tmp_path, env={"COLUMNS": "80"}).out
    assert [line for line in text.splitlines() if len(line) > 79] == []


@pytest.mark.scenario("run", "Help")
def test_what_the_help_of_run_names(tool: Tool, tmp_path: Path) -> None:
    text = tool("run", "--help", cwd=tmp_path).out
    described = " ".join(text.partition("\npositional arguments:")[0].split())
    assert " -- " in described
    assert "QT_QPA_PLATFORM=offscreen" in described
    assert "UBSAN_OPTIONS=halt_on_error=1" in described
    assert any(" run app -- " in line for line in examples(text))


@pytest.mark.parametrize("command", HELPED)
def test_only_run_ends_with_the_status_of_a_program(
    command: tuple[str, ...], tool: Tool, tmp_path: Path
) -> None:
    text = tool(*command, "--help", cwd=tmp_path).out
    statuses = text.partition("\nexit status:\n")[2].partition("\n\n")[0]
    line = "  after the start of the program, the status is that of the program"
    assert (statuses.splitlines()[-1] == line) is (command == ("run",))


def paste(line: str, project: Path, programs_home: Path) -> int:
    """Run a line of a help in a shell, as a user pastes it, and return its status."""
    scripts = Path(sys.executable).parent  # there is the command `devflow4qt`
    env = {
        **os.environ,
        "PATH": f"{scripts}:{os.environ['PATH']}",
        "XDG_DATA_HOME": str(programs_home),
    }
    return subprocess.run(
        ["sh", "-c", line], cwd=project, env=env, capture_output=True, check=False
    ).returncode


@pytest.mark.parametrize("command", WITH_EXAMPLES)
def test_the_examples_work_when_pasted(
    command: tuple[str, ...],
    tool: Tool,
    home: Path,
    programs_home: Path,
    tmp_path: Path,
) -> None:
    lines = examples(tool(*command, "--help", cwd=tmp_path).out)
    assert lines
    fake_qt(home / "Qt/6.8.3/gcc_64", "6.8.3")  # an example names it
    # The tests that an example names, with their label.
    tests = "".join(f"noted_test({name} LABELS quick)\n" for name in ("io", "net"))
    body = f"{ISOLATED}find_package(Qt6 QUIET)\n{STEP}{NOTED_TESTS}{tests}"
    languages, files = "NONE", {}
    if command in ((), ("run",)):  # they start the only program, and name it `app`
        body += "add_executable(app app.c)\n"
        languages, files = "C", {"app.c": "int main(void) { return 0; }\n"}
    for number, line in enumerate(lines):
        folder = tmp_path / str(number)
        project = write_project(folder, body, languages=languages, files=files)
        assert paste(line, project, programs_home) == 0, line


@pytest.mark.parametrize(("body", "status"), [(STEP, 0), (BROKEN, 1)])
def test_the_example_that_saves_a_run(
    body: str,
    status: int,
    tool: Tool,
    programs_home: Path,
    tmp_path: Path,
) -> None:
    lines = examples(tool("build", "--help", cwd=tmp_path).out)
    (line,) = [line for line in lines if "build.log" in line]
    project = write_project(tmp_path / "demo", body)
    assert paste(line, project, programs_home) == status
    text = (project / "build.log").read_text(encoding="utf-8")
    saved = text.splitlines()
    assert " -B build/dev " in cmake_lines(text)[0]
    assert saved[-1].startswith("devflow4qt: ")
    said = "CMake Error" if status else "-- Configuring done"
    assert any(line.startswith(said) for line in saved)

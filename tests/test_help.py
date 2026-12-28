"""The help of the tool and of its commands: all that a user needs, without documents."""

import argparse
import os
import re
import subprocess
import sys
import textwrap
from importlib.metadata import metadata
from pathlib import Path

import pytest

from devflow4qt.check_result import Step
from devflow4qt.cli import COMMANDS, OWN, build_parser
from devflow4qt.output import Status
from tests.samples_check import PLAIN, WHOLE
from tests.samples_format import (
    CPP,
    CPP_DONE,
    HEAD,
    NO_PROJECT,
    SETTINGS,
    Tool,
)
from tests.support import (
    BROKEN,
    ISOLATED,
    NOTED_TESTS,
    STEP,
    cmake_lines,
    fake_qt,
    git,
    git_project,
    write_project,
)

HELPED = [(), *((name,) for name in COMMANDS)]


def examples(text: str) -> list[str]:
    """Return the command lines of the part `examples` of a help.

    A line that goes on behind a backslash is joined, as a shell reads it.
    """
    part = text.partition("\nexamples")[2].replace("\\\n", "")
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
    for command in ("run", "check", "format", "hook pre-push"):
        assert f"devflow4qt {command}" in examples(asked.out)
    # What the tool installs for itself.
    about = " ".join(asked.out.split())
    for program in ("CMake", "Ninja", "clang-format", "gersemi", "clang-tidy"):
        assert program in about.partition(" with uv ")[0], program
    summary = metadata("devflow4qt")["Summary"]
    assert summary in " ".join(asked.out.split())
    # The lines below the one that describes COMMAND itself.
    listed = asked.out.partition("\n  COMMAND ")[2].partition("\n\n")[0]
    listed = listed.partition("\n")[2]
    assert re.findall(r"^    (\S+) +(.+)$", listed, re.MULTILINE) == [
        (name, OWN[name].summary) for name in COMMANDS
    ]
    # Who has seen that a build can remove files wants to know who removes a folder.
    assert (
        "Only check and hook empty build folders, their own ones in build/check and "
        "build/pre-push. The tool never removes a build folder: delete one that you do "
        "not need any more."
    ) in about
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


@pytest.mark.parametrize("command", ["build", "test", "run", "check", "hook"])
def test_the_programs_that_get_the_jobs(
    command: str, tool: Tool, tmp_path: Path
) -> None:
    said = descriptions(tool(command, "--help", cwd=tmp_path).out)["--jobs"]
    default = "as CMake and CTest decide"
    if command in ("check", "hook"):
        default = (
            "as CMake and CTest decide, and for clang-tidy the value of "
            "CMAKE_BUILD_PARALLEL_LEVEL or the number of processors"
        )
    assert said.endswith(f" (default: {default})")


def test_what_the_help_of_check_says(tool: Tool, tmp_path: Path) -> None:
    """The points of the requirement; code of others has a test in `test_checking_all.py`."""
    text = tool("check", "--help", cwd=tmp_path).out
    said = " ".join(text.partition("\npositional arguments:")[0].split())
    for sentence in (
        "A run of all steps builds the project twice from nothing, also after one that "
        "failed or was stopped",
        "Only after a build that has failed or could not run, test, asan and clang-tidy do "
        "not run.",
        "CXXFLAGS, GTEST_FILTER and other variables of the caller that could hide an error "
        "do not count.",
        "Every finding counts, unless its WarningsAsErrors names those that do.",
        "a preset asan has to name its sanitizers itself.",
        "The next run removes everything in them, also your changes in the sources of a "
        "library that CMake has fetched there.",
        'the commands "build", "test" and "format", and those that a failed check prints',
        "let a CI name all steps that it expects",
        "a named step that would be left out is an error",
    ):
        assert sentence in said, sentence
    names = " ".join(step.value for step in Step)
    assert f"devflow4qt check {names}" in examples(text)


def test_the_help_of_check_names_every_step(tool: Tool, tmp_path: Path) -> None:
    text = tool("check", "--help", cwd=tmp_path).out
    said = descriptions(text)
    for step in Step:
        assert re.search(rf"^  {step.value} +\S", text, re.MULTILINE), step
        assert re.search(rf"\b{step.value}\b", said["STEP"]), step
    # What switches on a step that a project does not have by itself.
    described = text.partition("\npositional arguments:")[0]
    for name in (".clang-format", ".gersemirc", ".clang-tidy", "enable_testing()"):
        assert name in described, name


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


def paste(
    line: str, project: Path, programs_home: Path
) -> subprocess.CompletedProcess[str]:
    """Run a line of a help in a shell, as a user pastes it."""
    scripts = Path(sys.executable).parent  # there is the command `devflow4qt`
    env = {
        **os.environ,
        "PATH": f"{scripts}:{os.environ['PATH']}",
        "XDG_DATA_HOME": str(programs_home),
    }
    return subprocess.run(
        ["sh", "-c", line],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("command", HELPED)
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
        if "devflow4qt format" in line:  # it needs a repository, and settings
            sources = {"src/a.cpp": CPP}
            project = git_project(folder, {**SETTINGS, **sources})
            (project / "src/new.cpp").write_text("int  b ;\n", encoding="utf-8")
        elif "devflow4qt check" in line:  # a CI names every step
            project = git_project(folder, WHOLE)
        elif "devflow4qt hook" in line:  # without settings it has nothing to look at
            project = git_project(folder, PLAIN)
        else:
            project = write_project(folder, body, languages=languages, files=files)
        run = paste(line, project, programs_home)
        assert run.returncode == 0, f"{line}\n{run.stderr}"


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
    assert paste(line, project, programs_home).returncode == status
    text = (project / "build.log").read_text(encoding="utf-8")
    saved = text.splitlines()
    assert " -B build/dev " in cmake_lines(text)[0]
    assert saved[-1].startswith("devflow4qt: ")
    said = "CMake Error" if status else "-- Configuring done"
    assert any(line.startswith(said) for line in saved)


def test_what_the_help_of_format_says(tool: Tool, tmp_path: Path) -> None:
    """The sentences of the requirement, and the names that the documents list."""
    text = tool("format", "--help", cwd=tmp_path).out
    said = " ".join(text.partition("\npositional arguments:")[0].split())
    interface = Path(__file__).parents[1] / "docs/project-interface.md"
    table = interface.read_text(encoding="utf-8")
    rows = re.findall(r"^\| (?:C and C\+\+|CMake) \| (`.+?) \|", table, re.MULTILINE)
    names = [name for row in rows for name in re.findall(r"`([^`]+)`", row)]
    assert len(rows) == 2
    for name in names:
        assert name in said.split(), name
    assert "QML files do not count" in said
    assert "Files of others count too, when git tracks them." in said
    assert (
        'To leave a folder out, put a .clang-format with "DisableFormat: true" and a '
        '.gersemirc with "disable_formatting: true" into it.'
    ) in said
    assert "It needs git, unless you name only files." in said
    assert '"clang-format==18.1.8", and run uv lock' in said
    assert "Without a PATH the whole project counts" in said
    assert "definitions: [cmake/functions.cmake]" in said
    assert (
        "name them in a .clang-format-ignore beside your .clang-format; clang-format knows "
        "it from version 18 on."
    ) in said
    assert "Do not edit files meanwhile" in said
    assert "format does not check the code" in said
    assert (
        "--dry-run is no check: it ends with 0 also when files would change or cannot be "
        'formatted. The check that fails then is "devflow4qt check format".'
    ) in said


@pytest.mark.scenario("format", "Changed files")
def test_the_line_of_the_help_for_changed_files(
    tool: Tool, home: Path, programs_home: Path, tmp_path: Path
) -> None:
    text = tool("format", "--help", cwd=tmp_path).out
    (line,) = [line for line in examples(text) if "git " in line]
    old = "int  old ;\n"
    committed = {
        "src/changed.cpp": old,
        "src/staged file.cpp": old,
        "src/removed.cpp": old,
        "src/untouched.cpp": old,
    }
    repository = git_project(
        tmp_path / "all",
        {
            **SETTINGS,
            ".gitignore": "gen/\n",
            "CMakeLists.txt": NO_PROJECT,
            "apps/editor/CMakeLists.txt": HEAD,
            **{f"apps/editor/{name}": code for name, code in committed.items()},
            "lib/other.cpp": old,
        },
    )
    project = repository / "apps/editor"
    # A new file that git ignores, and one outside of the project: both stay.
    left = ("gen/ignored.cpp", "../../lib/other.cpp", "src/untouched.cpp")
    changed = ("src/changed.cpp", "src/staged file.cpp", "src/new file.cpp")
    (project / "gen").mkdir()
    for name in (*changed, "gen/ignored.cpp", "../../lib/other.cpp"):
        (project / name).write_text(CPP, encoding="utf-8")
    git(project, "add", "src/staged file.cpp")
    (project / "src/removed.cpp").unlink()
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", "."],
        cwd=project,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert status.splitlines() == [
        " M apps/editor/src/changed.cpp",
        " D apps/editor/src/removed.cpp",
        'M  "apps/editor/src/staged file.cpp"',
        '?? "apps/editor/src/new file.cpp"',
    ]
    before = {name: (project / name).read_text(encoding="utf-8") for name in left}
    run = paste(line, project, programs_home)
    assert (run.returncode, run.stdout) == (
        0,
        "src/changed.cpp\nsrc/new file.cpp\nsrc/staged file.cpp\n",
    ), run.stderr
    assert run.stderr.splitlines()[-1] == "devflow4qt: formatted 3 of 3 files"
    for name in changed:
        assert (project / name).read_text(encoding="utf-8") == CPP_DONE, name
    for name, code in before.items():
        assert (project / name).read_text(encoding="utf-8") == code, name
    assert not (project / "src/removed.cpp").exists()


def test_what_the_help_of_hook_says(tool: Tool, tmp_path: Path) -> None:
    """The points of the requirement, and what somebody needs after a refusal."""
    text = tool("hook", "--help", cwd=tmp_path).out
    described = text.partition("\npositional arguments:")[0]
    said = " ".join(described.split())
    for sentence in (
        "prek install",
        "A file without them is left out and refuses nothing",
        "git ls-remote https://github.com/frostasm/devflow4qt",
        'the last line that begins with "devflow4qt:" says why and what helps',
        "The hook can empty this folder in any run, and you can delete it at any time when "
        "no hook is running.",
        "prek and pre-commit can take changes that are not staged out of your files until "
        "the hooks have ended. Do not edit files meanwhile: what you save can be lost.",
        "SKIP=devflow4qt-pre-push git push",
        "prek refuses the push when SKIP names every hook of the project",
        '"git push --no-verify" leaves out every hook for a push, also that of Git LFS, '
        "without which the files of LFS are not sent.",
        "prek run --hook-stage pre-push devflow4qt-pre-push",
    ):
        assert sentence in said, sentence
    # What is not there yet has no place in it.
    assert "setup hooks" not in said


def test_the_readme_has_the_configuration_of_the_help(
    tool: Tool, tmp_path: Path
) -> None:
    readme = Path(__file__).parents[1] / "README.md"
    (block,) = re.findall(
        r"^```yaml\n(.+?)^```$",
        readme.read_text(encoding="utf-8"),
        re.MULTILINE | re.DOTALL,
    )
    text = tool("hook", "--help", cwd=tmp_path).out
    assert f"\n\n{textwrap.indent(block, '  ')}\n" in text

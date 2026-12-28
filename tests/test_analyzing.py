"""The step `clang-tidy` of `check`: its sources, its findings, its output and its end.

One small project is built once with plain CMake. A test changes its sources and settings,
which needs no new build, because clang-tidy reads the sources themselves.
"""

import argparse
import itertools
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from devflow4qt import analyzing
from devflow4qt.analyzing import ClangTidyPart, how_many_at_once, summary
from devflow4qt.at_once import at_once
from devflow4qt.build import Ready
from devflow4qt.build_choice import Build
from devflow4qt.check_builds import Builds
from devflow4qt.check_folders import held
from devflow4qt.check_result import Step
from devflow4qt.check_step import LeftOutError, Part
from devflow4qt.compile_commands import COPY_FOLDER
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.presets import Preset
from devflow4qt.process import Command
from devflow4qt.programs import CLANG_TIDY, Program
from devflow4qt.suggest import Arguments
from tests.processes import (
    LIMIT_S,
    REQUESTS,
    marked,
    started,
    unique_mark,
    wait_until,
)
from tests.support import (
    git,
    git_project,
    notices,
    paste,
    plain_cmake,
    with_other_tidy,
)

PLAIN: Final = Output()
STRICT: Final = Path("build/check/strict-gcc")
SETTINGS: Final = ".clang-tidy"
NULLPTR: Final = "modernize-use-nullptr"
ELSE: Final = "readability-else-after-return"
CHECKS: Final = f"Checks: '-*,{NULLPTR}'\n"
BOTH_CHECKS: Final = f"Checks: '-*,{NULLPTR},{ELSE}'\n"
NO_CHECKS: Final = "Checks: '-*'\n"
# What the first check finds, and the same corrected.
ZERO: Final = "inline int *{name}() {{ return 0; }}\n"
CORRECTED: Final = "inline int *{name}() {{ return nullptr; }}\n"
# What the second check finds.
AFTER_RETURN: Final = """\
int {name}(int c) {{
  if (c)
    return 1;
  else
    return 2;
}}
"""
CMAKE: Final = """\
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
configure_file(made.h.in made/made.h COPYONLY)
option(WITH_EXAMPLES "build the example" OFF)
add_library(demo STATIC src/a.cpp src/b.cpp src/c.cpp third_party/t.cpp)
target_include_directories(demo PRIVATE src third_party ${CMAKE_BINARY_DIR}/made)
if(WITH_EXAMPLES)
    target_sources(demo PRIVATE examples/e.cpp)
endif()
"""
FILES: Final = {
    ".gitignore": "/build/\n",
    "made.h.in": ZERO.format(name="made"),
    "src/a.h": CORRECTED.format(name="head"),
    "src/a.cpp": '#include "a.h"\n',
    "src/b.cpp": '#include "a.h"\n',
    "src/c.cpp": "int c;\n",
    "third_party/t.cpp": ZERO.format(name="t"),
    "third_party/t.h": ZERO.format(name="other"),
    "examples/e.cpp": ZERO.format(name="e"),
}
# The help behind each failure.
CORRECT: Final = "correct what is shown above"
SWITCH_OFF: Final = f"{CORRECT}, or switch a check off in .clang-tidy"
VERSION: Final = "with clang-tidy 23.1.8"

# The tool with a command that only does this step, for `started()`.
PROCESS: Final = """
import sys

sys.path.insert(0, sys.argv.pop(1))
from devflow4qt import cli
from tests import test_analyzing

cli.COMMANDS = {"tidy": test_analyzing.tidy}
raise SystemExit(cli.main(["tidy", *sys.argv[1:]]))
"""


class Ended(NamedTuple):
    """How the step has ended, and what it has printed."""

    has_passed: bool
    text: str
    out: str
    err: str


class Demo:
    """The project of a test, whose build is there."""

    def __init__(self, folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.folder = folder
        self.builds = Builds(folder, Arguments("check"), PLAIN)
        self._capsys = capsys

    def write(self, name: str, text: str) -> Path:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def part(self, *, output: Output, jobs: int | None = 2) -> ClangTidyPart:
        self.builds.strict = ready(self.folder)
        return ClangTidyPart(self.folder, jobs, self.builds, output)

    def prepared(self, output: Output = PLAIN, jobs: int | None = 2) -> Part:
        part = self.part(output=output, jobs=jobs)
        part.choose()
        part.prepare()
        return part

    def run(
        self,
        output: Output = PLAIN,
        jobs: int | None = 2,
        folder: Path = STRICT,
        preset: Preset | None = None,
    ) -> Ended:
        """Do the whole step as `check` does it, with a folder that was emptied before."""
        shutil.rmtree(self.folder / folder / COPY_FOLDER, ignore_errors=True)
        part = self.prepared(output, jobs)
        self.builds.strict = ready(self.folder, folder, preset)
        try:
            with held(self.folder, output) as folders:
                text, has_passed = part.run(folders), True
        except ToolError as error:
            text, has_passed = str(error), False
        return Ended(has_passed, text, *self._capsys.readouterr())


def ready(project: Path, place: Path = STRICT, preset: Preset | None = None) -> Ready:
    """Return what the step `build` leaves behind after a success."""
    return Ready(
        given=Arguments("check"),
        chosen=Build(project, place, preset=preset),
        cmake=Program("cmake", "", Path("cmake"), ""),
        lock=None,
        building=Command(("cmake", "--build", str(place)), project),
        build_type="Release",
        model=None,
        keeps_settings=False,
        described=str(place),
        last="",
    )


def tidy(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    """Do the step as a command of its own."""
    builds = Builds(project, Arguments("check"), output)
    part = ClangTidyPart(project, arguments.jobs, builds, output)
    part.choose()
    part.prepare()
    builds.strict = ready(project)
    with held(project, output) as folders:
        return part.run(folders)


def build(
    programs: Mapping[str, Program], project: Path, *options: str, place: Path = STRICT
) -> None:
    """Build a project as the step `build` does it, with plain CMake."""
    release = "-DCMAKE_BUILD_TYPE=Release"
    answer = plain_cmake(
        programs, project, "-G", "Ninja", release, *options, folder=str(place)
    )
    assert answer.returncode == 0, answer.stderr
    subprocess.run(
        [programs["cmake"].path, "--build", place],
        cwd=project,
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="module")
def built(
    programs: dict[str, Program], tmp_path_factory: pytest.TempPathFactory
) -> Path:
    # The space shows whether a printed command quotes its paths.
    folder = tmp_path_factory.mktemp("analyzing") / "the project"
    head = "cmake_minimum_required(VERSION 3.21)\nproject(demo LANGUAGES CXX)\n"
    git_project(folder, {"CMakeLists.txt": head + CMAKE, **FILES})
    build(programs, folder)
    return folder


@pytest.fixture(autouse=True)
def with_programs(
    home: Path, programs_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))


@pytest.fixture
def demo(
    built: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Generator[Demo]:
    """The project with clean sources and one check, as the current folder."""
    monkeypatch.chdir(built)
    demo = Demo(built, capsys)
    demo.write(SETTINGS, CHECKS)
    demo.write(f"third_party/{SETTINGS}", NO_CHECKS)
    yield demo
    git(built, "reset", "--hard", "--quiet")
    git(built, "clean", "-d", "--force", "--quiet")
    shutil.rmtree(built / STRICT / COPY_FOLDER, ignore_errors=True)


@pytest.fixture
def other_tidy(
    programs_home: Path,
    programs: Mapping[str, Program],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[str], None]:
    """Let a script take the place of clang-tidy, as `with_other_tidy()` says it."""

    def install(script: str) -> None:
        folder = tmp_path / "data"
        with_other_tidy(programs_home, folder, programs[CLANG_TIDY], script)
        monkeypatch.setenv("XDG_DATA_HOME", str(folder))

    return install


def heads(text: str) -> list[str]:
    """Return the first line of each finding, its path from the current folder."""
    lines = [line for line in text.splitlines() if re.search(r":\d+:\d+: \w+: ", line)]
    return [line.removeprefix(f"{Path.cwd()}/") for line in lines]


def zero(place: str, kind: str = "error") -> str:
    """Return the first line of a finding of the check for null pointers."""
    promoted = ",-warnings-as-errors" if kind == "error" else ""
    return f"{place}: {kind}: use nullptr [{NULLPTR}{promoted}]"


def offered(err: str) -> dict[str, str]:
    """Return the commands for single sources, by the names of these."""
    lines = err.splitlines()
    pattern = r"devflow4qt: after you have corrected that, this looks at (\S+) again.*:"
    return {
        found[1]: command
        for line, command in itertools.pairwise(lines)
        if (found := re.fullmatch(pattern, line))
    }


# --- What there is to look at


def test_a_step_of_the_check(demo: Demo) -> None:
    part: Part = demo.part(output=Output())
    assert (part.step, part.folders) == (Step.CLANG_TIDY, ("strict-gcc",))
    assert demo.builds.exports_commands is False
    part.choose()
    assert demo.builds.exports_commands is True
    assert list(part.needed()) == []


def left_out(demo: Demo) -> tuple[str, str]:
    """Return what the line of the step says, and what somebody hears who has named it."""
    with pytest.raises(LeftOutError) as error:
        demo.prepared()
    return error.value.reason, str(error.value)


def test_a_project_without_settings(demo: Demo) -> None:
    demo.write(SETTINGS, "").unlink()
    demo.write(f"third_party/{SETTINGS}", "").unlink()
    assert left_out(demo) == (
        "no C or C++ source has a .clang-tidy in its folder or above it in the "
        "repository",
        f"no C or C++ source in {demo.folder} has settings for clang-tidy; put a "
        ".clang-tidy, such as one with the line Checks: 'bugprone-*', into this folder",
    )
    assert demo.builds.exports_commands is False


def test_a_project_outside_of_a_repository(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    demo = Demo(tmp_path, capsys)
    demo.write(SETTINGS, CHECKS)
    demo.write("a.cpp", "")
    reason = (
        f"{tmp_path} is in no git repository, and only git tells which files are those "
        "of the project"
    )
    assert left_out(demo) == (reason, f"{reason}; git init makes it one")


def test_a_computer_without_git(demo: Demo, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        patch.setenv("PATH", str(demo.folder / "none"))
        with pytest.raises(ToolError) as error:
            demo.prepared()
        demo.write(SETTINGS, "").unlink()
        demo.write(f"third_party/{SETTINGS}", "").unlink()
        reason = f"{demo.folder} has no .clang-tidy"
        helps = "put one into this folder, and install git"
        assert left_out(demo) == (reason, f"{reason}; {helps}")
    assert (error.value.status, str(error.value)) == (
        Status.MISSING,
        "git is not there, and only git tells which files are those of the project; "
        "install git",
    )


def test_a_repository_that_git_refuses(
    demo: Demo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    with pytest.raises(ToolError) as error:
        demo.prepared()
    assert (error.value.status, str(error.value)) == (
        Status.FAILED,
        f"git cannot read the repository of {demo.folder}; see its message above",
    )
    assert "dubious ownership" in capsys.readouterr().err


@pytest.mark.parametrize("place", ["", "third_party/"])
def test_settings_without_a_check(place: str, demo: Demo) -> None:
    """Also when only those for code of others are left, and the sources have none."""
    demo.write("third_party/t.cpp", "")
    (demo.folder / SETTINGS).unlink()
    demo.write(f"{place}{SETTINGS}", NO_CHECKS)
    reason = (
        "no C or C++ source has a .clang-tidy that switches a check on, in its folder or "
        "above it in the repository"
    )
    helps = "one with the line Checks: 'bugprone-*' in this folder does it"
    assert left_out(demo) == (reason, f"{reason}; {helps}")


# --- The settings


def test_settings_that_clang_tidy_does_not_accept(
    demo: Demo, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = demo.write(f"src/{SETTINGS}", "Checkz: '*'\n")
    with pytest.raises(ToolError) as error:
        demo.prepared()
    assert error.value.status == Status.WRONG
    assert str(error.value).startswith(f"clang-tidy 23.1.8 does not accept {settings};")
    assert "unknown key 'Checkz'" in capsys.readouterr().err


def test_a_name_that_clang_tidy_does_not_know(
    demo: Demo, capsys: pytest.CaptureFixture[str]
) -> None:
    """It is named once, also when other settings inherit it."""
    settings = demo.write(SETTINGS, f"Checks: '-*,{NULLPTR},modernize-use-nulptr'\n")
    demo.write(f"src/{SETTINGS}", "InheritParentConfig: true\n")
    demo.prepared()
    assert notices(capsys.readouterr().err) == [
        f"{settings}: unknown check 'modernize-use-nulptr'; "
        "did you mean 'modernize-use-nullptr'"
    ]


@pytest.mark.parametrize(
    ("option", "variable", "expected"),
    [
        (3, "5", 3),
        (12, "", 12),
        (None, "5", 5),
        (None, "12", 12),
        (None, "1", 1),
        (None, "", 6),
        (None, "0", 6),
        (None, "-2", 6),
        (None, "2.5", 6),
        (None, "many", 6),
        (None, "9" * 5000, 6),
    ],
)
def test_how_many_run_at_the_same_time(
    option: int | None, variable: str, expected: int
) -> None:
    assert how_many_at_once(option, variable, 6) == expected


# --- The findings


def test_a_finding_in_a_source_and_one_in_a_header(
    demo: Demo, programs: Mapping[str, Program]
) -> None:
    """Each is shown once, although two sources include the header."""
    demo.write("src/a.h", ZERO.format(name="head"))
    demo.write("src/b.cpp", '#include "a.h"\n' + ZERO.format(name="b"))
    ended = demo.run()
    folder = demo.folder
    assert ended.out == (
        f"{folder}/src/a.h:1:29: error: use nullptr [{NULLPTR},-warnings-as-errors]\n"
        "    1 | inline int *head() { return 0; }\n"
        "      |                             ^\n"
        "      |                             nullptr\n"
        f"{folder}/src/b.cpp:2:26: error: use nullptr [{NULLPTR},-warnings-as-errors]\n"
        "    2 | inline int *b() { return 0; }\n"
        "      |                          ^\n"
        "      |                          nullptr\n"
    )
    program = programs[CLANG_TIDY].path
    names = f'[{{"name": "{folder}/src/a.cpp"}}, {{"name": "{folder}/src/a.h"}}]'
    assert ended.err.splitlines() == [
        "devflow4qt: notice: left out: third_party/t.cpp: below a .clang-tidy that "
        "switches off every check",
        "devflow4qt: notice: left out: examples/e.cpp: not compiled by the step build",
        "devflow4qt: after you have corrected that, this looks at src/a.cpp again (--verbose has "
        "this for 1 more source):",
        f"{program} -p {shlex.quote(f'{folder}/{STRICT}/{COPY_FOLDER}')} --quiet "
        "--use-color=false '--warnings-as-errors=*' '--header-filter=.*' "
        f"{shlex.quote(f'--line-filter={names}')} "
        f"{shlex.quote(f'{folder}/src/a.cpp')}",
    ]
    assert (ended.has_passed, ended.text) == (
        False,
        f"2 findings in 3 sources {VERSION}: {NULLPTR}; {SWITCH_OFF}",
    )


def test_nothing_found(demo: Demo) -> None:
    """Not in a file that the build has made, nor in the code of others."""
    demo.write("src/a.cpp", '#include "made.h"\n#include "t.h"\n')
    ended = demo.run()
    assert (ended.has_passed, ended.out) == (True, "")
    assert ended.text == f"no finding in 3 sources {VERSION}"


def test_a_folder_of_others_with_only_headers(demo: Demo) -> None:
    """No source has its settings, and the same check counts for the one beside it."""
    demo.write(f"vendor/{SETTINGS}", NO_CHECKS)
    demo.write("vendor/deep/v.h", ZERO.format(name="v"))
    demo.write("include/i.h", ZERO.format(name="i"))
    demo.write(
        "src/a.cpp", '#include "../vendor/deep/v.h"\n#include "../include/i.h"\n'
    )
    ended = demo.run()
    assert heads(ended.out) == [zero("src/../include/i.h:1:26")]
    assert ended.text.startswith(f"1 finding in 3 sources {VERSION}: {NULLPTR}; ")


def test_a_header_without_settings(demo: Demo) -> None:
    demo.write(SETTINGS, "").unlink()
    demo.write(f"src/{SETTINGS}", CHECKS)
    demo.write("include/i.h", ZERO.format(name="i"))
    demo.write("src/a.cpp", '#include "../include/i.h"\n')
    ended = demo.run()
    assert (ended.has_passed, heads(ended.out)) == (
        False,
        [zero("src/../include/i.h:1:26")],
    )


def test_a_header_whose_settings_are_wrong(demo: Demo) -> None:
    """Only a finding in this header needs them, so only the step fails."""
    settings = demo.write(f"include/{SETTINGS}", "Checkz: '*'\n")
    demo.write("include/i.h", ZERO.format(name="i"))
    demo.write("src/a.cpp", '#include "../include/i.h"\n')
    part = demo.prepared()
    with (
        held(demo.folder, Output()) as folders,
        pytest.raises(ToolError) as error,
    ):
        part.run(folders)
    assert str(error.value).startswith(f"clang-tidy 23.1.8 does not accept {settings};")


def test_a_file_below_the_build_folder_that_git_tracks(demo: Demo) -> None:
    """So no build has made it."""
    demo.write("build/own.h", ZERO.format(name="own"))
    git(demo.folder, "add", "--force", "build/own.h")
    demo.write("src/a.cpp", '#include "../build/own.h"\n')
    ended = demo.run()
    assert (ended.has_passed, heads(ended.out)) == (
        False,
        [zero("src/../build/own.h:1:28")],
    )


def test_a_file_that_git_ignores(demo: Demo) -> None:
    demo.write(".gitignore", "/build/\n/local.h\n")
    demo.write("local.h", ZERO.format(name="local"))
    demo.write("src/a.cpp", '#include "../local.h"\n')
    assert demo.run().text == f"no finding in 3 sources {VERSION}"


def test_only_headers_that_the_settings_name(demo: Demo) -> None:
    demo.write(SETTINGS, f"{CHECKS}HeaderFilterRegex: 'src/app/.*'\n")
    demo.write("src/vendor/json.hpp", ZERO.format(name="json"))
    demo.write("src/a.cpp", '#include "vendor/json.hpp"\n')
    ended = demo.run()
    assert (ended.text, ended.out) == (f"no finding in 3 sources {VERSION}", "")


def test_findings_that_are_no_errors(demo: Demo) -> None:
    demo.write(SETTINGS, f"{BOTH_CHECKS}WarningsAsErrors: '{ELSE}'\n")
    demo.write("src/a.cpp", ZERO.format(name="a"))
    ended = demo.run()
    assert heads(ended.out) == [zero("src/a.cpp:1:26", "warning")]
    assert (ended.has_passed, ended.text) == (
        True,
        f"1 finding in 3 sources {VERSION}: {NULLPTR}; 1 finding is no error",
    )
    assert offered(ended.err) == {}

    demo.write("src/b.cpp", AFTER_RETURN.format(name="b"))
    ended = demo.run()
    assert (ended.has_passed, ended.text) == (
        False,
        f"2 findings in 3 sources {VERSION}: 1 {NULLPTR} and 1 {ELSE}; "
        f"1 finding is no error; {SWITCH_OFF}",
    )
    assert list(offered(ended.err)) == ["src/b.cpp"]


def test_a_finding_that_is_an_error_only_for_the_second_source(demo: Demo) -> None:
    """It counts as one, and the command is the one of the source that says so."""
    demo.write(SETTINGS, f"{CHECKS}WarningsAsErrors: '{ELSE}'\n")
    demo.write(f"third_party/{SETTINGS}", CHECKS)
    demo.write("src/a.h", ZERO.format(name="head"))
    demo.write("third_party/t.cpp", '#include "../src/a.h"\n')
    ended = demo.run()
    assert heads(ended.out) == [zero("src/a.h:1:29", "warning")]
    assert (ended.has_passed, ended.text) == (
        False,
        f"1 finding in 4 sources {VERSION}: {NULLPTR}; {SWITCH_OFF}",
    )
    (command,) = offered(ended.err).items()
    assert command[0] == "third_party/t.cpp"
    assert again(command[1], demo.folder) == 1
    demo.write("src/a.h", CORRECTED.format(name="head"))
    assert again(command[1], demo.folder) == 0


def again(command: str, project: Path) -> int:
    """Paste a printed command, and return its status."""
    return subprocess.run(
        ["sh", "-c", command], cwd=project, capture_output=True, check=False
    ).returncode


def test_the_commands_for_the_user(demo: Demo) -> None:
    """Each ends with 0 when the findings of its source are gone, and not before."""
    demo.write("src/a.h", ZERO.format(name="head"))
    made = '#include "a.h"\n#include "made.h"\n'
    demo.write("src/a.cpp", made)
    demo.write("src/b.cpp", '#include "a.h"\n' + ZERO.format(name="b"))
    commands = offered(demo.run(Output(verbose=True)).err)
    assert list(commands) == ["src/a.cpp", "src/b.cpp"]
    assert [again(command, demo.folder) for command in commands.values()] == [1, 1]
    demo.write("src/a.h", CORRECTED.format(name="head"))
    assert [again(command, demo.folder) for command in commands.values()] == [0, 1]
    demo.write("src/b.cpp", CORRECTED.format(name="b"))
    assert [again(command, demo.folder) for command in commands.values()] == [0, 0]
    # Without a correction the finding is there again, although another source had it.
    demo.write("src/a.cpp", made + ZERO.format(name="a"))
    assert again(commands["src/a.cpp"], demo.folder) == 1


@pytest.mark.parametrize(
    ("checks", "no_errors", "expected"),
    [
        (("b", "a", "b"), 0, "3 findings in 1 source {}: 2 b and 1 a"),
        (
            ("a", "b"),
            2,
            "2 findings in 1 source {}: 1 a and 1 b; 2 findings are no errors",
        ),
        (tuple("eabcde"), 0, "6 findings in 1 source {}: 2 e, 1 a, 1 b, 1 c and 1 d"),
        (
            tuple("eabcdef"),
            0,
            "7 findings in 1 source {}: 2 e, 1 a, 1 b, 1 c, 1 d and 1 other check",
        ),
        (
            tuple("abcdefg"),
            1,
            "7 findings in 1 source {}: 1 a, 1 b, 1 c, 1 d, 1 e and 2 other checks; "
            "1 finding is no error",
        ),
    ],
)
def test_the_checks_in_the_line_of_the_step(
    checks: tuple[str, ...], no_errors: int, expected: str
) -> None:
    text = summary(1, "23.1.8", checks, no_errors)
    assert text == expected.format(VERSION)


@pytest.mark.parametrize(("count", "sources"), [(1, "1 source"), (20, "20 sources")])
def test_the_line_of_a_step_without_findings(count: int, sources: str) -> None:
    assert summary(count, "23.1.8", (), 0) == f"no finding in {sources} {VERSION}"


# --- What clang-tidy cannot read


@pytest.mark.parametrize("more", ["", f"WarningsAsErrors: '{ELSE}'\n"])
def test_a_source_that_clang_does_not_understand(
    more: str, demo: Demo, programs: Mapping[str, Program]
) -> None:
    """The others are looked at all the same."""
    demo.write(SETTINGS, CHECKS + more)
    source = demo.write("src/a.cpp", "int a = none;\n")
    demo.write("src/b.cpp", CORRECTED.format(name="b"))
    ended = demo.run()
    assert ended.out == ""
    line, *message = ended.err.splitlines()[2:]
    assert line.startswith(f"{programs[CLANG_TIDY].path} -p ")
    assert line.endswith(shlex.quote(str(source)))
    assert "--line-filter" not in line
    assert message[0] == (
        f"{source}:1:9: error: use of undeclared identifier 'none' "
        "[clang-diagnostic-error]"
    )
    assert again(line, demo.folder) == 1
    assert (ended.has_passed, ended.text) == (
        False,
        f"clang-tidy could not read src/a.cpp; no finding in 3 sources {VERSION}; "
        f"{CORRECT}",
    )


def test_an_error_of_clang_beside_a_finding(demo: Demo) -> None:
    demo.write("src/a.cpp", "int a = none;\n")
    demo.write("src/b.cpp", ZERO.format(name="b"))
    ended = demo.run()
    assert ended.text == (
        f"clang-tidy could not read src/a.cpp; 1 finding in 3 sources {VERSION}: "
        f"{NULLPTR}; {SWITCH_OFF}"
    )
    assert list(offered(ended.err)) == ["src/b.cpp"]


def test_a_source_that_takes_too_long(
    demo: Demo, other_tidy: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The step fails and names it, and the others are looked at."""
    monkeypatch.setattr(analyzing, "LIMIT_S", 1.0)
    demo.write("src/b.cpp", ZERO.format(name="b"))
    with unique_mark() as mark:
        other_tidy(f'[ "$name" = a.cpp ] && exec sleep {mark}\nreal "$@"')
        ended = demo.run()
    assert heads(ended.out) == [zero("src/b.cpp:1:26")]
    assert ended.err.splitlines()[3] == (
        "clang-tidy gave no answer within 1 seconds; switch off checks that take long, "
        "such as clang-analyzer-*"
    )
    assert ended.text.startswith(
        "clang-tidy could not read src/a.cpp; 1 finding in 3 sources "
    )


def test_a_line_that_nobody_knows(
    demo: Demo, other_tidy: Callable[[str], None]
) -> None:
    """It is shown, and the step passes when nothing is found."""
    other_tidy('[ "$name" != a.cpp ] || echo "Something new"\nreal "$@"')
    ended = demo.run()
    assert (ended.has_passed, ended.out) == (True, "")
    assert ended.err.splitlines()[-1] == "Something new"


# --- How the build has compiled


def test_nothing_that_is_built(demo: Demo) -> None:
    demo.write(SETTINGS, "").unlink()
    demo.write(f"examples/{SETTINGS}", CHECKS)
    part = demo.prepared()
    with (
        held(demo.folder, Output()) as folders,
        pytest.raises(LeftOutError) as error,
    ):
        part.run(folders)
    assert error.value.reason == (
        "the step build compiles no source that has a .clang-tidy"
    )


def test_a_build_without_commands(demo: Demo) -> None:
    ended = demo.run(folder=Path("build/check/none"))
    assert not ended.has_passed
    assert "leave CMAKE_EXPORT_COMPILE_COMMANDS switched on" in ended.text


def other_project(
    folder: Path, capsys: pytest.CaptureFixture[str], body: str, **files: str
) -> Demo:
    """Write a project of its own with two sources and one check."""
    head = "cmake_minimum_required(VERSION 3.21)\nproject(demo LANGUAGES CXX)\n"
    export = "set(CMAKE_EXPORT_COMPILE_COMMANDS ON)\n"
    git_project(
        folder,
        {
            "CMakeLists.txt": head + export + body,
            ".gitignore": "/build/\n",
            SETTINGS: CHECKS,
            "a.cpp": files.get("a", "int a;\n"),
            "b.cpp": files.get("b", "int b;\n"),
        },
    )
    return Demo(folder, capsys)


def test_a_unity_build(
    programs: Mapping[str, Program],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    body = "set(CMAKE_UNITY_BUILD ON)\nadd_library(demo STATIC a.cpp b.cpp)\n"
    demo = other_project(tmp_path, capsys, body)
    build(programs, tmp_path)
    ended = demo.run()
    assert (ended.has_passed, ended.out, ended.err) == (False, "", "")
    assert ended.text == (
        "a unity build hides a.cpp and b.cpp from clang-tidy; switch it off with "
        "-DCMAKE_UNITY_BUILD=OFF, or in CMakeLists.txt when it is set there"
    )


def test_options_and_a_precompiled_header_of_gcc(
    programs: Mapping[str, Program],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A source gets a header only from there, and a clean one stays clean."""
    monkeypatch.chdir(tmp_path)
    body = """\
add_compile_options(-Wall -Werror -Wduplicated-cond -fno-canonical-system-headers)
add_library(demo STATIC a.cpp b.cpp)
target_precompile_headers(demo PRIVATE <vector>)
"""
    demo = other_project(tmp_path, capsys, body, a="std::vector<int> a;\n")
    build(programs, tmp_path)
    ended = demo.run()
    assert (ended.has_passed, ended.out) == (True, "")
    assert notices(ended.err) == [
        "clang does not know these options of the build, so clang-tidy works without "
        "them: -fno-canonical-system-headers"
    ]
    assert ended.text == f"no finding in 2 sources {VERSION}"


def test_the_variables_of_a_preset(demo: Demo, tmp_path: Path) -> None:
    """The build has found a header by one of them, and so does a pasted line."""
    (tmp_path / "only").mkdir()
    (tmp_path / "only/here.h").touch()
    demo.write("src/a.cpp", "#include <here.h>\n" + ZERO.format(name="a"))
    preset = Preset(
        name="strict-gcc",
        folder=demo.folder / STRICT,
        values={},
        environment={},
        changes={"CPATH": (f"{tmp_path}/only",), "NOTES": ("nobody may see it",)},
        untold=("NOTES",),
    )
    ended = demo.run(preset=preset)
    assert heads(ended.out) == [zero("src/a.cpp:2:26")]
    (line,) = offered(ended.err).values()
    assert line.startswith(f"env CPATH={tmp_path}/only /")
    assert "NOTES" not in line
    assert again(line, demo.folder) == 1
    demo.write("src/a.cpp", "#include <here.h>\n" + CORRECTED.format(name="a"))
    assert again(line, demo.folder) == 0


def test_modules_of_cxx(demo: Demo) -> None:
    demo.write("src/m.cppm", "")
    demo.write("third_party/n.ixx", "")
    assert notices(demo.run().err)[-1] == (
        "left out: src/m.cppm: modules of C++ are not supported"
    )


def test_many_names(demo: Demo) -> None:
    for number in range(12):
        demo.write(f"examples/{number:02}.cpp", "")
    names = ", ".join(f"examples/{number:02}.cpp" for number in range(10))
    assert notices(demo.run().err)[-1] == (
        f"left out: {names} and 3 more: not compiled by the step build"
    )


# --- The programs that run


def test_one_at_a_time(
    demo: Demo,
    other_tidy: Callable[[str], None],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CMAKE_BUILD_PARALLEL_LEVEL", "1")
    monkeypatch.chdir(demo.folder)
    log = tmp_path / "log"
    other_tidy(f'echo begin >>"{log}"; sleep 0.1; echo end >>"{log}"')
    for jobs in (1, None):
        assert demo.run(jobs=jobs).has_passed
    assert log.read_text().split() == ["begin", "end"] * 6


@pytest.mark.parametrize(
    ("option", "variable", "expected"), [(None, "", 12), (3, "5", 3), (None, "5", 5)]
)
def test_the_jobs_of_a_run(
    option: int | None,
    variable: str,
    expected: int,
    demo: Demo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The option, then the variable, then all processors, also more than eight."""
    seen = []

    def record[T, R](
        work: Callable[[T], R],
        items: Sequence[T],
        *,
        jobs: int | None = None,
        each: Callable[[T, R], None] | None = None,
        waiting: Callable[[int], None] | None = None,
    ) -> list[R]:
        seen.append(jobs)
        return at_once(work, items, jobs=jobs, each=each, waiting=waiting)

    monkeypatch.setattr(analyzing, "at_once", record)
    monkeypatch.setattr(analyzing, "processors", lambda: 12)
    monkeypatch.setenv("CMAKE_BUILD_PARALLEL_LEVEL", variable)
    assert demo.run(jobs=option).has_passed
    assert seen == [expected]


def test_a_source_may_take_ten_minutes() -> None:
    assert analyzing.LIMIT_S == 600


def test_each_source_has_its_own_time(
    demo: Demo,
    other_tidy: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One after the other, all together take longer than the limit of one."""
    monkeypatch.setattr(analyzing, "LIMIT_S", 5.0)
    other_tidy("sleep 2.6")  # and finds nothing, so a busy computer has time enough
    assert demo.run(jobs=1).has_passed


def test_a_clang_tidy_that_can_no_longer_be_started(
    demo: Demo, other_tidy: Callable[[str], None]
) -> None:
    """That ends the step; it is no source that could not be read."""
    other_tidy('chmod -x "$0"\nreal "$@"')
    ended = demo.run(jobs=1)
    assert not ended.has_passed
    assert ended.text.startswith("cannot start ")


def test_the_step_leaves_no_folder_open(demo: Demo) -> None:
    """An open one would keep its lock after the run."""
    assert demo.run().has_passed
    open_files = []
    for link in Path("/proc/self/fd").iterdir():
        with suppress(FileNotFoundError):  # the one that lists them
            open_files.append(str(link.readlink()))
    assert str(demo.folder / "build/check") not in open_files


def test_the_program_keeps_the_lock_of_the_folder(
    demo: Demo, other_tidy: Callable[[str], None], tmp_path: Path
) -> None:
    """So no other check begins while one is left after an abrupt end of the tool."""
    files = tmp_path / "files"
    other_tidy(f'readlink /proc/$$/fd/* >>"{files}"; :')
    assert demo.run().has_passed
    lines = files.read_text().splitlines()
    assert lines.count(str(demo.folder / "build/check")) == 3


def test_the_number_of_sources_that_are_done(
    demo: Demo,
    other_tidy: Callable[[str], None],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also into a file, and before the first source is done."""
    assert analyzing.PROGRESS_S <= 60
    monkeypatch.setattr(analyzing, "PROGRESS_S", 0.2)
    monkeypatch.setattr(analyzing, "LIMIT_S", LIMIT_S)
    line = "clang-tidy: 2 of 3 sources are done"
    printed = tmp_path / "printed"
    # The first source ends only when the tool has told about the others.
    other_tidy(
        f'[ "$name" != a.cpp ] || until grep -q "{line}" "{printed}"; do sleep 0.05; done'
    )
    with printed.open("w", encoding="utf-8") as file:
        monkeypatch.setattr(sys, "stderr", file)
        begin = time.monotonic()
        assert demo.run().has_passed
        elapsed = time.monotonic() - begin
    lines = [line for line in printed.read_text().splitlines() if "are done" in line]
    assert f"devflow4qt: {line}" in lines
    assert len(lines) <= elapsed / 0.2


ROOT: Final = str(Path(__file__).parents[1])


def test_a_reader_that_has_seen_enough(
    demo: Demo, other_tidy: Callable[[str], None], tmp_path: Path
) -> None:
    """As `check clang-tidy | head -1`: the tool ends, and nothing that it has started."""
    demo.write("src/a.cpp", ZERO.format(name="a"))
    demo.write("src/b.cpp", ZERO.format(name="b"))
    has_ended = tmp_path / "ended"
    with unique_mark() as mark:
        other_tidy(
            f'case "$name" in b.cpp) until [ -e "{has_ended}" ]; do sleep 0.05; done;; '
            f'c.cpp) exec sleep {mark};; esac\nreal "$@"'
        )
        line = '{ "$0" -c "$1" "$2" -j 3; echo "$?" >&2; } | { head -n 1; echo >"$3"; }'
        begin = time.monotonic()
        with started(
            *("sh", "-c", line, sys.executable, PROCESS, ROOT, str(has_ended)),
            cwd=demo.folder,
        ) as shell:
            try:
                out, err = shell.communicate(timeout=LIMIT_S)
            finally:
                has_ended.touch()  # or the stand-in for `b.cpp` would go on for ever
            assert marked(mark) == []
    assert time.monotonic() - begin < 30  # the last program would sleep for a minute
    assert heads(out) == [zero("src/a.cpp:1:26")]
    assert err.splitlines()[-1] == "1"


@pytest.mark.parametrize("number", REQUESTS, ids=lambda number: number.name)
def test_a_request_to_stop(
    number: signal.Signals,
    demo: Demo,
    other_tidy: Callable[[str], None],
    tmp_path: Path,
) -> None:
    """What the step knows until then has been shown."""
    demo.write("src/a.cpp", ZERO.format(name="a"))
    ready_file = tmp_path / "ready"
    with unique_mark() as mark:
        other_tidy(
            f'[ "$name" = a.cpp ] || {{ echo >"{ready_file}$name"; exec sleep {mark}; }}\n'
            'real "$@"'
        )
        arguments = (sys.executable, "-c", PROCESS, ROOT, "-j", "2")
        with started(*arguments, cwd=demo.folder) as tool:
            wait_until(lambda: len(list(tmp_path.glob("ready*"))) == 2)
            begin = time.monotonic()
            tool.send_signal(number)
            out, err = tool.communicate(timeout=LIMIT_S)
            assert marked(mark) == []
    assert time.monotonic() - begin < 20
    assert (tool.returncode, heads(out)) == (1, [zero("src/a.cpp:1:26")])
    # Nothing about sources whose answers nobody has, and no command for one.
    assert err.splitlines() == [
        "devflow4qt: notice: left out: third_party/t.cpp: below a .clang-tidy that "
        "switches off every check",
        "devflow4qt: notice: left out: examples/e.cpp: not compiled by the step build",
        f"devflow4qt: stopped by {number.name}",
    ]


# --- A dry run


def test_a_dry_run(demo: Demo) -> None:
    """The build does not exist for it, and no command stands there for a source."""
    ended = demo.run(Output(dry_run=True), folder=Path("build/check/none"))
    assert (ended.has_passed, ended.out) == (True, "")
    assert notices(ended.err) == [
        "left out: third_party/t.cpp: below a .clang-tidy that switches off every check",
        "only a real run can find out the commands of clang-tidy, because they have the "
        "options of the build",
    ]
    assert ended.text == f"4 sources {VERSION}, as far as the build compiles them"
    demo.write(SETTINGS, "Checkz: '*'\n")
    with pytest.raises(ToolError) as error:
        demo.prepared(Output(dry_run=True))
    assert error.value.status == Status.WRONG


def test_a_dry_run_without_clang_tidy(
    demo: Demo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    ended = demo.run(Output(dry_run=True))
    assert ended.text == f"5 sources {VERSION}, as far as the build compiles them"
    assert notices(ended.err)[0] == (
        "only a real run can find out whether clang-tidy accepts the settings, because "
        "it is not installed yet"
    )
    assert not data.exists()


def test_a_pasted_line_of_the_message_about_clang(demo: Demo) -> None:
    """After a correction the command without a filter ends with 0 too."""
    demo.write("src/a.cpp", "int a = none;\n")
    line = demo.run().err.splitlines()[2]
    demo.write("src/a.cpp", "int a = 0;\n")
    paste([line], demo.folder)

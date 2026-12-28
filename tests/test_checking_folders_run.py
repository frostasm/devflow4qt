"""The folders of `check` and runs beside each other, as a user gets them.

Each test starts the command. `test_checking_folders.py` has the tests of the functions.
The command empties folders and starts and stops processes, so it gets only projects below
the folder of pytest, and a test stops only processes that it has started itself.

One project in C++ serves many tests. It is built once and copied, and it was built in a
folder that is gone: to each copy it is a project that had another path, as in a container.
A file in the folder `DEMO_HOLD` lets a copy wait at a moment of its build, so that no
test depends on a time.
"""

import fcntl
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.check_result import Step
from devflow4qt.programs import CLANG_TIDY, Program
from devflow4qt.record import RECORD, Record, write_record
from tests.processes import (
    LIMIT_S,
    Below,
    marked,
    requests_heard,
    unique_mark,
    wait_until,
)
from tests.samples_check import line_of
from tests.samples_format import Start, Tool
from tests.support import (
    STEP,
    Result,
    contents,
    git,
    git_project,
    notices,
    plain_cmake,
    snapshot,
    with_other_tidy,
    write_project,
)

CHECK: Final = "build/check"
STRICT: Final = f"{CHECK}/strict-gcc"
ASAN: Final = f"{CHECK}/asan"
BUILD: Final = "build"
ALL_STEPS: Final = tuple(step.value for step in Step)
BUILD_AND_TESTS: Final = ("build", "test", "asan")
ALL_PASSED: Final = "devflow4qt: 5 steps passed"
# Where CTest leaves what it has to say about a run.
REPORT: Final = "Testing/Temporary/devflow4qt.xml"
CTEST_LOG: Final = "Testing/Temporary/LastTest.log"

IS_LINK: Final = (
    "devflow4qt: {} is a link, but a build of this command needs a folder of its own "
    "there; remove the link"
)
NO_PROOF: Final = (
    f"devflow4qt: {{}} is not empty, and no {RECORD} in it says that a check has made it; "
    "look into it, and move it away or remove it"
)
OTHER_PROOF: Final = (
    f"devflow4qt: {{}} is not empty, and its {RECORD} is not that of a check of this "
    "project: it names {} of the project {}; look into it, and move it away or remove it"
)
IN_USE: Final = (
    "devflow4qt: a check is running in {}; wait until it has ended, and after one that "
    "was killed until its last program has"
)

# A file of somebody else.
NOTES: Final = "notes.txt"
IGNORE_BUILD: Final = {".gitignore": "/build/\n"}

# A build or a test of the sample does here what a file of the test says. $1 is the
# moment and $2 the build folder; $3 is a mark that shows who has started it.
MOMENT: Final = """\
at="$DEMO_HOLD/$1-${2##*/}"
hold() {
    echo >"$at.reached"
    n=0
    while [ -e "$at" ] && [ "$n" -lt 1200 ]; do
        sleep 0.05
        n=$((n + 1))
    done
}
if [ -n "$DEMO_HOLD" ] && [ -e "$at" ]; then . "$at"; fi
"""
# What such a file can say.
HOLD: Final = "hold\n"
DEAF_HOLD: Final = "trap '' TERM INT HUP\nhold\n"
CHANGE_SOURCE: Final = "echo '// changed' >>\"${0%/*}/src/a.cpp\"\n"

# The moment at which the stand-in for clang-tidy waits.
TIDY: Final = "tidy"
_MOMENT: Final = "${CMAKE_SOURCE_DIR}/moment.sh"
_WHERE: Final = "${CMAKE_BINARY_DIR} $ENV{DEMO_MARK}"
SAMPLE: Final = {
    ".clang-format": "BasedOnStyle: LLVM\n",
    ".clang-tidy": "Checks: '-*,modernize-use-nullptr'\n",
    **IGNORE_BUILD,
    "moment.sh": MOMENT,
    "src/a.cpp": "int main() { return 0; }\n",
    "CMakeLists.txt": f"""\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES CXX)
execute_process(COMMAND sh {_MOMENT} configure {_WHERE} COMMAND_ERROR_IS_FATAL ANY)
add_executable(app src/a.cpp)
add_custom_target(held ALL COMMAND sh {_MOMENT} compile {_WHERE})
add_dependencies(held app)
enable_testing()
add_test(NAME runs COMMAND app)
add_test(NAME held COMMAND sh {_MOMENT} test {_WHERE})
""",
}

# The tool, which waits for ever when it has removed two entries of a build folder, and
# makes the file of its first argument then.
STOPS_WHILE_EMPTYING: Final = f"""\
import os, sys, time
from pathlib import Path
from devflow4qt import cli

unlink, reached, left = os.unlink, Path(sys.argv[1]), [2]

def wait_in_the_middle(path, *, dir_fd=None):
    if dir_fd is not None:  # only the folders of a check are emptied by their numbers
        if not left[0]:
            reached.touch()
            time.sleep({LIMIT_S})
        left[0] -= 1
    unlink(path, dir_fd=dir_fd)

os.unlink = wait_in_the_middle
sys.exit(cli.main(sys.argv[2:]))
"""


@pytest.fixture
def built(tool: Tool, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The sample after a `check` in which all steps have passed, only to be copied."""
    root = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        root = root.parent  # shared by the workers, as for the programs of the tool
    template, computer = root / "folders-template", root / "folders-computer"
    with (root / "folders-template.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not template.exists():
            shutil.rmtree(computer, ignore_errors=True)  # of a build that has failed
            project = git_project(computer / "demo", SAMPLE)
            result = tool("check", cwd=project)
            assert (result.status, result.last) == (0, ALL_PASSED), result.err
            computer.rename(template)
    return template / "demo"


@pytest.fixture
def copy(built: Path, tmp_path: Path) -> Path:
    """A copy of the sample with its build folders."""
    project = tmp_path / "demo"
    shutil.copytree(built, project, symlinks=True)
    return project


class Holds:
    """The files with which a test tells the sample where to wait.

    Attributes:
        env: The variables with which a run finds them.
    """

    def __init__(self, folder: Path, mark: str) -> None:
        folder.mkdir()
        self.folder = folder
        self.env = {"DEMO_HOLD": str(folder), "DEMO_MARK": mark}

    def put(self, moment: str, build: str, text: str = HOLD) -> str:
        """Say what a build does at a moment, and return the name for `wait()`."""
        name = f"{moment}-{build}"
        (self.folder / name).write_text(text, encoding="utf-8")
        return name

    def release(self) -> None:
        """Let all that waits go on, and nothing wait any more."""
        for path in self.folder.iterdir():
            path.unlink()

    def wait(self, process: subprocess.Popen[bytes], name: str) -> None:
        """Wait until a run has come to a moment."""
        reached = self.folder / f"{name}.reached"
        wait_until(lambda: reached.exists() or process.poll() is not None)
        assert reached.exists(), "the run has ended before it came there"


@pytest.fixture
def holds(tmp_path: Path) -> Generator[Holds]:
    """At the end nothing that a held build has started is running."""
    with unique_mark() as mark:
        found = Holds(tmp_path / "hold", mark)
        try:
            yield found
        finally:
            found.release()
            # A program that the release ends needs a moment for that.
            with suppress(AssertionError):
                wait_until(lambda: not marked(mark), limit_s=5)


@contextmanager
def running(
    start: Start, project: Path, *arguments: str, env: Mapping[str, str]
) -> Generator[subprocess.Popen[bytes]]:
    """Start the tool beside the test, with what it prints in files beside the project."""
    out, err = project.with_name("out"), project.with_name("err")
    with out.open("wb") as output, err.open("wb") as errors, requests_heard():
        process = start(
            *arguments,
            cwd=project,
            env=env,
            stdout=output.fileno(),
            stderr=errors.fileno(),
        )
    yield process


def said(project: Path) -> str:
    """Return the standard error of the run that `running()` has started."""
    return project.with_name("err").read_text(encoding="utf-8", errors="replace")


def kill_all(process: subprocess.Popen[bytes]) -> None:
    """End a run and all that it has started at once, as when a computer stops it."""
    below = Below(process.pid)
    os.kill(process.pid, signal.SIGSTOP)  # or it could go on starting programs
    for number in below.look():
        with suppress(ProcessLookupError):
            os.kill(number, signal.SIGSTOP)
    below.look()  # what has started meanwhile
    for number in below.running():
        with suppress(ProcessLookupError):
            os.kill(number, signal.SIGKILL)
    process.kill()
    process.wait(LIMIT_S)
    wait_until(lambda: not below.running())


def is_free(project: Path) -> bool:
    """Whether no run has the lock of `build/check`."""
    number = os.open(project / CHECK, os.O_RDONLY)
    try:
        fcntl.flock(number, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(number)
    return True


def passed(result: Result, steps: Sequence[str] = ALL_STEPS) -> None:
    """Look that a run has ended well, and that each of these steps has passed."""
    assert result.status == 0, result.out + result.err
    for step in steps:
        assert line_of(result, step).startswith(f"{step} passed: "), result.err


def without_format_and_tidy(project: Path) -> None:
    """Leave the sample the steps build, test and asan, which empty folders."""
    git(project, "rm", "--quiet", ".clang-format", ".clang-tidy")


def files_below(folder: Path, *names: str) -> list[str]:
    """Return the files below a folder whose paths end in one of these names."""
    return sorted(
        str(path.relative_to(folder))
        for name in names
        for path in folder.rglob(Path(name).name)
    )


# --- What an earlier run has left


@pytest.mark.scenario("check", "What an earlier build has left")
def test_what_an_earlier_build_has_left(tool: Tool, tmp_path: Path) -> None:
    body = """\
include_directories(${CMAKE_BINARY_DIR}/copied)
if(EXISTS ${CMAKE_SOURCE_DIR}/include/part.h)
    configure_file(include/part.h copied/part.h COPYONLY)
endif()
add_executable(app main.cpp)
"""
    files = {
        "include/part.h": "inline const int part = 0;\n",
        "main.cpp": '#include "part.h"\nint main() { return part; }\n',
    }
    project = write_project(tmp_path / "demo", body, languages="CXX", files=files)
    passed(tool("check", cwd=project), [BUILD])
    assert (project / STRICT / "copied/part.h").is_file()
    (project / "include/part.h").unlink()
    result = tool("check", cwd=project)
    assert result.status == 1
    assert line_of(result, BUILD).startswith("build failed: ")
    assert "part.h: No such file" in result.out


@pytest.mark.scenario("check", "Results of an earlier run")
def test_results_of_an_earlier_run(tool: Tool, copy: Path) -> None:
    check = copy / CHECK
    assert files_below(check, REPORT, CTEST_LOG) == [
        f"{name}/{file}"
        for name in ("asan", "strict-gcc")
        for file in (CTEST_LOG, REPORT)
    ]
    (copy / "src/a.cpp").write_text(
        "int main() { return missing; }\n", encoding="utf-8"
    )
    result = tool("check", cwd=copy)
    assert result.status == 1
    assert line_of(result, BUILD).startswith("build failed: ")
    assert files_below(check, REPORT, CTEST_LOG) == []


@pytest.mark.scenario("check", "Project with two paths")
def test_a_project_with_two_paths(tool: Tool, copy: Path, built: Path) -> None:
    """The records name the folder in which the sample was built, which is gone."""
    record = (copy / STRICT / RECORD).read_text(encoding="utf-8")
    computer = built.parents[1] / "folders-computer/demo"
    assert f"project: {computer}\n" in record
    assert not computer.exists()
    result = tool("check", cwd=copy)
    passed(result)
    assert result.last == ALL_PASSED
    # Both folders held something, which has been removed.
    for folder in (STRICT, ASAN):
        assert f"find {copy / folder} -xdev " in result.err


# --- Folders that are not emptied


@pytest.mark.scenario("check", "Link in the place of the folder")
@pytest.mark.parametrize("place", [CHECK, STRICT, ASAN])
def test_a_link_in_the_place_of_a_folder(
    place: str, tool: Tool, tmp_path: Path
) -> None:
    """Behind the link is all that would let a folder be emptied."""
    project = write_project(tmp_path / "demo", STEP)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = project / place
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(elsewhere)
    folders = [link] if place != CHECK else [link / "strict-gcc", link / "asan"]
    for folder in folders:
        folder.mkdir(exist_ok=True)
        (folder / "kept.txt").write_text("mine\n", encoding="utf-8")
        write_record(folder, Record(project, accepted=True))
    before = snapshot(elsewhere)
    result = tool("check", cwd=project)
    assert (result.status, result.last) == (2, IS_LINK.format(link))
    assert snapshot(elsewhere) == before
    assert link.is_symlink()


@pytest.mark.scenario("check", "Files of somebody else")
def test_files_of_somebody_where_no_build_was(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    (project / ASAN).mkdir(parents=True)
    (project / ASAN / NOTES).write_text("mine\n", encoding="utf-8")
    before = contents(project)
    result = tool("check", cwd=project)
    assert (result.status, result.last) == (2, NO_PROOF.format(project / ASAN))
    assert contents(project) == before


@pytest.mark.scenario("check", "Files of somebody else")
def test_a_file_in_a_build_folder_that_git_knows(tool: Tool, copy: Path) -> None:
    """The folder is that of a check; the other one before it stays full too."""
    (copy / ASAN / NOTES).write_text("mine\n", encoding="utf-8")
    git(copy, "add", "--force", f"{ASAN}/{NOTES}")
    before = snapshot(copy / "build")
    result = tool("check", cwd=copy)
    assert (result.status, result.last) == (
        2,
        f"devflow4qt: {copy / ASAN} cannot be emptied, because git knows {NOTES} in "
        "it; move that to another place with git mv",
    )
    assert snapshot(copy / "build") == before


@pytest.mark.scenario("check", "Build of somebody else at this place")
@pytest.mark.parametrize("who", ["plain CMake", "a copy of build/dev"])
def test_a_build_of_somebody_else_at_this_place(
    who: str, tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    folder = project / ASAN
    if who == "plain CMake":
        ended = plain_cmake(programs, project, "-G", "Ninja", folder=ASAN)
        assert ended.returncode == 0, ended.stderr
        expected = NO_PROOF.format(folder)
    else:
        assert tool("build", cwd=project).status == 0
        folder.parent.mkdir()
        shutil.copytree(project / "build/dev", folder, symlinks=True)
        expected = OTHER_PROOF.format(folder, project / "build/dev", project)
    before = snapshot(folder)
    result = tool("check", cwd=project)
    assert (result.status, result.last) == (2, expected)
    assert snapshot(folder) == before


@pytest.mark.scenario("check", "Folder that two projects share")
def test_a_folder_that_two_projects_share(tool: Tool, tmp_path: Path) -> None:
    first = git_project(tmp_path / "first", {".gitignore": "/build\n"}, STEP)
    second = tmp_path / "second"
    git(first, "worktree", "add", "--quiet", str(second))
    shared = tmp_path / "shared"
    shared.mkdir()
    for project in (first, second):
        (project / "build").symlink_to(shared)
    passed(tool("check", cwd=first), [BUILD])
    before = snapshot(shared)
    result = tool("check", cwd=second)
    assert (result.status, result.last) == (
        2,
        OTHER_PROOF.format(second / STRICT, first / STRICT, first),
    )
    assert snapshot(shared) == before


@pytest.mark.scenario("check", "Other projects in the build")
def test_other_projects_in_the_build(tool: Tool, tmp_path: Path) -> None:
    other = git_project(
        tmp_path / "other",
        body="add_custom_target(made ALL COMMAND ${CMAKE_COMMAND} -E touch made)\n",
    )
    git(other, "branch", "--move", "main")
    body = f"""\
include(ExternalProject)
ExternalProject_Add(other GIT_REPOSITORY "{other}" GIT_TAG main INSTALL_COMMAND ""
    CMAKE_ARGS -DCMAKE_MAKE_PROGRAM=${{CMAKE_MAKE_PROGRAM}})
"""
    project = git_project(tmp_path / "demo", IGNORE_BUILD, body)
    first = tool("check", cwd=project)
    passed(first, [BUILD])
    fetched = list((project / STRICT).rglob(".git"))
    assert fetched, "no repository was fetched into the build"
    second = tool("check", cwd=project)
    assert (second.status, second.last, line_of(second, BUILD)) == (
        first.status,
        first.last,
        line_of(first, BUILD),
    )
    assert f"find {project / STRICT} -xdev " in second.err


@pytest.mark.scenario("check", "Git that has gone")
def test_git_that_has_gone(tool: Tool, tool_in_path: Path, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", IGNORE_BUILD, STEP)
    passed(tool("check", cwd=project), [BUILD])
    before = snapshot(project / "build")
    without = tmp_path / "bin"
    without.mkdir()
    path = f"{without}{os.pathsep}{tool_in_path}"
    assert shutil.which("git", path=path) is None
    result = tool("check", "build", cwd=project, env={"PATH": path})
    assert (result.status, result.last) == (
        3,
        "devflow4qt: git is not there, and only git tells whether it knows a file in "
        f"{project / STRICT}; install git, or move that folder away",
    )
    assert "begins" not in result.err
    assert snapshot(project / "build") == before


# --- Runs beside each other, and runs that do not end by themselves


@pytest.mark.scenario("check", "Two at the same time")
def test_two_at_the_same_time(
    tool: Tool, start: Start, copy: Path, holds: Holds
) -> None:
    moment = holds.put("compile", "strict-gcc")
    with running(start, copy, "check", env=holds.env) as first:
        holds.wait(first, moment)
        before = snapshot(copy / STRICT)
        second = tool("check", cwd=copy, env=holds.env)
        assert (second.status, second.last) == (1, IN_USE.format(copy))
        assert "begins" not in second.err
        assert snapshot(copy / STRICT) == before
        passed(tool("check", "format", cwd=copy), ["format"])
        build = tool("build", cwd=copy, env=holds.env)
        assert build.status == 0, build.out + build.err
        assert first.poll() is None
        holds.release()
        assert first.wait(LIMIT_S) == 0, said(copy)
    assert said(copy).splitlines()[-1] == ALL_PASSED


@pytest.mark.scenario("check", "Programs that are still running")
def test_programs_that_are_still_running(
    tool: Tool, start: Start, copy: Path, holds: Holds
) -> None:
    moment = holds.put("compile", "strict-gcc", DEAF_HOLD)
    with running(start, copy, "check", env=holds.env) as first:
        holds.wait(first, moment)
        first.kill()
        first.wait(LIMIT_S)
    # Ninja ends at once, and only then removes its own lock.
    wait_until(lambda: not (copy / STRICT / ".ninja_lock").exists())
    before = snapshot(copy / "build")
    result = tool("check", cwd=copy)
    assert (result.status, result.last) == (1, IN_USE.format(copy))
    assert snapshot(copy / "build") == before
    assert marked(holds.env["DEMO_MARK"]), "the program has ended too early"
    holds.release()
    wait_until(lambda: is_free(copy))


@pytest.mark.scenario("check", "After an abrupt end")
@pytest.mark.parametrize(
    ("moment", "build"),
    [("configure", "asan"), ("compile", "strict-gcc"), ("test", "asan")],
    ids=["configuring", "compiling", "testing"],
)
def test_after_an_abrupt_end(
    moment: str,
    build: str,
    *,
    tool: Tool,
    start: Start,
    copy: Path,
    holds: Holds,
) -> None:
    without_format_and_tidy(copy)
    name = holds.put(moment, build)
    with running(start, copy, "check", env=holds.env) as first:
        holds.wait(first, name)
        kill_all(first)
    holds.release()
    passed(tool("check", cwd=copy, env=holds.env), BUILD_AND_TESTS)


@pytest.mark.scenario("check", "After an abrupt end")
def test_after_an_end_while_a_folder_is_emptied(
    tool: Tool, copy: Path, tmp_path: Path, programs_home: Path
) -> None:
    without_format_and_tidy(copy)
    reached = tmp_path / "reached"
    entries = len(contents(copy / STRICT))
    with (tmp_path / "err").open("wb") as errors:
        first = subprocess.Popen(
            [sys.executable, "-c", STOPS_WHILE_EMPTYING, str(reached), "check"],
            cwd=copy,
            env={**os.environ, "XDG_DATA_HOME": str(programs_home)},
            stdout=subprocess.DEVNULL,
            stderr=errors,
        )
    with first:
        try:
            wait_until(lambda: reached.exists() or first.poll() is not None)
            assert reached.exists(), "the run has ended before it emptied a folder"
        finally:
            first.kill()
    # A part of it is gone, and the proof whose it is has stayed.
    assert 1 < len(contents(copy / STRICT)) < entries
    assert (copy / STRICT / RECORD).is_file()
    passed(tool("check", cwd=copy), BUILD_AND_TESTS)


@pytest.mark.scenario("check", "Stopped check")
@pytest.mark.parametrize(
    "request_", [signal.SIGTERM, signal.SIGINT], ids=["term", "int"]
)
@pytest.mark.parametrize("step", ["asan", CLANG_TIDY])
def test_a_stopped_check(
    step: str,
    request_: signal.Signals,
    *,
    start: Start,
    copy: Path,
    holds: Holds,
    programs: Mapping[str, Program],
    programs_home: Path,
    tmp_path: Path,
) -> None:
    env = dict(holds.env)
    name = TIDY
    if step == CLANG_TIDY:
        sleeps = f'echo >"$DEMO_HOLD/{TIDY}.reached"\nexec sleep {env["DEMO_MARK"]}'
        home = with_other_tidy(
            programs_home, tmp_path / "data", programs[CLANG_TIDY], sleeps
        )
        env["XDG_DATA_HOME"] = str(home)
    else:
        name = holds.put("compile", "asan")
    with running(start, copy, "check", env=env) as process:
        holds.wait(process, name)
        below = Below(process.pid)
        below.look()
        assert below.running()
        process.send_signal(request_)
        assert process.wait(LIMIT_S) == 1, said(copy)
        assert below.running() == {}
    before = ALL_STEPS[: ALL_STEPS.index(step)]
    lines = said(copy).splitlines()[-len(before) - 1 :]
    assert lines[-1] == f"devflow4qt: stopped by {request_.name} in the step {step}"
    for line, done in zip(lines[:-1], before, strict=True):
        passed_line = rf"devflow4qt: {done} passed after \d+ s: .+"
        assert re.fullmatch(passed_line, line), said(copy)


@pytest.mark.scenario("check", "Work that goes on")
def test_work_that_goes_on(tool: Tool, copy: Path, holds: Holds) -> None:
    """The source changes by a command of the build `asan` itself."""
    holds.put("compile", "asan", CHANGE_SOURCE)
    result = tool("check", cwd=copy, env=holds.env)
    passed(result)
    assert "// changed" in (copy / "src/a.cpp").read_text(encoding="utf-8")
    assert [text for text in notices(result.err) if "changed" in text] == [
        "changed during the run: src/a.cpp"
    ]
    assert result.last == (
        f"{ALL_PASSED}; the result is not for one state of the project, because "
        "src/a.cpp changed during the run"
    )

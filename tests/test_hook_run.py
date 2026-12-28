"""Whole runs of `hook pre-push`: a commit, its build, the look, and the last line.

Each test starts the command as a runner does it for a push, or by hand. One project in C++
serves nearly all of them. It is cloned, pushed and built once, and copied for each test,
so most runs find the folder of an earlier push. After each run the tests look that nothing
has changed but this folder.
"""

import fcntl
import os
import re
import shlex
import shutil
import signal
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.check_folders import FINISHED
from devflow4qt.programs import CLANG_TIDY, Program
from tests.processes import LIMIT_S, Below
from tests.samples_check import CHECKS, NULLPTR, TIDY_SETTINGS, run_in
from tests.samples_format import Start, Tool, write
from tests.samples_push import (
    FEAT,
    HOOK,
    MAIN,
    ONLY_FEAT,
    A,
    B,
    Repository,
    clone,
    said,
    told,
)
from tests.support import (
    ISOLATED,
    KIT,
    PREFIXES,
    Result,
    cmake_lines,
    end,
    fake_qt,
    notices,
    plain_cmake,
    snapshot,
    with_other_tidy,
)
from tests.test_checking_folders_run import (
    MOMENT,
    Holds,
    holds,  # noqa: F401 - a fixture
    kill_all,
    running,
)
from tests.test_checking_folders_run import said as said_beside
from tests.test_hook_build import CANNOT_BE_CONFIGURED, ONCE_MORE
from tests.test_hook_look import (
    CAN_BE_OLD,
    CORRECT,
    HELPS_IN_UNITY,
    MOVED,
    SWITCH_OFF,
    heads,
    zero,
)
from tests.test_real_qt import (
    Pair,
    qts,  # noqa: F401 - a fixture
)

type WithTidy = Callable[[str], dict[str, str]]

PLACE: Final = "build/pre-push/strict-gcc"
LISTS: Final = "CMakeLists.txt"
HEADER: Final = "include/a.h"
PRECOMPILED: Final = "include/first.h"
BEHIND: Final = "include/behind.h"
W: Final = "src/w.cpp"
MOVES: Final = "src/moves.cpp"
IGNORES_BUILD: Final = {".gitignore": "/build/\n"}
# The moment at which the program of the project has written half of its header.
WRITES: Final = "write"
# Files of the user in `build`, beside the folder of the hook, which it has to leave.
BESIDE: Final = {"build/notes.txt": "mine\n", "build/dev/notes.txt": "mine\n"}

PROJECT: Final = {
    **IGNORES_BUILD,
    TIDY_SETTINGS: CHECKS,
    LISTS: f"""\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES CXX)
option(WITH_GUI "" ON)
option(WITH_EXTRA "" OFF)

add_library(demo STATIC {A} {B} {MOVES})
target_include_directories(demo PRIVATE include)
if(WITH_GUI)
    target_sources(demo PRIVATE src/gui.cpp)
endif()
if(WITH_EXTRA)
    target_sources(demo PRIVATE src/extra.cpp)
endif()

add_library(precompiled STATIC src/p.cpp)
target_precompile_headers(precompiled PRIVATE <utility> {PRECOMPILED})

# A program of the project writes a header.
set(written "${{CMAKE_CURRENT_BINARY_DIR}}/written.h")
add_executable(writer tools/writer.cpp)
add_custom_command(OUTPUT "${{written}}" COMMAND writer "${{written}}"
    WORKING_DIRECTORY "${{CMAKE_CURRENT_SOURCE_DIR}}" VERBATIM)
add_library(writes STATIC {W} "${{written}}")
target_include_directories(writes PRIVATE include "${{CMAKE_CURRENT_BINARY_DIR}}")

add_library(grouped STATIC grouped/x.cpp grouped/y.cpp)
set_target_properties(grouped PROPERTIES UNITY_BUILD ON)
""",
    A: """\
#include "a.h"
int *a_old() { return 0; }
int a() { return 1; }
""",
    B: """\
#include "a.h"
int *b_old() { return 0; }
int b() { return 1; }
int b_more() { return 2; }
""",
    HEADER: "int a();\n",
    PRECOMPILED: "int first();\n",
    "src/p.cpp": "int p() { return first(); }\n",
    BEHIND: "int behind();\n",
    MOVES: """\
#include <utility>
struct Value { Value(Value &&) noexcept; int *held; int use() const; };
int moves(Value value) {
  return value.use();
}
""",
    W: '#include "written.h"\n',
    "src/gui.cpp": "int gui() { return 1; }\n",
    "src/extra.cpp": "int extra() { return 1; }\n",
    "src/port_win.cpp": "int port() { return 1; }\n",
    "grouped/x.cpp": "int x() { return 1; }\n",
    "grouped/y.cpp": "int y() { return 1; }\n",
    "moment.sh": MOMENT,
    "tools/writer.cpp": f"""\
#include <cstdio>
#include <cstdlib>
int main(int, char **argv) {{
  std::FILE *file = std::fopen(argv[1], "w");
  std::fputs("#include \\"behind.h\\"\\n", file);
  std::fflush(file);
  int status = std::system("sh moment.sh {WRITES} strict-gcc");
  std::fputs("int written();\\n", file);
  return std::fclose(file) + status;
}}
""",
}
WRITTEN: Final = '#include "behind.h"\nint written();\n'
# What the check finds, for the end of a source.
FINDING: Final = "int *added() { return 0; }\n"
CLEAN: Final = "int clean() { return 1; }\n"
CORRECTED: Final = "int *added() { return nullptr; }\n"

NONE: Final = "no finding in the changed lines of 1 file"
NONE_OF_TWO: Final = "no finding in the changed lines of 2 files"
ONE: Final = f"1 finding in the changed lines of 1 file; {SWITCH_OFF}"
OF_DISK: Final = "; this is about what is on the disk"
AGAIN: Final = "; to look again before the next commit: devflow4qt hook pre-push"
# After a push the command names the folder of the project too.
AGAIN_OF_PUSH: Final = (
    "; to look again before the next commit: devflow4qt hook --project {} pre-push"
)
IN_USE: Final = (
    "the hook is running in {}; wait until it has ended, and after a run that was killed "
    "until its last program has"
)
NOT_IN_GIT: Final = (
    "{} is new, and git neither knows nor ignores it, so the push would come without this "
    "file, which was used here; add it to git and commit it, or let git ignore it"
)


def again_of(demo: "Demo") -> str:
    """Return the end of a refusal of a push."""
    return AGAIN_OF_PUSH.format(shlex.quote(str(demo.folder)))


class Demo:
    """A clone whose `main` was pushed, with the branch `feat` checked out.

    Attributes:
        repo: The clone.
        folder: Its folder.
        build: The folder in which the hook builds it.
        temporary: The place of temporary files, empty after each run.
    """

    def __init__(self, repo: Repository, tool: Tool, temporary: Path) -> None:
        self.repo = repo
        self.folder = repo.folder
        self.build = repo.folder / PLACE
        self._tool = tool
        self.temporary = temporary

    def more(self, name: str, text: str) -> dict[str, str]:
        """Return a file with a text at its end."""
        return {name: (self.folder / name).read_text(encoding="utf-8") + text}

    def push(
        self,
        files: Mapping[str, str] = {},
        *options: str,
        env: Mapping[str, str] = {},
    ) -> Result:
        """Commit files and what else has changed, and run the hook as for a push."""
        return self.run(*options, env={**told(self.repo.commit(files)), **env})

    def run(self, *options: str, env: Mapping[str, str] = {}) -> Result:
        """Run the hook, without a push when no variable tells of one.

        Nothing may have changed afterwards, neither in the project nor in the repository,
        and nothing may be left in the folder for temporary files.
        """
        before = self._state()
        result = self._tool(*HOOK, *options, cwd=self.folder, env=env)
        assert self._state() == before
        assert list(self.temporary.iterdir()) == []
        return result

    def _state(self) -> dict[str, tuple[int, bytes]]:
        """Return all files of the clone and of git, but for those of the hook.

        The folders above its own are made with it, so they are left out too.
        """
        found = snapshot(self.folder)
        return {
            name: each
            for name, each in found.items()
            if Path(name).parts not in ((), ("build",))
            and Path(name).parts[:2] != ("build", "pre-push")
        }


@pytest.fixture
def temporary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The place of temporary files for the tool and for all that it starts."""
    folder = tmp_path / "temporary"
    folder.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(folder))
    monkeypatch.setenv("TMPDIR", str(folder))
    return folder


@pytest.fixture
def built(tool: Tool, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The project after a first run of the hook, only to be copied.

    That is a folder with the clone and its remote, which is named by a relative path.
    """
    root = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        root = root.parent  # shared by the workers, as for the programs of the tool
    template, computer = root / "hook-template", root / "hook-computer"
    with (root / "hook-template.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not template.exists():
            shutil.rmtree(computer, ignore_errors=True)  # of a run that has failed
            # The space shows whether something splits a path.
            repo = clone(computer / "the project", PROJECT)
            repo.git("remote", "set-url", "origin", "../the project-origin.git")
            write(repo.folder, {B: PROJECT[B] + CLEAN})
            result = tool(*HOOK, cwd=repo.folder)
            assert end(result) == said(0, f"{NONE}{OF_DISK}"), result.err
            repo.git("checkout", "--quiet", B)
            repo.git("switch", "--quiet", "--create", FEAT)
            computer.rename(template)
    return template


@pytest.fixture
def demo(built: Path, tool: Tool, tmp_path: Path, temporary: Path) -> Demo:
    """A copy of the project, whose folder of the hook an earlier push has made."""
    shutil.copytree(built, tmp_path / "work", symlinks=True)
    write(tmp_path / "work/the project", BESIDE)
    return Demo(Repository(tmp_path / "work/the project"), tool, temporary)


@pytest.fixture
def new(demo: Demo) -> Demo:
    """The same as a new clone, without a folder `build`."""
    shutil.rmtree(demo.folder / "build")
    return demo


@pytest.fixture
def with_tidy(
    programs: Mapping[str, Program], programs_home: Path, tmp_path: Path
) -> WithTidy:
    """Return the variables with which a script takes the place of clang-tidy."""

    def make(script: str) -> dict[str, str]:
        tidy = programs[CLANG_TIDY]
        home = with_other_tidy(programs_home, tmp_path / "data", tidy, script)
        return {"XDG_DATA_HOME": str(home)}

    return make


def lines_of(result: Result) -> list[str]:
    """Return the lines of the tool on standard error, without their mark."""
    mark = "devflow4qt: "
    lines = result.err.splitlines()
    return [line.removeprefix(mark) for line in lines if line.startswith(mark)]


def compiled(folder: Path) -> list[str]:
    """Return the names of the sources that were compiled in a build."""
    return sorted(path.name for path in folder.rglob("*.cpp.o"))


# --- What counts


@pytest.mark.scenario("hook", "Finding in a changed line")
@pytest.mark.scenario("hook", "First push of a clone")
def test_the_first_push_of_a_clone(new: Demo) -> None:
    """The old line 2 has a finding too, which does not count."""
    result = new.push(new.more(A, FINDING))
    assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(new)}")
    assert heads(result.out) == [zero(f"{new.folder}/{A}:4:23")]
    assert "1 file has changed lines, and clang-tidy looks at 1 source" in lines_of(
        result
    )
    assert notices(result.err) == []
    assert compiled(new.build) == []
    assert (new.build / FINISHED).exists()


@pytest.mark.scenario("hook", "Finding in an old line")
def test_a_finding_in_an_old_line(demo: Demo) -> None:
    result = demo.push(demo.more(A, CLEAN), "--verbose")
    assert end(result) == said(0, f"{NONE}{ONLY_FEAT}")
    assert heads(result.out) == []
    build = f"{re.escape(PLACE)} \\(Release\\) without Qt 6, compiled by GCC [0-9.]+"
    how = rf"^devflow4qt: detail: clang-tidy reads the sources as {build} does$"
    assert re.search(how, result.err, re.MULTILINE)


@pytest.mark.scenario("hook", "Finding that is no error")
def test_a_finding_that_is_no_error(demo: Demo) -> None:
    settings = f"{CHECKS}WarningsAsErrors: 'bugprone-*'\n"
    result = demo.push({TIDY_SETTINGS: settings, **demo.more(A, FINDING)})
    assert end(result) == said(
        0,
        f"1 finding in the changed lines of 1 file; 1 finding is no error{ONLY_FEAT}",
    )
    assert heads(result.out) == [
        f"{demo.folder}/{A}:4:23: warning: use nullptr [{NULLPTR}]"
    ]


@pytest.mark.scenario("hook", "Note in a changed line")
def test_a_note_in_a_changed_line(demo: Demo) -> None:
    moves = "  Value taken(std::move(value));\n  return"
    source = PROJECT[MOVES].replace("  return", moves)
    result = demo.push({TIDY_SETTINGS: f"Checks: '-*,{MOVED}'\n", MOVES: source})
    assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")
    place = f"{demo.folder}/{MOVES}"
    assert heads(result.out) == [
        f"{place}:5:10: error: 'value' used after it was moved "
        f"[{MOVED},-warnings-as-errors]"
    ]
    assert f"{place}:4:9: note: move occurred here\n" in result.out


@pytest.mark.scenario("hook", "Removal beside an addition")
def test_a_removal_beside_an_addition(demo: Demo) -> None:
    removed = PROJECT[B].replace("int b_more() { return 2; }\n", "")
    result = demo.push({**demo.more(A, CLEAN), B: removed})
    assert end(result) == said(0, f"{NONE}{ONLY_FEAT}")


# --- What is looked at


@pytest.mark.scenario("hook", "Unity build of a target")
def test_a_unity_build_of_a_target(demo: Demo) -> None:
    result = demo.push(demo.more("grouped/x.cpp", CLEAN))
    assert end(result) == said(
        1, f"a unity build hides grouped/x.cpp from clang-tidy; {HELPS_IN_UNITY}"
    )
    assert (demo.build / FINISHED).exists()  # nothing is wrong with the folder


@pytest.mark.scenario("hook", "Finding in a header")
def test_a_finding_in_a_header(demo: Demo) -> None:
    """The settings are only those of the sources, and two of these include it."""
    demo.repo.git("mv", TIDY_SETTINGS, f"src/{TIDY_SETTINGS}")
    result = demo.push(demo.more(HEADER, f"inline {FINDING}"))
    assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")
    assert heads(result.out) == [zero(f"{demo.folder}/{HEADER}:2:30")]
    assert f"{HEADER} is looked at through {A}" in lines_of(result)


@pytest.mark.scenario("hook", "Header that nobody can read")
def test_a_header_that_nobody_can_read(demo: Demo) -> None:
    result = demo.push(demo.more(HEADER, '#include "no_such.h"\n'))
    assert end(result) == said(
        1, f"the compiler cannot read {A}; {CORRECT}{CAN_BE_OLD}{again_of(demo)}"
    )
    assert f"{HEADER}:2:10: fatal error: " in result.err


@pytest.mark.scenario("hook", "Carriage return alone")
def test_a_carriage_return_alone(demo: Demo) -> None:
    """An old finding counts then, because nobody knows which lines are new for clang."""
    result = demo.push(demo.more(A, "// one\r// two\n"))
    assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")
    assert heads(result.out) == [zero(f"{demo.folder}/{A}:2:23")]
    assert any(
        line.startswith(f"all lines of {A} count, ") for line in notices(result.err)
    )


@pytest.mark.scenario("hook", "Header that is precompiled")
def test_a_finding_in_a_precompiled_header(demo: Demo) -> None:
    """Only the text that CMake has written includes it."""
    result = demo.push(demo.more(PRECOMPILED, f"inline {FINDING}"))
    assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")
    assert heads(result.out) == [zero(f"{demo.folder}/{PRECOMPILED}:2:30")]
    assert f"{PRECOMPILED} is looked at through src/p.cpp" in lines_of(result)


@pytest.mark.scenario("hook", "Header behind a generated one")
def test_a_header_behind_a_generated_one(demo: Demo) -> None:
    result = demo.push(demo.more(BEHIND, CLEAN))
    assert end(result) == said(0, f"{NONE}{ONLY_FEAT}")
    assert f"{BEHIND} is looked at through {W}" in lines_of(result)
    assert compiled(demo.build) == ["writer.cpp.o"]


@pytest.mark.scenario("hook", "Source for another system")
def test_a_source_for_another_system(demo: Demo) -> None:
    name = "src/port_win.cpp"
    result = demo.push(demo.more(name, FINDING))
    assert end(result) == said(
        0,
        "nothing was looked at; the changed lines are in 1 file that was left out, see "
        f"above: {name}{ONLY_FEAT}",
    )
    assert notices(result.err) == [
        f"not looked at: {name}: not compiled by the build of the hook"
    ]


@pytest.mark.scenario("hook", "Header that the settings leave out")
def test_a_header_that_the_settings_leave_out(demo: Demo) -> None:
    settings = f"{CHECKS}HeaderFilterRegex: 'src/.*'\n"
    files = {TIDY_SETTINGS: settings, **demo.more(HEADER, f"inline {FINDING}")}
    result = demo.push(files)
    assert end(result) == said(0, f"{NONE}{ONLY_FEAT}")
    assert notices(result.err) == [
        f"HeaderFilterRegex in {TIDY_SETTINGS} decides whether findings in {HEADER} "
        "count"
    ]


# --- What cannot be read


def test_a_source_that_the_compiler_refuses(demo: Demo) -> None:
    result = demo.push(demo.more(A, "#error no_way\n"), env={"LC_ALL": "C"})
    assert end(result) == said(
        1, f"the compiler cannot read {A}; {CORRECT}{CAN_BE_OLD}{again_of(demo)}"
    )
    assert f"{demo.folder}/{A}:4:2: error: " in result.err


def test_a_source_that_only_clang_refuses(new: Demo) -> None:
    text = f"{FINDING}#ifdef __clang__\n#error no_way\n#endif\n"
    result = new.push(new.more(A, text))
    assert end(result) == said(
        1,
        f"clang-tidy could not read {A}, so nobody knows all findings in the changed "
        f"lines of 1 file; 1 finding is shown above; {SWITCH_OFF}{ONLY_FEAT}{again_of(new)}",
    )
    assert f"{A}:6:2: error: no_way" in result.out + result.err


def test_a_header_that_cannot_be_made(new: Demo) -> None:
    files = {**new.more(W, CLEAN), **new.more("tools/writer.cpp", "#error no_way\n")}
    result = new.push(files)
    assert end(result) == said(
        1,
        f"not all files can be made that {W} and tools/writer.cpp need before they are "
        "compiled; correct what is reported above",
    )
    assert not (new.build / FINISHED).exists()


# --- Files that are not in the commit


@pytest.mark.scenario("hook", "Forgotten header")
def test_a_forgotten_header(demo: Demo) -> None:
    """Of one that git ignores the project knows that it is not in git."""
    text = demo.more(A, '#include "b.h"\n')
    env = told(demo.repo.commit(text))
    write(demo.folder, {"src/b.h": CLEAN})
    assert end(demo.run(env=env)) == said(
        1, f"{NOT_IN_GIT.format('src/b.h')}; {NONE}{ONLY_FEAT}"
    )
    write(demo.folder, {".git/info/exclude": "b.h\n"})
    assert end(demo.run(env=env)) == said(0, f"{NONE}{ONLY_FEAT}")


def test_a_forgotten_link_to_a_folder(demo: Demo) -> None:
    """The header is in git, but not the way to it."""
    text = demo.more(A, '#include "alias/behind.h"\n')
    env = told(demo.repo.commit(text))
    (demo.folder / "src/alias").symlink_to("../include")
    assert end(demo.run(env=env)) == said(
        1, f"{NOT_IN_GIT.format('src/alias')}; {NONE}{ONLY_FEAT}"
    )


@pytest.mark.scenario("hook", "Build that git does not ignore")
def test_a_build_that_git_does_not_ignore(new: Demo) -> None:
    new.repo.git("rm", "--quiet", ".gitignore")
    assert end(new.push(new.more(W, CLEAN))) == said(0, f"{NONE}{ONLY_FEAT}")
    assert (new.build / "written.h").read_text(encoding="utf-8") == WRITTEN
    assert new.repo.git("status", "--porcelain") == "?? build/"


def test_a_build_that_is_a_link(new: Demo, tmp_path: Path) -> None:
    """A pattern such as `/build/` does not match a link, so git names it as new."""
    env = told(new.repo.commit(new.more(W, CLEAN)))
    disk = tmp_path / "another disk"
    disk.mkdir()
    (new.folder / "build").symlink_to(disk)
    assert new.repo.git("status", "--porcelain") == "?? build"
    assert end(new.run(env=env)) == said(0, f"{NONE}{ONLY_FEAT}")


@pytest.mark.scenario("hook", "Files that change meanwhile")
def test_files_that_change_meanwhile(
    demo: Demo, tool: Tool, with_tidy: WithTidy
) -> None:
    script = """echo '// more' >>"$file"\nreal "$@\""""
    commit = demo.repo.commit(demo.more(A, FINDING))
    env = {**told(commit), **with_tidy(script)}
    result = tool(*HOOK, cwd=demo.folder, env=env)
    assert end(result) == said(
        1,
        f"{A} has changed while the hook ran, so the result is not for the pushed "
        "commit; commit it or take it back, and push again; when the project writes it "
        f"while it is configured, let it write into the build folder instead{ONLY_FEAT}",
    )


def test_a_tracked_file_that_configuring_writes(demo: Demo, tool: Tool) -> None:
    """Every push would end so, and git stash does not help."""
    lists = demo.more(LISTS, 'file(APPEND "${CMAKE_SOURCE_DIR}/tools/notes" "x\\n")\n')
    env = told(demo.repo.commit({**lists, "tools/notes": "", **demo.more(A, CLEAN)}))
    result = tool(*HOOK, cwd=demo.folder, env=env)
    assert result.status == 1
    assert result.last.startswith(
        "devflow4qt: tools/notes has changed while the hook ran, "
    )
    assert "git stash" not in result.err


# --- By hand


@pytest.mark.scenario("hook", "Before the next commit")
def test_before_the_next_commit(demo: Demo, programs_home: Path) -> None:
    """The user takes the command from the end of the last line."""
    result = demo.push(demo.more(A, FINDING))
    assert result.status == 1
    text = (demo.folder / A).read_text(encoding="utf-8")
    write(demo.folder, {A: text.replace(FINDING, CORRECTED)})
    command = result.last.rpartition(": ")[2]
    again = run_in(demo.folder, command, {"XDG_DATA_HOME": str(programs_home)})
    assert end(again) == said(0, f"{NONE}{OF_DISK}")


@pytest.mark.scenario("hook", "New file")
def test_a_new_file(demo: Demo) -> None:
    lists = demo.more(LISTS, "target_sources(demo PRIVATE src/new.cpp)\n")
    write(demo.folder, {**lists, "src/new.cpp": FINDING})
    result = demo.run()
    assert end(result) == said(1, f"{ONE}{OF_DISK}{AGAIN}")
    assert heads(result.out) == [zero(f"{demo.folder}/src/new.cpp:1:23")]


@pytest.mark.scenario("hook", "Dry run by hand")
def test_a_dry_run_by_hand(new: Demo, tmp_path: Path) -> None:
    """Whoever has no program of the tool yet hears what a real run would install."""
    write(new.folder, new.more(A, FINDING))
    data = tmp_path / "data"
    result = new.run("--dry-run", env={"XDG_DATA_HOME": str(data)})
    assert end(result) == said(
        0,
        "1 file has new or changed lines, and a real run would look at those that the "
        f"build uses{OF_DISK}; this dry run has changed nothing",
    )
    assert lines_of(result)[0] == f"{A} has new or changed lines"
    assert not (new.folder / "build").exists()
    assert not data.exists()


def test_a_dry_run_of_a_push(demo: Demo) -> None:
    before = snapshot(demo.folder / "build")
    result = demo.push(demo.more(A, FINDING), "--dry-run")
    assert end(result) == said(
        0,
        "1 file has new or changed lines, and a real run would look at those that the "
        f"build uses{ONLY_FEAT}; this dry run has changed nothing",
    )
    assert len(cmake_lines(result.out)) == 1
    assert snapshot(demo.folder / "build") == before


# --- The build


GUI: Final = "src/gui.cpp"
EXTRA: Final = "src/extra.cpp"


@pytest.fixture
def compiler(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A file that gets the arguments of each start of the compiler."""
    log, folder = tmp_path / "compiler.log", tmp_path / "bin"
    folder.mkdir()
    program = shutil.which("g++")
    script = f"#!/bin/sh\nprintf '%s\\n' \"$*\" >>'{log}'\nexec '{program}' \"$@\"\n"
    (folder / "g++").write_text(script, encoding="utf-8")
    (folder / "g++").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return log


def asked_and_compiled(log: Path) -> tuple[list[str], list[str]]:
    """Return about which sources the compiler was asked, and which it has compiled.

    What CMake itself compiles to know the compiler is left out, and the log is emptied.
    """
    lines = log.read_text(encoding="utf-8").splitlines()
    log.unlink()
    names = [re.findall(r"/(?:src|tools)/(\w+\.cpp)(?!\.)", line) for line in lines]
    asked = [
        name[-1]
        for name, line in zip(names, lines, strict=True)
        if name and " -M " in line
    ]
    made = [
        name[-1]
        for name, line in zip(names, lines, strict=True)
        if name and " -M " not in line
    ]
    return asked, made


@pytest.mark.scenario("hook", "Second push")
def test_a_second_push(new: Demo, compiler: Path) -> None:
    """The program is built for the first one. It is not even looked at in the second."""
    assert end(new.push(new.more(W, CLEAN))) == said(0, f"{NONE}{ONLY_FEAT}")
    assert asked_and_compiled(compiler) == (["w.cpp"], ["writer.cpp"])
    made = {
        name: (new.build / name).stat().st_mtime_ns for name in ("writer", "written.h")
    }
    new.repo.push(FEAT)
    result = new.push(new.more(A, CLEAN))
    assert end(result) == said(0, f"{NONE}{ONLY_FEAT}")
    assert asked_and_compiled(compiler) == (["a.cpp"], [])
    for name, when in made.items():
        assert (new.build / name).stat().st_mtime_ns == when


@pytest.mark.scenario("hook", "Option of a start by hand")
def test_an_option_of_a_start_by_hand(demo: Demo) -> None:
    write(demo.folder, demo.more(GUI, FINDING))
    by_hand = demo.run("-DWITH_GUI=OFF")
    assert by_hand.status == 0
    assert by_hand.last.startswith("devflow4qt: nothing was looked at; ")
    assert end(demo.push()) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")


@pytest.mark.scenario("hook", "Option that the project changes")
def test_an_option_that_the_project_changes(demo: Demo) -> None:
    text = PROJECT[LISTS].replace('WITH_EXTRA "" OFF', 'WITH_EXTRA "" ON')
    result = demo.push({LISTS: text, **demo.more(EXTRA, FINDING)})
    assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")


@pytest.mark.scenario("hook", "Build that is broken")
def test_a_build_that_is_broken(demo: Demo) -> None:
    log = demo.build / ".ninja_log"
    log.unlink(missing_ok=True)
    log.mkdir()
    (log / "file").touch()
    broken = demo.push(demo.more(W, FINDING))
    assert [line for line in broken.err.splitlines() if line.startswith(ONCE_MORE)]
    shutil.rmtree(demo.build)
    in_a_new_one = demo.push()
    assert (
        end(broken) == end(in_a_new_one) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")
    )
    assert heads(broken.out) == heads(in_a_new_one.out)
    assert len(heads(broken.out)) == 1


def test_a_file_that_can_be_made_only_once(demo: Demo) -> None:
    """Only a source that needs it includes the header, which nobody could look at."""
    lists = """
add_custom_command(OUTPUT linked.h VERBATIM DEPENDS linked.in
    COMMAND ln -s "${CMAKE_SOURCE_DIR}/linked.in" linked.h)
add_library(links STATIC src/links.cpp "${CMAKE_CURRENT_BINARY_DIR}/linked.h")
target_include_directories(links PRIVATE include "${CMAKE_CURRENT_BINARY_DIR}")
"""
    files = {
        "linked.in": '#include "end.h"\n',
        "include/end.h": "int end();\n",
        "src/links.cpp": '#include "linked.h"\n',
    }
    assert end(demo.push({**demo.more(LISTS, lists), **files})) == said(
        0, f"{NONE_OF_TWO}{ONLY_FEAT}"
    )
    demo.repo.push(FEAT)
    result = demo.push(
        {**demo.more("linked.in", "\n"), **demo.more("include/end.h", FINDING)}
    )
    assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")
    (why,) = [line for line in result.err.splitlines() if line.startswith(ONCE_MORE)]
    assert "src/links.cpp" in why


@pytest.mark.scenario("hook", "Folder of somebody else")
def test_a_folder_of_somebody_else(new: Demo) -> None:
    write(new.build, {"notes.txt": "mine\n"})
    before = snapshot(new.folder / "build")
    result = new.push(new.more(A, CLEAN))
    assert end(result) == said(
        2,
        f"{new.build} is not empty, and no devflow4qt-info.txt in it says that the hook "
        "has made it; look into it, and move it away or remove it",
    )
    assert snapshot(new.folder / "build") == before


@pytest.mark.scenario("hook", "Computer without a compiler")
def test_a_computer_without_a_compiler(demo: Demo, tmp_path: Path) -> None:
    folder = tmp_path / "bin"
    folder.mkdir()
    git = shutil.which("git")
    assert git
    (folder / "git").symlink_to(git)
    result = demo.push(demo.more(A, CLEAN), env={"PATH": str(folder)})
    assert end(result) == said(
        3,
        f"CMake has found no C++ compiler for {PLACE}; install one, on Ubuntu with: sudo "
        "apt install g++",
    )


@pytest.mark.scenario("hook", "Project that cannot be configured")
def test_a_project_that_cannot_be_configured(demo: Demo) -> None:
    lists = demo.more(LISTS, 'message(FATAL_ERROR "no_way")\n')
    result = demo.push({**lists, **demo.more(A, CLEAN)})
    assert end(result) == said(
        1, f"configuring {PLACE} with CMake failed; correct what is reported above"
    )
    assert "no_way" in result.err
    assert CANNOT_BE_CONFIGURED in result.err.splitlines()


@pytest.mark.scenario("hook", "Linked worktree")
def test_a_linked_worktree(tool: Tool, tmp_path: Path, temporary: Path) -> None:
    """The project fetches a library with git, twice into the same folder."""
    part = "add_library(part INTERFACE)\ntarget_include_directories(part INTERFACE .)\n"
    library = clone(tmp_path / "library", {LISTS: part, "part.h": CLEAN})
    lists = f"""\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES CXX)
include(FetchContent)
FetchContent_Declare(part GIT_REPOSITORY "{library.folder}" GIT_TAG {MAIN})
FetchContent_MakeAvailable(part)
add_library(demo STATIC {A})
target_link_libraries(demo PRIVATE part)
"""
    files = {**IGNORES_BUILD, TIDY_SETTINGS: CHECKS, LISTS: lists, A: CLEAN}
    repo = clone(tmp_path / "demo", files)
    repo.git("worktree", "add", "--quiet", "-b", FEAT, "../tree")
    tree = Demo(Repository(tmp_path / "tree"), tool, temporary)
    folder = tree.repo.git("rev-parse", "--absolute-git-dir")
    # What git gives to a hook for a push from there, and the index as for a commit.
    env = {"GIT_DIR": folder, "GIT_PREFIX": "", "GIT_INDEX_FILE": f"{folder}/index"}
    before = None
    for _ in range(2):
        commit = tree.repo.commit({A: f'#include "part.h"\n{FINDING}'})
        before = snapshot(repo.folder)
        result = tree.run(env={**env, **told(commit)})
        assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(tree)}")
        assert snapshot(repo.folder) == before
        assert (tree.build / "_deps/part-src/part.h").is_file()


# --- Runs beside each other, and runs that do not end by themselves

# Notes when clang-tidy begins and ends. With the file `both` two wait for each other.
NOTES: Final = """\
echo begin >>"$DEMO_HOLD/notes"
n=0
while [ -e "$DEMO_HOLD/both" ] && [ "$(wc -l <"$DEMO_HOLD/notes")" -lt 2 ]; do
    sleep 0.05
    n=$((n + 1))
    [ "$n" -lt 1200 ] || exit 1
done
real "$@"
echo end >>"$DEMO_HOLD/notes"
"""


def test_how_many_run_at_the_same_time(
    demo: Demo,
    holds: Holds,  # noqa: F811
    with_tidy: WithTidy,
) -> None:
    """The option wins over the variable."""
    env = {**holds.env, **with_tidy(NOTES), "CMAKE_BUILD_PARALLEL_LEVEL": "1"}
    notes = holds.folder / "notes"
    result = demo.push({**demo.more(A, CLEAN), **demo.more(MOVES, CLEAN)}, env=env)
    assert end(result) == said(0, f"{NONE_OF_TWO}{ONLY_FEAT}")
    assert notes.read_text(encoding="utf-8").split() == ["begin", "end"] * 2
    notes.unlink()
    (holds.folder / "both").touch()
    assert end(demo.push({}, "-j", "2", env=env)) == end(result)
    assert notes.read_text(encoding="utf-8").split() == ["begin"] * 2 + ["end"] * 2


def test_a_request_to_stop(
    demo: Demo,
    start: Start,
    holds: Holds,  # noqa: F811
    with_tidy: WithTidy,
) -> None:
    script = f"""\
echo >"$DEMO_HOLD/{CLANG_TIDY}.reached"
exec sleep {holds.env["DEMO_MARK"]}
"""
    commit = told(demo.repo.commit(demo.more(A, CLEAN)))
    env = {**commit, **holds.env, **with_tidy(script)}
    with running(start, demo.folder, *HOOK, env=env) as process:
        holds.wait(process, CLANG_TIDY)
        below = Below(process.pid)
        below.look()
        process.send_signal(signal.SIGTERM)
        assert process.wait(LIMIT_S) == 1, said_beside(demo.folder)
        assert below.running() == {}
    last = said_beside(demo.folder).splitlines()[-1]
    assert (1, last) == said(1, "stopped by SIGTERM")
    assert not (demo.build / FINISHED).exists()
    assert list(demo.temporary.iterdir()) == []


@pytest.mark.scenario("hook", "Two at the same time")
def test_two_at_the_same_time(demo: Demo, start: Start, holds: Holds) -> None:  # noqa: F811
    moment = holds.put(WRITES, "strict-gcc")
    env = told(demo.repo.commit(demo.more(W, CLEAN)))
    with running(start, demo.folder, *HOOK, env={**env, **holds.env}) as first:
        holds.wait(first, moment)
        assert end(demo.run()) == said(1, IN_USE.format(demo.folder))
        assert first.poll() is None
        holds.release()
        assert first.wait(LIMIT_S) == 0, said_beside(demo.folder)
    last = said_beside(demo.folder).splitlines()[-1]
    assert (0, last) == said(0, f"{NONE}{ONLY_FEAT}")


@pytest.mark.scenario("hook", "Run that was stopped")
def test_a_run_that_was_stopped(demo: Demo, start: Start, holds: Holds) -> None:  # noqa: F811
    """The header is only half written then, and looks as new as it can be."""
    moment = holds.put(WRITES, "strict-gcc")
    env = told(demo.repo.commit(demo.more(W, CLEAN)))
    with running(start, demo.folder, *HOOK, env={**env, **holds.env}) as first:
        holds.wait(first, moment)
        written = demo.build / "written.h"
        assert written.read_text(encoding="utf-8") == WRITTEN.splitlines(True)[0]
        kill_all(first)
    holds.release()
    shutil.rmtree(demo.temporary)
    demo.temporary.mkdir()  # what a killed compiler has left is not of the next run
    assert end(demo.run(env=env)) == said(0, f"{NONE}{ONLY_FEAT}")
    assert written.read_text(encoding="utf-8") == WRITTEN


# --- The Qt

WITH_QT: Final = f"""\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES CXX)
{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)
add_library(demo STATIC {A})
"""


@pytest.mark.scenario("hook", "Fresh clone")
@pytest.mark.scenario("hook", "Another Qt")
def test_a_fresh_clone(tool: Tool, home: Path, tmp_path: Path, temporary: Path) -> None:
    """The hook takes the Qt of `build/dev`, which the offered command makes."""
    old = fake_qt(home / "Qt/6.8.3" / KIT, "6.8.3")
    files = {**IGNORES_BUILD, TIDY_SETTINGS: CHECKS, LISTS: WITH_QT, A: CLEAN}
    demo = Demo(clone(tmp_path / "demo", files), tool, temporary)
    demo.repo.git("switch", "--quiet", "--create", FEAT)
    env = told(demo.repo.commit(demo.more(A, CORRECTED)))
    result = demo.run(env=env)
    assert end(result) == said(
        3,
        f"CMake has found no Qt 6 for {PLACE}; build with a Qt of ~/Qt by one of the "
        "commands above, the newest first",
    )
    line = f"devflow4qt build --project {demo.folder} --qt-path {old}"
    assert line in result.err.splitlines()
    assert tool(*line.split()[1:], cwd=demo.folder).status == 0
    assert end(demo.run(env=env)) == said(0, f"{NONE}{ONLY_FEAT}")
    new = fake_qt(home / "Qt/6.10.1" / KIT, "6.10.1")
    shutil.rmtree(demo.folder / "build/dev")
    assert tool("build", "--qt-path", str(new), cwd=demo.folder).status == 0
    write(demo.build, {"left": ""})
    result = demo.run(env=env)
    assert end(result) == said(0, f"{NONE}{ONLY_FEAT}")
    (why,) = [line for line in result.err.splitlines() if line.startswith(ONCE_MORE)]
    assert f" now it is made with Qt 6.10.1 in {new}, compiled by " in why
    assert not (demo.build / "left").exists()


FORM: Final = """\
<ui version="4.0"><class>Form</class><widget class="QWidget" name="Form"/></ui>
"""


@pytest.mark.qt
@pytest.mark.scenario("hook", "Generated header")
@pytest.mark.scenario("hook", "Another Qt")
def test_a_generated_header(
    tool: Tool,
    programs: Mapping[str, Program],
    qts: Pair,  # noqa: F811
    tmp_path: Path,
    temporary: Path,
) -> None:
    lists = f"""\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_AUTOUIC ON)
find_package(Qt6 REQUIRED COMPONENTS Widgets)
add_library(demo STATIC {A} src/form.ui)
target_link_libraries(demo PRIVATE Qt6::Widgets)
"""
    source = '#include "ui_form.h"\nvoid form(QWidget *w) { Ui::Form().setupUi(w); }\n'
    files = {TIDY_SETTINGS: CHECKS, LISTS: lists, A: source, "src/form.ui": FORM}
    demo = Demo(clone(tmp_path / "demo", {**IGNORES_BUILD, **files}), tool, temporary)
    demo.repo.git("switch", "--quiet", "--create", FEAT)
    env = told(demo.repo.commit(demo.more(A, FINDING)))
    for qt in qts:
        prefix = {} if str(qt.folder) == "/usr" else {PREFIXES: str(qt.folder)}
        shutil.rmtree(demo.folder / "build/dev", ignore_errors=True)
        dev = plain_cmake(programs, demo.folder, env=prefix)
        assert dev.returncode == 0, dev.stderr
        result = demo.run(env=env)
        assert end(result) == said(1, f"{ONE}{ONLY_FEAT}{again_of(demo)}")
        assert heads(result.out) == [zero(f"{demo.folder}/{A}:3:23")]
        assert len(list(demo.build.rglob("ui_form.h"))) == 1
        assert compiled(demo.build) == []
    (why,) = [line for line in result.err.splitlines() if line.startswith(ONCE_MORE)]
    assert f" now it is made with Qt {qts.new.version} in {qts.new.folder}, " in why

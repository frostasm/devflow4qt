"""The general rules of `hook pre-push`, in combinations from PICT.

`data/hook.pict` says what the columns of `data/hook.tsv` mean and how the table is made,
`hook_rules.py` what has to hold for every row. No result is written by hand: what becomes
of a run follows from the small model in `expect()`.

A row has a clone of its own, whose `main` was pushed to a remote beside it, with a branch
`feat` checked out. A runner is stood in for by its variables. The hook empties folders and
starts programs, so it gets only projects below the folder of pytest.
"""

import csv
import fcntl
import os
import shlex
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from devflow4qt.check_folders import FINISHED
from devflow4qt.output import COMMAND, Status
from devflow4qt.programs import CLANG_TIDY, versions_of_the_tool
from tests.hook_rules import (
    CAN_BE_OLD,
    EARLIER,
    STALE,
    Case,
    End,
    Expected,
    check_rules,
)
from tests.processes import LIMIT_S
from tests.rules import SECRET, SECRET_NAME, VERBOSE
from tests.samples_check import CHECKS, NULLPTR, TIDY_SETTINGS
from tests.samples_format import write
from tests.samples_push import FEAT, MAIN, ONLY_FEAT, Repository, repository, told
from tests.support import Result

type Row = Mapping[str, str]

TABLE: Final = Path(__file__).parent / "data/hook.tsv"
NOT_GIVEN: Final = "-"
PLACE: Final = Path("build/pre-push")
CONFIGURED: Final = PLACE / "strict-gcc"
MISSING: Final = "2" * 40  # a commit that no clone has

A: Final = "src/a.cpp"
B: Final = "src/b.cpp"
HEADER: Final = "include/a.h"
NEW: Final = "src/new.cpp"  # git does not know it
UNUSED: Final = "todo.txt"  # git does not know it, and nothing uses it
README: Final = "README.md"
# A program of the project writes a header that `A` includes.
PROJECT: Final = {
    "CMakeLists.txt": """\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES CXX)

add_executable(make_header tools/make.cpp)
set(made "${CMAKE_CURRENT_BINARY_DIR}/made.h")
add_custom_command(OUTPUT "${made}" COMMAND make_header "${made}" VERBATIM)
add_library(demo STATIC src/a.cpp src/b.cpp "${made}")
target_include_directories(demo PRIVATE include "${CMAKE_CURRENT_BINARY_DIR}")
if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/src/new.cpp")
    target_sources(demo PRIVATE src/new.cpp)
endif()
""",
    "tools/make.cpp": """\
#include <cstdio>
int main(int, char **argv) {
  std::FILE *file = std::fopen(argv[1], "w");
  std::fputs("int made();\\n", file);
  return std::fclose(file);
}
""",
    A: '#include "a.h"\n#include "made.h"\nint a() { return made(); }\nint more();\n',
    B: '#include "a.h"\nint *old() { return 0; }\nint b() { return 1; }\n',
    HEADER: "int a();\n",
}
CLEAN: Final = "int clean() { return 1; }\n"
FINDING: Final = "int *added() { return 0; }\n"
# What a push changes, as the values of `LINES` say it: the file, and its new content.
CHANGES: Final = {
    "none": (README, "Demo.\nMore.\n"),
    "clean": (A, PROJECT[A] + CLEAN),
    "finding": (A, PROJECT[A] + FINDING),
    # Above the old finding, so it stays in a line that was there before.
    "old": (B, PROJECT[B].replace("int *old()", f"{CLEAN}int *old()")),
    "removed": (A, PROJECT[A].replace("int more();\n", "")),
    "header": (HEADER, PROJECT[HEADER] + "inline " + FINDING),
    "error": (A, PROJECT[A] + "#error no_way\n"),
}
# The place of the finding in the new line.
FOUND: Final = {"finding": (A, "5:23"), "header": (HEADER, "2:30")}
SETTINGS: Final = {
    "one": CHECKS,
    "off": "Checks: '-*'\n",
    "~unknown": f"{CHECKS}NoSuchKey: true\n",
}
DEFINES: Final = {NOT_GIVEN: (), "one": ("-DDEMO=1",), "~broken": ("-DDEMO",)}
# A compiler that notes that it has been started, and is the real one then.
WRAPPER: Final = """\
#!/bin/sh
echo "$0" >>"$COMPILER_LOG"
exec {compiler} "$@"
"""


def rows() -> list[Row]:
    """Return the rows of the table."""
    with TABLE.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


def project_of(root: Path, row: Row) -> Path:
    work = root / "work"
    return work / "app" if row["PLACE"] == "below" else work


def cwd_of(root: Path, row: Row) -> Path:
    project = project_of(root, row)
    return {"project": project, "inside": project / "src", "away": root / "away"}[
        row["CWD"]
    ]


def changed_files(row: Row) -> list[str]:
    """Return the C++ files with new lines, from the folder of the project."""
    name = CHANGES[row["LINES"]][0]
    found = [] if row["LINES"] in ("none", "removed") else [name]
    # A push brings only what is committed; by hand also a new file counts.
    if row["TREE"] == "untracked" and row["RUNNER"] == NOT_GIVEN:
        found.append(NEW)
    return sorted(found)


def options_of(root: Path, row: Row) -> list[str]:
    """Return the options of a row, in the order in which an offered command has them."""
    project = project_of(root, row)
    options = ["--project", str(project)] if row["CWD"] == "away" else []
    options += DEFINES[row["DEFINE"]]
    if row["JOBS"] == "two":
        options += ["--jobs", "2"]
    if row["VERBOSE"] == "on":
        options.append(VERBOSE)
    return options


def whose(row: Row) -> str:
    """Return the end of a last line, which says what it is about."""
    return (
        "; this is about what is on the disk"
        if row["RUNNER"] == NOT_GIVEN
        else ONLY_FEAT
    )


class Situation:
    """What the model knows about a row.

    Attributes:
        project: The folder of the project.
        cwd: The current folder of the runs.
        is_push: Whether a runner names a push.
        files: The C++ files with new lines, from the folder of the project.
    """

    def __init__(self, root: Path, row: Row) -> None:
        self.root = root
        self.row = row
        self.project = project_of(root, row)
        self.cwd = cwd_of(root, row)
        self.is_push = row["RUNNER"] != NOT_GIVEN
        self.files = changed_files(row)

    def name(self, path: str) -> str:
        """Return how a message names a file of the project."""
        return os.path.relpath(self.project / path, self.cwd)

    def stops(self, end: End, status: int, last: str) -> Expected:
        """A run that ends before anything is configured, as the dry run does.

        A dry run says of what would fail a real run that it would, and ends with 0.
        """
        refused = status == Status.FAILED
        dry_last = f"a real run would fail: {last}" if refused else last
        dry_status = Status.DONE if refused else status
        has_no_lines = end in (End.WRONG_DEFINE, End.MISSING_COMMIT)
        named = () if has_no_lines else map(self.name, self.files)
        return Expected(end, status, last, dry_status, dry_last, frozenset(named))

    def nothing(self, end: End, words: str) -> Expected:
        """A run that has nothing to look at."""
        about = ONLY_FEAT if self.is_push else ""
        return self.stops(end, Status.DONE, f"nothing was looked at{words}{about}")


def expect(root: Path, row: Row) -> Expected:
    """Say what a run has to end with, as the requirements of the hook say it."""
    situation = Situation(root, row)
    return (
        _before_the_lines(situation)
        or _before_the_settings(situation)
        or _at_the_settings(situation)
        or _at_the_folder(situation)
        or _after_configuring(situation)
    )


def _before_the_lines(situation: Situation) -> Expected | None:
    """Return the end for wrong arguments and for a commit that is not there."""
    if situation.row["DEFINE"] == "~broken":
        last = (
            "argument -D: it has to be NAME=VALUE, not 'DEMO'; see devflow4qt hook "
            "--help"
        )
        return situation.stops(End.WRONG_DEFINE, Status.WRONG, last)
    if situation.row["RUNNER"] == "~missing":
        return situation.stops(
            End.MISSING_COMMIT,
            Status.FAILED,
            f"the runner of the hook says that the push is for {MISSING}, but this clone has "
            "no such commit; push a commit that is there",
        )
    return None


def _before_the_settings(situation: Situation) -> Expected | None:
    """Return the end without new lines, or with other files than those of the push."""
    row, cwd = situation.row, situation.cwd
    if not situation.files:
        what = FEAT if situation.is_push else "what is on the disk"
        place = " in app" if row["PLACE"] == "below" else ""
        return situation.nothing(
            End.NOTHING_NEW, f": {what} has no new or changed line of C or C++{place}"
        )
    start = "and the hook looks at the files on the disk"
    if situation.is_push and row["TREE"] == "~other":
        return situation.stops(
            End.OTHER_COMMIT,
            Status.FAILED,
            f"this push is for {FEAT}, but another commit is checked out, {start}; switch to "
            f"it first with git switch {FEAT}, and push again, or push from the worktree "
            "that has it",
        )
    if situation.is_push and row["TREE"] == "staged":
        readme = os.path.relpath(situation.root / "work" / README, cwd)
        return situation.stops(
            End.CHANGED_FILE,
            Status.FAILED,
            f"{readme} is not as in the pushed commit, {start}; put your changes away "
            "with git stash, push again, and get them back with git stash pop --index",
        )
    return None


def _at_the_settings(situation: Situation) -> Expected | None:
    """Return the end without a check that is switched on, or with a broken file."""
    project, files = situation.project, situation.files
    names = [situation.name(path) for path in files]
    listed = " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))
    match situation.row["SETTINGS"]:
        case "none":
            return situation.nothing(
                End.NO_SETTINGS,
                f": no C or C++ source in {project} has settings for clang-tidy; put a "
                ".clang-tidy, such as one with the line Checks: 'bugprone-*', into this "
                "folder",
            )
        case "off":
            who = "source of the project" if HEADER in files else "changed source"
            return situation.nothing(
                End.NO_CHECKS,
                f" in {listed}: no {who} has a .clang-tidy in its folder or above it "
                "that switches a check on; the line Checks: 'bugprone-*' does that",
            )
        case "~unknown":
            version = versions_of_the_tool()[CLANG_TIDY]
            return situation.stops(
                End.BROKEN_SETTINGS,
                Status.WRONG,
                f"clang-tidy {version} does not accept {project / TIDY_SETTINGS}; "
                "correct what is reported above, or choose another version: name "
                "clang-tidy in the group dev of pyproject.toml, and run uv lock",
            )
    return None


def _at_the_folder(situation: Situation) -> Expected | None:
    """Return the end for a folder that the hook may not empty."""
    folder = situation.project / CONFIGURED
    match situation.row["FOLDER"]:
        case "~foreign":
            return situation.stops(
                End.FOREIGN_FOLDER,
                Status.WRONG,
                f"{folder} is not empty, and no devflow4qt-info.txt in it says that "
                "the hook has made it; look into it, and move it away or remove it",
            )
        case "~link":
            return situation.stops(
                End.LINKED_FOLDER,
                Status.WRONG,
                f"{folder} is a link, but a build of this command needs a folder of "
                "its own there; remove the link",
            )
    return None


def _after_configuring(situation: Situation) -> Expected:
    """Say what a run ends with that gets as far as to configure the project."""
    row = situation.row
    looked = f"{len(situation.files)} file{'' if len(situation.files) == 1 else 's'}"
    have = "has" if len(situation.files) == 1 else "have"
    dry_last = (
        f"{looked} {have} new or changed lines, and a real run would look at those that "
        f"the build uses{whose(row)}; this dry run has changed nothing"
    )

    def ends(
        end: End,
        status: int,
        last: str,
        *,
        findings: Sequence[str] = (),
        pasted: str = "",
        is_complete: bool = True,
    ) -> Expected:
        return Expected(
            end,
            status,
            last,
            Status.DONE,
            dry_last,
            frozenset(map(situation.name, situation.files)),
            findings=tuple(findings),
            configures=True,
            keeps=row["FOLDER"] == "earlier" and is_complete,
            is_complete=is_complete,
            pasted=pasted,
        )

    if row["COMPILER"] == "~missing":
        last = (
            f"CMake has found no C++ compiler for {CONFIGURED}; install one, on Ubuntu "
            "with: sudo apt install g++"
        )
        return ends(End.NO_COMPILER, Status.MISSING, last, is_complete=False)
    options = options_of(situation.root, row)
    if situation.is_push and row["CWD"] != "away":  # then a push names the folder too
        options = ["--project", str(situation.project), *options]
    again = shlex.join([COMMAND, "hook", *options, "pre-push"])
    again = f"; to look again before the next commit: {again}"
    if row["LINES"] == "error":
        # The folder of an earlier run can be the reason; after the first run all are.
        first = f"the compiler cannot read {situation.name(A)}; "
        first += "correct what is shown above"
        can_be_old = CAN_BE_OLD.format(situation.name(str(CONFIGURED)))
        old = can_be_old if row["FOLDER"] == "earlier" else ""
        return ends(
            End.UNREADABLE,
            Status.FAILED,
            f"{first}{old}{again}",
            pasted=f"{first}{can_be_old}{again}",
        )
    findings = []
    if row["LINES"] in FOUND:
        path, place = FOUND[row["LINES"]]
        findings.append(
            f"{situation.project / path}:{place}: error: use nullptr "
            f"[{NULLPTR},-warnings-as-errors]"
        )
    if findings:
        end, status = End.FINDING, Status.FAILED
        found = (
            "1 finding in the changed lines of {}; correct what is shown above, or "
            "switch a check off in .clang-tidy"
        )
        last = f"{found.format(looked)}{whose(row)}{again}"
        # By hand, as the command is pasted, a new source counts too.
        by_hand = len(changed_files({**row, "RUNNER": NOT_GIVEN}))
        on_disk = f"{by_hand} file{'' if by_hand == 1 else 's'}"
        pasted = f"{found.format(on_disk)}; this is about what is on the disk{again}"
    else:
        end, status = End.CLEAN, Status.DONE
        last = f"no finding in the changed lines of {looked}{whose(row)}"
        pasted = ""
    if situation.is_push and row["TREE"] == "untracked":
        end, status = End.UNKNOWN_FILE, Status.FAILED
        last = (
            f"{situation.name(NEW)} is new, and git neither knows nor ignores it, so "
            "the push would come without this file, which was used here; add it to git "
            f"and commit it, or let git ignore it; {last}"
        )
    return ends(end, status, last, findings=findings, pasted=pasted)


def clone_of(root: Path, row: Row) -> tuple[Repository, str]:
    """Make the clone of a row, with its change and the state of its work tree.

    Returns:
        The repository, and the name of the commit of `feat`. By hand the change is not
        committed, so `feat` has the commit of `main`.
    """
    project = project_of(root, row)
    inside = f"{project.relative_to(root / 'work')}/".removeprefix("./")
    files = {f"{inside}{name}": text for name, text in PROJECT.items()}
    if row["SETTINGS"] in SETTINGS:
        files[f"{inside}{TIDY_SETTINGS}"] = SETTINGS[row["SETTINGS"]]
    files[README] = "Demo.\n"
    files[".gitignore"] = "build/\n*.log\n"
    repo = repository(root / "work", files)
    write(repo.folder, {"run.log": "ignored\n", "build/notes.txt": "mine\n"})
    repo.add_remote()
    repo.push(MAIN)
    repo.git("switch", "--quiet", "--create", FEAT)
    name, text = CHANGES[row["LINES"]]
    place = name if name == README else f"{inside}{name}"
    if row["RUNNER"] == NOT_GIVEN:
        write(repo.folder, {place: text})
        commit = repo.git("rev-parse", "HEAD")
    else:
        commit = repo.commit({place: text})
    match row["TREE"]:
        case "staged":
            write(repo.folder, {README: "Demo.\nMore.\nStaged.\n"})
            repo.git("add", README)
        case "untracked":
            write(repo.folder, {f"{inside}{NEW}": "int fresh() { return 4; }\n"})
        case "unused":
            write(repo.folder, {f"{inside}{UNUSED}": "later\n"})
        case "~other":
            repo.git("switch", "--quiet", MAIN)
    return repo, commit


def place_folder(root: Path, row: Row, template: Path) -> None:
    """Put into `build/pre-push` what the row says is there."""
    build = project_of(root, row) / PLACE
    folder = build / "strict-gcc"
    match row["FOLDER"]:
        case "earlier" | "stopped":
            shutil.copytree(template, build, symlinks=True)
            (folder / STALE).write_text("of an earlier run\n", encoding="utf-8")
            if row["FOLDER"] == "stopped":
                # The run was killed while the program of the project wrote its header.
                (folder / FINISHED).unlink()
                (folder / "made.h").write_text("#error half\n", encoding="utf-8")
        case "~foreign":
            write(folder, {"notes.txt": "mine\n"})
        case "~link":
            write(root / "theirs", {"notes.txt": "mine\n"})
            build.mkdir(parents=True)
            folder.symlink_to(root / "theirs")


def environment(
    programs_home: Path, path: str, root: Path, log: Path
) -> dict[str, str]:
    """Return the variables of the runs of a row, without those of a runner."""
    return {
        **os.environ,
        "XDG_DATA_HOME": str(programs_home),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "PATH": path,
        "TMPDIR": str(root),
        "COMPILER_LOG": str(log),
        SECRET_NAME: SECRET,
    }


def start(
    command: Sequence[str], cwd: Path, env: Mapping[str, str], *, merged: bool = False
) -> Result:
    done = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if merged else subprocess.PIPE,
        timeout=LIMIT_S,
        check=False,
    )
    out = done.stdout.decode(errors="replace")
    err = out if merged else done.stderr.decode(errors="replace")
    return Result(done.returncode, out, err)


@pytest.fixture
def shared(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The folder that all workers of pytest share."""
    root = tmp_path_factory.getbasetemp()
    return root.parent if "PYTEST_XDIST_WORKER" in os.environ else root


@pytest.fixture
def compilers(shared: Path) -> Path:
    """A folder for PATH with compilers that note that they have been started."""
    folder = shared / "hook-rules-compilers"
    with (shared / "hook-rules-compilers.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        folder.mkdir(exist_ok=True)
        for name in ("gcc", "g++", "cc", "c++"):
            compiler = shutil.which(name)
            assert compiler, name
            wrapper = folder / name
            if not wrapper.exists():
                text = WRAPPER.format(compiler=shlex.quote(compiler))
                wrapper.write_text(text, encoding="utf-8")
                wrapper.chmod(0o755)
    return folder


@pytest.fixture
def template(
    shared: Path, compilers: Path, programs_home: Path, tool_in_path: Path, home: Path
) -> Path:
    """`build/pre-push` after an earlier run of the hook, only to be copied."""
    del home  # it removes the variables of the caller
    folder = shared / "hook-rules-template"
    with (shared / "hook-rules-template.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (folder / "build").exists():
            shutil.rmtree(folder, ignore_errors=True)  # of a run that has failed
            row = {"PLACE": "repo", "SETTINGS": "one", "TREE": "pushed"}
            repo, _ = clone_of(folder / "of", {**row, "RUNNER": "-", "LINES": "clean"})
            path = f"{compilers}{os.pathsep}{os.environ['PATH']}"
            log = folder / "compilers.log"
            temporary = folder / "temporary"
            temporary.mkdir()
            env = environment(programs_home, path, temporary, log)
            command = [str(tool_in_path / COMMAND), "hook", "pre-push"]
            result = start([*command, f"-D{EARLIER}=1"], repo.folder, env)
            assert result.status == 0, result.err
            (repo.folder / PLACE).rename(folder / "build")
    return folder / "build"


class Computer(NamedTuple):
    """What the rows share.

    Attributes:
        programs_home: The XDG_DATA_HOME with the programs of the tool.
        compilers: The folder of the compilers that note their starts.
        tool_in_path: The folder of PATH with the tool.
        template: `build/pre-push` of an earlier run.
    """

    programs_home: Path
    compilers: Path
    tool_in_path: Path
    template: Path


@pytest.fixture
def computer(
    programs_home: Path, compilers: Path, tool_in_path: Path, template: Path
) -> Computer:
    return Computer(programs_home, compilers, tool_in_path, template)


def only_git(folder: Path) -> Path:
    """Return a folder for PATH with git, and without a compiler."""
    folder.mkdir()
    git = shutil.which("git")
    assert git
    (folder / "git").symlink_to(git)
    return folder


def test_what_the_rows_reach(tmp_path: Path) -> None:
    """Each end of a run comes up, by hand and in a push where that differs."""
    ends = {(expect(tmp_path, row).end, row["RUNNER"] != "-") for row in rows()}
    assert {end for end, _ in ends} == set(End)
    for end in (End.CLEAN, End.FINDING, End.NOTHING_NEW, End.UNREADABLE):
        assert {(end, False), (end, True)} <= ends
    folders = {
        row["FOLDER"] for row in rows() if expect(tmp_path, row).end is End.FINDING
    }
    assert folders == {"none", "earlier", "stopped"}
    # Each finding with the two outputs apart, by hand and in a push.
    apart = {
        (row["LINES"], row["RUNNER"] != "-")
        for row in rows()
        if row["OUTPUT"] == "pipes" and expect(tmp_path, row).end is End.FINDING
    }
    assert apart == {(lines, pushed) for lines in FOUND for pushed in (False, True)}
    # A new file that nothing uses refuses no push.
    loose = {
        expect(tmp_path, row).end
        for row in rows()
        if row["TREE"] == "unused" and row["RUNNER"] == "push"
    }
    assert loose & {End.CLEAN, End.FINDING}


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(row, id=f"{number:02}-{row['LINES']}-{row['FOLDER']}")
        for number, row in enumerate(rows(), 1)
    ],
)
@pytest.mark.usefixtures("home")  # it removes the variables of the caller
def test_the_rules_of_the_hook(row: Row, tmp_path: Path, computer: Computer) -> None:
    root = tmp_path / "row"
    project = project_of(root, row)
    _, commit = clone_of(root, row)
    place_folder(root, row, computer.template)
    (root / "away").mkdir()
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    log = tmp_path / "compilers.log"
    folders = [computer.compilers, computer.tool_in_path, os.environ["PATH"]]
    if row["COMPILER"] == "~missing":
        folders = [only_git(tmp_path / "bin"), computer.tool_in_path]
    path = os.pathsep.join(map(str, folders))
    env = environment(computer.programs_home, path, temporary, log)
    runner = {
        NOT_GIVEN: {},
        "push": told(commit),
        "~missing": told(MISSING),
    }[row["RUNNER"]]
    cwd, merged = cwd_of(root, row), row["OUTPUT"] == "both"
    command = [str(computer.tool_in_path / COMMAND), "hook", "pre-push"]
    check_rules(
        Case(
            run=lambda words: start(
                [*command, *words], cwd, {**env, **runner}, merged=merged
            ),
            paste=lambda line: start(["/bin/sh", "-c", line], cwd, env, merged=merged),
            options=options_of(root, row),
            root=root,
            build=project / PLACE,
            made_in=project / CONFIGURED,
            temporary=temporary,
            compiled=lambda: log.read_text().count("\n") if log.exists() else 0,
            expected=expect(root, row),
            merged=merged,
        )
    )

"""The order of a run of `hook pre-push`, and each way in which it ends before the build.

A stand-in takes the place of the build and of the look at the sources: it notes the lines
that count, and ends the run as a test wants it.
"""

import os
import re
import shutil
import signal
import subprocess
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, NoReturn

import pytest
from pre_commit.clientlib import (  # type: ignore[import-untyped]
    load_config,
    load_manifest,
)

from devflow4qt import hooking
from devflow4qt.changed_lines import ALL, Lines
from devflow4qt.folder import LOCAL_TO_GIT
from devflow4qt.hook_look import Changed
from devflow4qt.output import Output, Stopped, ToolError
from devflow4qt.pushed import Push
from devflow4qt.sources import Git
from devflow4qt.suggest import Arguments, suggest
from tests.samples_check import CHECKS, TIDY_SETTINGS
from tests.samples_format import HEAD, NO_PROJECT, Tool, write
from tests.samples_push import (
    FEAT,
    HISTORIES,
    HOOK,
    MAIN,
    ONLY_FEAT,
    ORIGIN,
    A,
    B,
    Repository,
    clone,
    complaint,
    repository,
    said,
    text,
    told,
)
from tests.support import Result, end, not_as_root, notices, snapshot, write_project

LISTS: Final = "CMakeLists.txt"
NO_CHECKS: Final = "Checks: '-*'\n"
PROJECT: Final = {LISTS: HEAD, TIDY_SETTINGS: CHECKS, A: text(30), B: text(10)}
# The end of the stand-in, and the first line of a source as it changes it.
LOOKED: Final = "the stand-in has looked"
NO_CHECK: Final = (
    "has a .clang-tidy in its folder or above it that switches a check on; the line "
    "Checks: 'bugprone-*' does that"
)
START: Final = ", and the hook looks at the files on the disk; "
AT_END: Final = ", so the result is not for the pushed commit; "
STASH: Final = (
    "put your changes away with git stash, push again, and get them back with git stash "
    "pop --index"
)
# What helps when a tracked file differs after the look.
WRITTEN: Final = (
    "commit it or take it back, and push again; when the project writes it while it is "
    "configured, let it write into the build folder instead"
)


@dataclass
class StandIn:
    """Stands for the build and the look at the sources.

    Attributes:
        act: What happens in the look.
        used: The files that it says it has used.
        error: How it ends; None for a success.
        lines: The numbers of the lines that count, or `all`, by the paths from the
            current folder; None as long as nobody has asked it.
        given: The arguments of the run.
        with_checks: The settings files that it got and that have a check.
    """

    act: Callable[[], object] = lambda: None
    used: frozenset[Path] = frozenset()
    error: ToolError | None = None
    lines: dict[str, set[int] | str] | None = None
    given: Arguments | None = None
    with_checks: set[Path] = field(default_factory=set)

    def look(
        self,
        changed: Changed,
        push: Push,
        project: Path,
        given: Arguments,
        output: Output,
    ) -> hooking._Looked:
        root = Path.cwd()
        self.lines = {
            str(path.relative_to(root)): numbers(lines)
            for path, lines in changed.lines.items()
        }
        self.given = given
        self.with_checks = {
            path for path, settings in changed.settings.items() if settings.has_checks
        }
        self.act()
        return hooking._Looked(self.used, self.error or LOOKED)


def numbers(lines: Lines) -> set[int] | str:
    return "all" if lines == ALL else {n for n in range(-1, 101) if n in lines}


@pytest.fixture(autouse=True)
def stand_in(monkeypatch: pytest.MonkeyPatch) -> StandIn:
    made = StandIn()
    monkeypatch.setattr(hooking, "_look", made.look)
    return made


@pytest.fixture
def repo(tmp_path: Path) -> Repository:
    """A project whose `main` was pushed to `origin`, with a check for all sources."""
    return clone(tmp_path / "demo", PROJECT)


@pytest.fixture
def feat(repo: Repository) -> Repository:
    """The same with the branch `feat`, which changes line 5 of `A` and is checked out."""
    HISTORIES["new branch"](repo)
    return repo


@pytest.fixture
def bare(tmp_path: Path) -> dict[str, str]:
    """The variables of a computer with git and nothing else, also none of the programs."""
    folder = tmp_path / "bin"
    folder.mkdir()
    program = shutil.which("git")
    assert program
    (folder / "git").symlink_to(program)
    return {"PATH": str(folder), "UV": "", "XDG_DATA_HOME": str(tmp_path / "data")}


@pytest.fixture
def temporary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The place of temporary folders, in which no run may leave anything."""
    folder = tmp_path / "temporary"
    folder.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(folder))
    yield folder
    assert list(folder.iterdir()) == []


def push_of(
    tool: Tool,
    repo: Repository,
    *options: str,
    branch: str = FEAT,
    remote: str = ORIGIN,
    env: Mapping[str, str] = {},
) -> Result:
    """Run the hook as prek starts it for a push of a branch."""
    commit = repo.git("rev-parse", branch)
    variables = told(commit, f"refs/heads/{branch}", remote=remote)
    return tool(*HOOK, *options, cwd=repo.folder, env={**variables, **env})


def nothing(why: str) -> tuple[int, str]:
    """Return the end of a push of `feat` that is not refused, and brings nothing."""
    return said(0, f"nothing was looked at{why}{ONLY_FEAT}")


# --- The lines of a push


@pytest.mark.parametrize(
    "name",
    [
        "new branch",
        "error that comes back",
        "error that a merge brings back",
        "merge with a conflict",
        "rebased branch",
    ],
)
@pytest.mark.scenario("hook", "New branch")
@pytest.mark.scenario("hook", "Error that comes back")
@pytest.mark.scenario("hook", "Error that a merge brings back")
@pytest.mark.scenario("hook", "Merge of main")
@pytest.mark.scenario("hook", "Rebased branch")
def test_the_lines_of_a_push(
    name: str, tool: Tool, repo: Repository, stand_in: StandIn
) -> None:
    expected = HISTORIES[name](repo).lines
    assert end(push_of(tool, repo)) == said(0, LOOKED)
    assert stand_in.lines == expected


@pytest.mark.scenario("hook", "New fork")
def test_a_new_fork(tool: Tool, feat: Repository, stand_in: StandIn) -> None:
    feat.add_remote("fork")
    assert end(push_of(tool, feat, remote="fork")) == said(0, LOOKED)
    assert stand_in.lines == {A: {5}}


@pytest.mark.scenario("hook", "First push of a project")
def test_the_first_push_of_a_project(
    tool: Tool, tmp_path: Path, stand_in: StandIn
) -> None:
    """pre-commit names only the branch then."""
    repo = repository(tmp_path / "demo", PROJECT)
    repo.add_remote()
    result = tool(*HOOK, cwd=repo.folder, env=told("", f"refs/heads/{MAIN}"))
    assert end(result) == said(0, LOOKED)
    assert stand_in.lines == {A: "all", B: "all"}
    assert notices(result.err) == []


@pytest.fixture
def shallow(tmp_path: Path, repo: Repository) -> Repository:
    """A clone with the last commit of `main`, and two commits on `feat` on top of it."""
    repo.commit_lines(A, 1)
    repo.push(MAIN)
    source = f"file://{tmp_path / 'demo-origin.git'}"
    repo.git("clone", "--quiet", "--depth", "1", source, "../shallow")
    made = Repository(tmp_path / "shallow")
    made.git("switch", "--quiet", "--create", FEAT)
    made.commit_lines(A, 5)
    made.commit_lines(B, 2)
    return made


@pytest.mark.scenario("hook", "Shallow clone")
def test_a_shallow_clone(tool: Tool, shallow: Repository, stand_in: StandIn) -> None:
    result = push_of(tool, shallow)
    assert end(result) == said(0, LOOKED)
    assert stand_in.lines == {A: {5}, B: {2}}
    assert notices(result.err) == []


def test_a_shallow_clone_without_a_commit_to_compare_with(
    tool: Tool, shallow: Repository, stand_in: StandIn
) -> None:
    """As a CI has it that has fetched only one commit. What the notice names helps."""
    shallow.git("update-ref", "-d", "refs/remotes/origin/HEAD")
    shallow.git("update-ref", "-d", f"refs/remotes/origin/{MAIN}")
    result = push_of(tool, shallow)
    assert end(result) == said(0, LOOKED)
    assert stand_in.lines == {A: "all", B: "all"}
    assert notices(result.err) == [
        "all lines of C and C++ count, because this shallow clone has no commit of a "
        "remote to compare with; git fetch --unshallow gets what is missing"
    ]
    shallow.git("fetch", "--quiet", "--unshallow")
    result = push_of(tool, shallow)
    assert stand_in.lines == {A: {5}, B: {2}}
    assert notices(result.err) == []


@pytest.mark.scenario("hook", "File that git takes for a binary one")
def test_a_file_that_git_takes_for_a_binary_one(
    tool: Tool, repo: Repository, stand_in: StandIn
) -> None:
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit({".gitattributes": "*.cpp -diff\n", A: text(31)})
    assert end(push_of(tool, repo)) == said(0, LOOKED)
    assert stand_in.lines == {A: {31}}


# --- Nothing to look at


@pytest.mark.scenario("hook", "Only documents")
def test_only_documents(
    tool: Tool, repo: Repository, bare: dict[str, str], stand_in: StandIn
) -> None:
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit({"README.md": "1\n"})
    repo.git("switch", "--quiet", MAIN)
    repo.change(A, 1)
    repo.git("add", A)
    result = push_of(tool, repo, env=bare)
    assert end(result) == nothing(": feat has no new or changed line of C or C++")
    assert stand_in.lines is None
    assert result.err.count("\n") == 1
    assert not Path(bare["XDG_DATA_HOME"]).exists()


@pytest.mark.scenario("hook", "Only removed lines")
def test_only_removed_lines(tool: Tool, repo: Repository) -> None:
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit({A: text(20)})
    assert end(push_of(tool, repo)) == nothing(
        ": feat has no new or changed line of C or C++"
    )


@pytest.mark.parametrize("folder", [".", "app", "app/src"])
def test_a_project_in_a_folder(
    folder: str, tool: Tool, tmp_path: Path, stand_in: StandIn
) -> None:
    """The line names the folder from the top of the repository, wherever the user is."""
    files = {
        f"{place}/{name}": PROJECT[name]
        for place in ("app", "tool")
        for name in PROJECT
    }
    repo = clone(tmp_path / "demo", {LISTS: NO_PROJECT, **files})
    repo.git("switch", "--quiet", "--create", FEAT)
    commit = repo.commit_lines(f"tool/{A}", 5)
    options = ["--project", "app"] if folder == "." else []
    result = tool(*HOOK, *options, cwd=repo.folder / folder, env=told(commit))
    assert end(result) == nothing(
        ": feat has no new or changed line of C or C++ in app"
    )
    assert end(push_of(tool, repo, "--project", "tool")) == said(0, LOOKED)
    assert stand_in.lines == {f"tool/{A}": {5}}


def test_a_commit_that_a_remote_has(tool: Tool, feat: Repository) -> None:
    """Without a branch, as for a tag, the last line has the beginning of the commit."""
    feat.push(FEAT)
    commit = feat.git("rev-parse", "HEAD")
    env = told(commit, "refs/tags/v1")
    assert end(tool(*HOOK, cwd=feat.folder, env=env)) == said(
        0,
        f"nothing was looked at: {commit[:10]} has no new or changed line of C or C++; "
        f"this is only about the commit {commit[:10]}, because prek and pre-commit name "
        "one commit of a push",
    )


@pytest.mark.scenario("hook", "By hand without anything new")
def test_by_hand_without_anything_new(tool: Tool, repo: Repository) -> None:
    assert end(tool(*HOOK, cwd=repo.folder)) == said(
        0,
        "nothing was looked at: what is on the disk has no new or changed line of C or C++",
    )


@pytest.mark.scenario("hook", "Project without settings")
def test_a_project_without_settings(
    tool: Tool, repo: Repository, bare: dict[str, str], stand_in: StandIn
) -> None:
    repo.git("rm", "--quiet", TIDY_SETTINGS)
    repo.commit()
    HISTORIES["new branch"](repo)
    why = (
        f": no C or C++ source in {repo.folder} has settings for clang-tidy; put a "
        ".clang-tidy, such as one with the line Checks: 'bugprone-*', into this folder"
    )
    assert end(push_of(tool, repo, env=bare)) == nothing(why)
    assert end(tool(*HOOK, cwd=repo.folder, env=bare)) == said(
        0, f"nothing was looked at{why}"
    )
    assert stand_in.lines is None
    assert not Path(bare["XDG_DATA_HOME"]).exists()


def test_a_source_without_settings(
    tool: Tool, repo: Repository, bare: dict[str, str], stand_in: StandIn
) -> None:
    """Those beside it do not count for it, so clang-tidy is not even installed."""
    repo.git("rm", "--quiet", TIDY_SETTINGS)
    repo.commit({f"lib/{TIDY_SETTINGS}": CHECKS, "lib/c.cpp": "1\n"})
    repo.push(MAIN)
    HISTORIES["new branch"](repo)
    assert end(push_of(tool, repo, env=bare)) == nothing(
        f" in {A}: no changed source {NO_CHECK}"
    )
    assert stand_in.lines is None
    assert not Path(bare["XDG_DATA_HOME"]).exists()


def test_settings_that_switch_every_check_off(
    tool: Tool, repo: Repository, stand_in: StandIn
) -> None:
    """A changed header needs a source with a check, a changed source its own settings."""
    repo.commit({TIDY_SETTINGS: NO_CHECKS, f"lib/{TIDY_SETTINGS}": CHECKS})
    repo.push(MAIN)
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit({A: text(31), "src/a.h": "1\n"})
    assert end(push_of(tool, repo)) == nothing(
        f" in {A} and src/a.h: no source of the project {NO_CHECK}"
    )
    repo.commit({"lib/c.cpp": ""})
    assert end(push_of(tool, repo)) == said(0, LOOKED)
    assert stand_in.lines == {A: {31}, "src/a.h": {1}}
    assert stand_in.with_checks == {repo.folder / "lib" / TIDY_SETTINGS}
    repo.git("rm", "--quiet", "src/a.h")
    repo.commit()
    assert end(push_of(tool, repo)) == nothing(f" in {A}: no changed source {NO_CHECK}")


def test_a_project_of_headers(tool: Tool, tmp_path: Path) -> None:
    repo = clone(tmp_path / "demo", {LISTS: HEAD, TIDY_SETTINGS: CHECKS})
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit({"a.h": "1\n"})
    assert end(push_of(tool, repo)) == nothing(
        f": no file in {repo.folder} counts: it has no C or C++ source, or git ignores "
        "it; see .gitignore"
    )


NO_MODULES: Final = "modules of C++ are not supported"


def test_modules_of_cpp(
    tool: Tool, repo: Repository, bare: dict[str, str], stand_in: StandIn
) -> None:
    """Alone they need no build, and beside others they have their own reason."""
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit({"src/a.cppm": "1\n", "src/b.ixx": "1\n"})
    assert end(push_of(tool, repo, env=bare)) == nothing(
        f" in src/a.cppm and src/b.ixx: {NO_MODULES}"
    )
    assert not Path(bare["XDG_DATA_HOME"]).exists()
    write(repo.folder, {f"lib/{TIDY_SETTINGS}": NO_CHECKS, "lib/c.cpp": "1\n"})
    repo.commit()
    assert end(push_of(tool, repo)) == nothing(
        f" in lib/c.cpp: no changed source {NO_CHECK}; {NO_MODULES}: src/a.cppm and "
        "src/b.ixx"
    )
    assert stand_in.lines is None
    repo.commit({B: text(11)})
    assert end(push_of(tool, repo)) == said(0, LOOKED)
    assert stand_in.lines is not None


def test_an_early_end_names_all_files(
    tool: Tool, repo: Repository, bare: dict[str, str]
) -> None:
    """Nothing else names those that the line leaves out."""
    modules = [f"src/m{number:02}.cppm" for number in range(12)]
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit(dict.fromkeys(modules, "1\n"))
    all_of_them = f"{', '.join(modules[:-1])} and {modules[-1]}"
    assert end(push_of(tool, repo, env=bare)) == nothing(
        f" in {all_of_them}: {NO_MODULES}"
    )
    sources = [f"lib/c{number:02}.cpp" for number in range(12)]
    write(repo.folder, {f"lib/{TIDY_SETTINGS}": NO_CHECKS})
    repo.commit(dict.fromkeys(sources, "1\n"))
    all_sources = f"{', '.join(sources[:-1])} and {sources[-1]}"
    assert end(push_of(tool, repo)) == nothing(
        f" in {all_sources}: no changed source {NO_CHECK}; {NO_MODULES}: {all_of_them}"
    )


def test_settings_of_a_source_that_a_header_needs(
    tool: Tool, tmp_path: Path, stand_in: StandIn
) -> None:
    """A sparse checkout leaves them out, and then no source would have settings."""
    files = {
        LISTS: HEAD,
        A: "1\n",
        "include/a.h": "1\n",
        f"src/{TIDY_SETTINGS}": CHECKS,
    }
    repo = clone(tmp_path / "demo", files)
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit({"include/a.h": "1\n2\n"})
    repo.git("sparse-checkout", "set", "--no-cone", f"/{LISTS}", f"/{A}", "/include/")
    assert end(push_of(tool, repo)) == said(
        1,
        f"src/{TIDY_SETTINGS} is not on the disk{START}add its folder with git "
        "sparse-checkout add, and push again",
    )
    assert stand_in.lines is None


# --- The work tree of the pushed commit


@pytest.mark.scenario("hook", "Another branch")
def test_another_branch(tool: Tool, feat: Repository, stand_in: StandIn) -> None:
    feat.git("switch", "--quiet", MAIN)
    assert end(push_of(tool, feat)) == said(
        1,
        f"this push is for feat, but another commit is checked out{START}switch to it first "
        "with git switch feat, and push again, or push from the worktree that has it",
    )
    assert stand_in.lines is None


@pytest.mark.scenario("hook", "First push of another branch")
def test_the_first_push_of_another_branch(
    tool: Tool, repo: Repository, tmp_path: Path
) -> None:
    repo.git("switch", "--quiet", "--create", "topic")
    repo.commit_lines(A, 5)
    repo.git("switch", "--quiet", MAIN)
    env = told("", "refs/heads/topic", remote=f"file://{tmp_path}/other.git")
    assert end(tool(*HOOK, cwd=repo.folder, env=env)) == said(
        1,
        f"this push is for topic, but another commit is checked out{START}switch to it first "
        "with git switch topic, and push again, or push from the worktree that has it",
    )


@pytest.mark.scenario("hook", "Staged change of the settings")
def test_a_staged_change_of_the_settings(
    tool: Tool, tmp_path: Path, bare: dict[str, str]
) -> None:
    files = {f"app/{name}": PROJECT[name] for name in (LISTS, A)}
    repo = clone(tmp_path / "demo", {TIDY_SETTINGS: CHECKS, **files})
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit_lines(f"app/{A}", 5)
    write(repo.folder, {TIDY_SETTINGS: NO_CHECKS})
    repo.git("add", TIDY_SETTINGS)
    # This comes before the settings are read, so clang-tidy is not needed.
    assert end(push_of(tool, repo, "--project", "app", env=bare)) == said(
        1, f"{TIDY_SETTINGS} is not as in the pushed commit{START}{STASH}"
    )


def test_a_change_in_a_project_without_settings(tool: Tool, repo: Repository) -> None:
    """The work tree comes first: the settings can be what the user has changed."""
    HISTORIES["new branch"](repo)
    repo.git("rm", "--quiet", TIDY_SETTINGS)
    assert end(push_of(tool, repo)) == said(
        1, f"{TIDY_SETTINGS} is not as in the pushed commit{START}{STASH}"
    )


@pytest.mark.scenario("hook", "Merge that is not finished")
def test_a_merge_that_is_not_finished(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    feat.git("switch", "--quiet", MAIN)
    feat.commit_lines(A, 5, to="main")
    feat.git("switch", "--quiet", FEAT)
    with pytest.raises(subprocess.CalledProcessError):
        feat.git("merge", "--quiet", "--no-edit", MAIN)
    write(feat.folder, {A: text(30, {5: "solved"})})
    feat.git("add", A)
    result = push_of(tool, feat)
    assert end(result) == said(
        1,
        f"{A} is not as in the pushed commit while a merge is not finished{START}finish "
        "the merge with a commit, or give it up with git merge --abort, and push again",
    )
    assert "stash" not in result.err
    assert stand_in.lines is None


@pytest.mark.scenario("hook", "Submodule of another commit")
def test_a_submodule_of_another_commit(
    tool: Tool, repo: Repository, tmp_path: Path
) -> None:
    library = clone(tmp_path / "library", {"lib.h": "1\n"})
    library.commit({"lib.h": "2\n"})
    library.push(MAIN)
    repo.git("switch", "--quiet", "--create", FEAT)
    source = str(tmp_path / "library-origin.git")
    repo.git("submodule", "--quiet", "add", source, "lib")
    repo.commit_lines(A, 5)
    Repository(repo.folder / "lib").git("switch", "--quiet", "--detach", "HEAD~1")
    assert end(push_of(tool, repo)) == said(
        1,
        f"the submodule lib is not at the commit that the pushed one names{START}commit "
        "it, or take it back with git submodule update, and push again",
    )


@pytest.mark.scenario("hook", "Forgotten settings")
def test_forgotten_settings(tool: Tool, feat: Repository, stand_in: StandIn) -> None:
    write(feat.folder, {f"src/{TIDY_SETTINGS}": NO_CHECKS})
    assert end(push_of(tool, feat)) == said(
        1,
        f"src/{TIDY_SETTINGS} is new, and git neither knows nor ignores it, so the push "
        "would come without these settings; add it to git and commit it, or let git "
        "ignore it",
    )
    assert stand_in.lines is None


@pytest.mark.scenario("hook", "Source that is not on the disk")
def test_a_source_that_is_not_on_the_disk(tool: Tool, feat: Repository) -> None:
    feat.git("sparse-checkout", "set", "docs")
    assert end(push_of(tool, feat)) == said(
        1,
        f"{A} is not on the disk{START}add its folder with git sparse-checkout add, and "
        "push again",
    )


def test_settings_that_are_not_on_the_disk(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """Without them the run would find no settings, and pass."""
    feat.git("sparse-checkout", "set", "--no-cone", f"/{LISTS}", f"/{A}", f"/{B}")
    assert end(push_of(tool, feat)) == said(
        1,
        f"{TIDY_SETTINGS} is not on the disk{START}add its folder with git "
        "sparse-checkout add, and push again",
    )
    assert stand_in.lines is None


def test_a_commit_that_is_replaced(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """git replace counts only in this clone, and a push sends the commit itself."""
    empty = feat.git("commit-tree", f"{MAIN}^{{tree}}", "-p", MAIN, "-m", "nothing")
    feat.git("replace", FEAT, empty)
    assert end(push_of(tool, feat)) == said(0, LOOKED)
    assert stand_in.lines == {A: {5}}


# --- By hand


def test_by_hand_the_files_on_the_disk_count(
    tool: Tool, repo: Repository, stand_in: StandIn, temporary: Path
) -> None:
    """Staged or not, and whatever git does not know: nothing of it refuses anything.

    Git gets a copy of the index, and what it writes stays there.
    """
    repo.change(A, 5)
    repo.git("add", A)
    repo.change(B, 3)
    write(repo.folder, {"src/new.cpp": "1\n", f"src/{TIDY_SETTINGS}": CHECKS})
    write(repo.folder, {"used.h": ""})
    stand_in.used = frozenset({repo.folder / "used.h"})
    stand_in.act = lambda: repo.change(B, 4)
    git = repo.folder / ".git"
    before = snapshot(git)
    result = tool(*HOOK, cwd=repo.folder)
    assert end(result) == said(0, LOOKED)
    assert stand_in.lines == {A: {5}, B: {3}, "src/new.cpp": "all"}
    assert snapshot(git) == before


# --- After the look


def test_a_change_during_the_look(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """Nobody can trust the result, so its line does not come."""
    stand_in.act = lambda: feat.change(B, 1)
    stand_in.error = ToolError("a finding")
    result = push_of(tool, feat)
    assert end(result) == said(
        1, f"{B} has changed while the hook ran{AT_END}{WRITTEN}{ONLY_FEAT}"
    )
    assert "a finding" not in result.err


def test_a_change_that_keeps_the_hook_from_looking(
    tool: Tool, feat: Repository, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The user goes on writing, and the hook meets half of a line."""
    stand_in.act = lambda: feat.change(A, 5, to="half of")
    stand_in.error = ToolError("the compiler cannot read a source")
    assert end(push_of(tool, feat)) == said(
        1, f"{A} has changed while the hook ran{AT_END}{WRITTEN}{ONLY_FEAT}"
    )
    assert end(tool(*HOOK, cwd=feat.folder)) == said(1, str(stand_in.error))


def test_settings_that_come_during_the_look(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """clang-tidy can have read them."""
    stand_in.act = lambda: write(feat.folder, {f"src/{TIDY_SETTINGS}": NO_CHECKS})
    assert end(push_of(tool, feat)) == said(
        1,
        f"src/{TIDY_SETTINGS} is new, and git neither knows nor ignores it, so the push "
        "would come without these settings; add it to git and commit it, or let git "
        f"ignore it{ONLY_FEAT}",
    )


def test_a_warning_of_git_comes_once(
    tool: Tool, feat: Repository, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Git is asked about ten times in a run."""
    script = tmp_path / "git"
    git = shutil.which("git")
    script.write_text(f'#!/bin/sh\necho "warning: old" >&2\nexec "{git}" "$@"\n')
    script.chmod(0o755)
    path = f"{tmp_path}{os.pathsep}{os.environ['PATH']}"
    result = push_of(tool, feat, env={"PATH": path})
    assert end(result) == said(0, LOOKED)
    assert notices(result.err) == ["git says: warning: old"]


def test_no_variable_of_git_reaches_a_program_of_the_run(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """Git sets some of them for its hooks, and a build can start git too."""
    seen = []
    stand_in.act = lambda: seen.append(LOCAL_TO_GIT & os.environ.keys())
    result = push_of(tool, feat, env=dict.fromkeys(LOCAL_TO_GIT, "value"))
    assert (end(result), notices(result.err)) == (said(0, LOOKED), [])
    assert seen == [set()]


def test_a_used_file_that_git_does_not_know(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """The first by its name. One that is new and was not used does not matter."""

    def write_more() -> None:
        write(feat.folder, {"src/b.h": "", "src/a.h": "", "src/0.h": ""})

    stand_in.act = write_more
    stand_in.used = frozenset(feat.folder / f"src/{name}" for name in ("b.h", "a.h"))
    stand_in.used |= {feat.folder / A}
    unknown = (
        "src/a.h is new, and git neither knows nor ignores it, so the push would come "
        "without this file, which was used here; add it to git and commit it, or let "
        "git ignore it"
    )
    # The findings hold, so the same line tells them too.
    assert end(push_of(tool, feat)) == said(1, f"{unknown}; {LOOKED}")
    stand_in.error = ToolError("a finding")
    assert end(push_of(tool, feat)) == said(1, f"{unknown}; a finding")
    write(feat.folder, {".git/info/exclude": "*.h\n"})
    assert end(push_of(tool, feat)) == said(1, "a finding")


def test_a_used_file_that_goes_during_the_look(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """The commit does not have it, although git names it no more at the end."""
    write(feat.folder, {"src/local.h": ""})
    header = feat.folder / "src/local.h"
    stand_in.used = frozenset({header})
    stand_in.act = header.unlink
    assert end(push_of(tool, feat)) == said(
        1,
        "src/local.h is new, and git neither knows nor ignores it, so the push would "
        "come without this file, which was used here; add it to git and commit it, or "
        f"let git ignore it; {LOOKED}",
    )


# --- What cannot be done


@pytest.mark.scenario("hook", "Repository that git refuses")
def test_a_repository_that_git_refuses(
    tool: Tool,
    feat: Repository,
    stand_in: StandIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    result = push_of(tool, feat)
    assert end(result) == said(
        1, f"git cannot read the repository of {feat.folder}; see its message above"
    )
    assert complaint(feat.folder, "status") in result.err
    assert stand_in.lines is None


def test_a_commit_that_is_not_there(tool: Tool, feat: Repository) -> None:
    commit = "2" * 40
    assert end(tool(*HOOK, cwd=feat.folder, env=told(commit))) == said(
        1,
        f"the runner of the hook says that the push is for {commit}, but this clone has no "
        "such commit; push a commit that is there",
    )


@not_as_root
def test_an_index_that_cannot_be_read(
    tool: Tool, feat: Repository, temporary: Path
) -> None:
    index = feat.folder / ".git/index"
    index.chmod(0)
    assert end(tool(*HOOK, cwd=feat.folder)) == said(
        1,
        f"cannot copy {index}: Permission denied; allow reading it, or make room in the "
        "temporary folder",
    )


def test_a_stop_while_git_compares(
    tool: Tool, feat: Repository, temporary: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is left of the copy of the index then either."""

    def stop(_git: Git, _push: Push, _project: Path, index: Path) -> NoReturn:
        index.write_bytes(b"")
        assert index.is_relative_to(temporary)
        raise Stopped(signal.SIGTERM)

    monkeypatch.setattr(hooking, "added_lines", stop)
    assert end(tool(*HOOK, cwd=feat.folder)) == said(1, "stopped by SIGTERM")


def test_a_project_outside_of_a_repository(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo")
    assert end(tool(*HOOK, cwd=project)) == said(
        2,
        f"{project} is in no git repository, and only git tells which files of a folder "
        "count; git init makes it one",
    )


def test_a_computer_without_git(tool: Tool, feat: Repository, tmp_path: Path) -> None:
    result = tool(*HOOK, cwd=feat.folder, env={"PATH": str(tmp_path / "none")})
    assert end(result) == said(
        3,
        "git is not there, and only git tells which files of a folder count; install git",
    )


def test_a_computer_without_uv(
    tool: Tool, feat: Repository, bare: dict[str, str], stand_in: StandIn
) -> None:
    result = push_of(tool, feat, env=bare)
    assert (result.status, stand_in.lines) == (3, None)
    assert result.last.startswith("devflow4qt: uv is not there; install it: ")


def test_broken_settings(tool: Tool, feat: Repository, stand_in: StandIn) -> None:
    """Those of a source that the push does not change matter only for a header."""
    feat.commit({"lib/c.cpp": "", f"lib/{TIDY_SETTINGS}": "Checkz: '*'\n"})
    assert end(push_of(tool, feat)) == said(0, LOOKED)
    stand_in.lines = None
    feat.commit({"src/a.h": "1\n"})
    result = push_of(tool, feat)
    settings = feat.folder / "lib" / TIDY_SETTINGS
    assert (result.status, stand_in.lines) == (2, None)
    assert result.last.startswith(
        f"devflow4qt: clang-tidy 23.1.8 does not accept {settings}; "
    )


# --- A dry run


def test_a_dry_run(
    tool: Tool, feat: Repository, bare: dict[str, str], stand_in: StandIn
) -> None:
    """It names the files first, and goes on without what is missing."""
    names = ["src/new file.cpp", *(f"src/{number}.h" for number in range(10, 25))]
    write(feat.folder, dict.fromkeys(names, "1\n"))
    del bare["PATH"], bare["UV"]
    before = snapshot(feat.folder)
    result = tool(*HOOK, "--dry-run", cwd=feat.folder, env=bare)
    assert end(result) == said(0, LOOKED)
    files = sorted([A, *names])
    assert result.err.splitlines()[: len(files)] == [
        f"devflow4qt: {name} has new or changed lines" for name in files
    ]
    assert notices(result.err) == [
        "only a real run can find out whether clang-tidy accepts the settings, because "
        "it is not installed yet"
    ]
    assert "clang-tidy==23.1.8" in result.out
    assert snapshot(feat.folder) == before
    assert not Path(bare["XDG_DATA_HOME"]).exists()


def test_a_dry_run_for_a_push(tool: Tool, feat: Repository, stand_in: StandIn) -> None:
    """What would refuse the push is an answer of a dry run, and no failure of it."""
    assert end(push_of(tool, feat, "--dry-run")) == said(0, LOOKED)
    feat.git("switch", "--quiet", MAIN)
    result = push_of(tool, feat, "--dry-run")
    assert result.err.splitlines() == [
        f"devflow4qt: {A} has new or changed lines",
        "devflow4qt: a real run would fail: this push is for feat, but another commit is "
        f"checked out{START}switch to it first with git switch feat, and push again, or "
        "push from the worktree that has it",
    ]
    assert result.status == 0


# --- The arguments


def test_the_arguments_of_a_run(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """A line that repeats the run has all of them, and the hook."""
    options = ("--project", "demo", "--qt-path", "Qt", "-DA=1", "--jobs", "2")
    top = feat.folder.parent
    assert tool(*HOOK, *options, cwd=top).status == 0
    assert stand_in.given is not None
    line = f"devflow4qt hook {' '.join(options)} pre-push"
    assert suggest(stand_in.given) == line
    assert tool(*line.split()[1:], cwd=top).status == 0


def test_the_project_in_the_command_of_a_push(
    tool: Tool, feat: Repository, stand_in: StandIn
) -> None:
    """git starts a hook in the root, and the user can be anywhere else."""
    env = told(feat.git("rev-parse", FEAT))
    top = feat.folder.parent
    assert tool(*HOOK, "--project", "demo", cwd=top, env=env).status == 0
    assert stand_in.given is not None
    line = f"devflow4qt hook --project {feat.folder} pre-push"
    assert suggest(stand_in.given) == line
    assert tool(*line.split()[1:], cwd=feat.folder / "src", env=env).status == 0
    # Without the option too: from another folder the project may not be found.
    assert tool(*HOOK, cwd=feat.folder, env=env).status == 0
    assert suggest(stand_in.given) == line
    # By hand the user is where the command is pasted.
    assert tool(*HOOK, cwd=feat.folder).status == 0
    assert suggest(stand_in.given) == "devflow4qt hook pre-push"


@pytest.mark.parametrize(
    ("words", "problem"),
    [
        ([], "the following arguments are required: HOOK"),
        (["commit"], "argument HOOK: invalid choice: 'commit' "),
        (["pre-push", "origin"], "unrecognized arguments: origin"),
    ],
)
def test_what_is_no_hook(
    words: list[str], problem: str, tool: Tool, feat: Repository
) -> None:
    result = tool("hook", *words, cwd=feat.folder)
    assert result.status == 2
    assert result.last.startswith(f"devflow4qt: {problem}")
    assert result.last.endswith("; see devflow4qt hook --help")


# --- The help


@pytest.mark.scenario("hook", "Help")
def test_the_example_for_the_configuration(tool: Tool, tmp_path: Path) -> None:
    """pre-commit reads it, and it names both hooks and lets one command install them."""
    text = tool("hook", "--help", cwd=tmp_path).out
    # The lines that belong to an example are indented, and no line in it is empty.
    whole = re.search(
        r"^  default_install_hook_types:.*\n(?:  .*\n)*", text, re.MULTILINE
    )
    assert whole
    lines = re.compile(r"^(?P<hooks> +hooks:\n)(?: +.*\n)*", re.MULTILINE)
    folder = lines.search(text, whole.end())
    assert folder
    offered = load_manifest(Path(__file__).parents[1] / ".pre-commit-hooks.yaml")
    ids = [hook["id"] for hook in offered]
    before = whole[0].partition(folder["hooks"])[0]

    file = tmp_path / ".pre-commit-config.yaml"
    file.write_text(whole[0], encoding="utf-8")
    config = load_config(str(file))
    kinds = config["default_install_hook_types"]
    assert kinds == [stage for hook in offered for stage in hook["stages"]]
    assert config["default_language_version"]["python"] == "python3.12"
    (source,) = config["repos"]
    assert source["repo"] == "https://github.com/frostasm/devflow4qt"
    assert source["hooks"] == [{"id": name} for name in ids]

    # The part for a project in a folder takes the place of the same lines.
    file.write_text(before + folder[0], encoding="utf-8")
    (source,) = load_config(str(file))["repos"]
    assert source["hooks"] == [
        {"id": hook["id"], "args": ["--project", "app", *hook["args"]]}
        for hook in offered
    ]


@pytest.mark.scenario("hook", "What the hook does not see")
def test_the_limits_in_the_help(tool: Tool, tmp_path: Path) -> None:
    help_of_hook = tool(*HOOK, "--help", cwd=tmp_path)
    assert help_of_hook == tool("hook", "--help", cwd=tmp_path)
    said_there = " ".join(help_of_hook.out.split())
    limits = said_there.partition("The hook does not see - ")[2]
    for words in (
        "outside of the new lines",
        "more than one branch of a push",
        "lines that a remote has got without the hook",
        "headers that only clang includes, or only clang leaves out",
        "code of the repository outside of the folder of the project",
        '"devflow4qt check clang-tidy" looks at all sources of the build',
    ):
        assert words in limits, words
    assert "one in the root with the line Checks: 'bugprone-*' is enough" in said_there
    assert "A server can close the connection meanwhile" in said_there
    assert "Host * ServerAliveInterval 30 " in said_there

"""Which lines of C and C++ a push brings, in real repositories of git."""

import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import changed_lines
from devflow4qt.changed_lines import (
    ALL,
    Lines,
    _read,
    added_lines,
    has_lone_return,
)
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import QUESTION_LIMIT, NoAnswerError
from devflow4qt.pushed import Push, find_push
from devflow4qt.sources import git_of
from tests.samples import CYRILLIC
from tests.samples_format import write
from tests.samples_push import (
    FEAT,
    HISTORIES,
    A,
    B,
    Repository,
    clone,
    complaint,
    forget_runner,
    repository,
    tell,
    text,
    told,
)
from tests.support import not_as_root, snapshot

pytestmark = pytest.mark.usefixtures("home")

ALL_30: Final = set(range(1, 31))
# Names that a shell, the headers of git or a text with one name in a line would change.
UNUSUAL: Final = (
    "a b.cpp",
    'a"b.cpp',
    "a\nb.cpp",
    "a\tb.cpp",
    "a\\b.cpp",
    " a.cpp",
    "-a.cpp",
    ":a.cpp",
    "a[1].cpp",
    f"{CYRILLIC}.cpp",
    os.fsdecode(b"\xff.cpp"),
    "b/b.cpp",
)

type Found = dict[str, set[int] | str]


@pytest.fixture(autouse=True)
def _no_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    forget_runner(monkeypatch)


@pytest.fixture
def repo(tmp_path: Path) -> Repository:
    """A clone whose `main` was pushed to `origin`, with `A` and `B`."""
    return clone(tmp_path / "demo")


def numbers(lines: Lines) -> set[int] | str:
    """Return the numbers up to 100, or `all`."""
    return "all" if lines == ALL else {n for n in range(-1, 101) if n in lines}


def lines_of(push: Push, repo: Repository, project: str = ".") -> Found:
    """Return the lines of a push for each path from the top of the repository."""
    git = git_of(repo.folder / project, Output())
    index = repo.folder.with_name("index of the run")
    found = added_lines(git, push, repo.folder / project, index)
    return {
        str(path.relative_to(repo.folder)): numbers(lines)
        for path, lines in found.items()
    }


def pushed(repo: Repository, *bases: str, project: str = ".") -> Found:
    """Return the lines of `HEAD` against some commits, or all without one."""
    commit = repo.git("rev-parse", "HEAD")
    push = Push(commit, FEAT, bases, has_news=True, is_shallow_end=False)
    return lines_of(push, repo, project)


def by_hand(repo: Repository, project: str = ".") -> Found:
    push = find_push(git_of(repo.folder, Output()))
    assert push.commit is None
    return lines_of(push, repo, project)


def both(repo: Repository) -> Found:
    """Return the lines of the last commit, which the files on the disk have too."""
    found = pushed(repo, repo.git("rev-parse", "HEAD~1"))
    assert by_hand(repo) == found
    return found


# --- The lines


def test_lines() -> None:
    assert [number in Lines(frozenset({2, 3})) for number in (1, 2, 3, 4)] == [
        *(False, True, True, False)
    ]
    assert [number in ALL for number in (0, 1, 10**9)] == [False, True, True]


@pytest.mark.parametrize("name", HISTORIES)
def test_the_lines_of_a_push(
    name: str, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = HISTORIES[name](repo).lines
    # By hand they are the same as long as nothing is changed.
    assert by_hand(repo) == lines
    # Another commit can be checked out: nothing is read from the disk.
    repo.git("switch", "--quiet", "--orphan", "other")
    tell(monkeypatch, told(repo.git("rev-parse", FEAT)))
    push = find_push(git_of(repo.folder, Output()))
    assert lines_of(push, repo) == lines


def test_a_commit_that_a_remote_has(repo: Repository) -> None:
    commit = repo.git("rev-parse", "HEAD")
    push = Push(commit, FEAT, (), has_news=False, is_shallow_end=False)
    assert lines_of(push, repo) == {}


def test_what_a_commit_changes(repo: Repository) -> None:
    """Lines that are added, replaced and removed, at the beginning and at the end."""
    before = text(30, {30: "no new line"}).removesuffix("\n")
    base = repo.commit({"c.cpp": before, "only_removed.cpp": text(30), "gone.h": "1\n"})
    lines = text(30).splitlines(keepends=True)
    del lines[9:12]
    lines[4:4] = ["one more\n", "and one more\n"]
    write(repo.folder, {"c.cpp": "".join(["first\n", *lines, "last"]), A: text(31)})
    write(repo.folder, {"only_removed.cpp": text(20), "new.hpp": "1\n2\n3"})
    (repo.folder / "gone.h").unlink()
    repo.commit()
    assert pushed(repo, base) == {
        "c.cpp": {1, 6, 7, 30, 31},
        A: {31},
        "new.hpp": {1, 2, 3},
    }


def test_text_that_looks_like_a_head_of_git(repo: Repository) -> None:
    """The lines of a file have a sign before them, whatever they are."""
    heads = (
        *("diff --git a/x b/x", "@@ -1 +50,3 @@", "-- a/x", "++ b/x"),
        *("\rdiff --git a/x b/x", "\r@@ -1 +60,3 @@", "\0@@ -1 +70 @@"),
    )
    repo.commit({A: "".join(f"{head}\n" for head in heads), "z.cpp": "1\n"})
    assert both(repo) == {A: set(range(1, 8)), "z.cpp": {1}}
    repo.commit({A: "".join(f"{head}\n" for head in heads[4:])})
    repo.commit({A: "".join(f"{head}\n" for head in heads)})
    assert pushed(repo, repo.git("rev-parse", "HEAD~1")) == {A: {1, 2, 3, 4}}


def test_only_the_files_of_c_and_cpp_in_the_project(tmp_path: Path) -> None:
    names = ("app/a.c", "app/x/b.h", "app/CMakeLists.txt", "app/README.md", "app/c.qml")
    others = ("a.cpp", "apple/a.cpp", "tool/a.cpp")
    repo = clone(tmp_path / "demo", dict.fromkeys((*names, *others), "1\n"))
    repo.commit(dict.fromkeys((*names, *others), "1\n2\n"))
    base = repo.git("rev-parse", "HEAD~1")
    expected: Found = {"app/a.c": {2}, "app/x/b.h": {2}}
    assert pushed(repo, base, project="app") == expected
    assert by_hand(repo, project="app") == expected
    all_lines = dict.fromkeys(expected, "all")
    assert pushed(repo, project="app") == all_lines
    repo.git("remote", "remove", "origin")
    assert by_hand(repo, project="app") == all_lines


def test_a_project_behind_a_link(repo: Repository, tmp_path: Path) -> None:
    """The files have their real paths."""
    base = repo.git("rev-parse", "HEAD")
    commit = repo.commit_lines(A, 5)
    (tmp_path / "link").symlink_to(repo.folder / "src")
    git = git_of(tmp_path / "link", Output())
    push = Push(commit, FEAT, (base,), has_news=True, is_shallow_end=False)
    found = added_lines(git, push, tmp_path / "link", tmp_path / "index")
    assert found == {repo.folder / A: Lines(frozenset({5}))}


def test_unusual_names(tmp_path: Path) -> None:
    repo = clone(tmp_path / "demo", dict.fromkeys(UNUSUAL, text(10)))
    for number, name in enumerate(UNUSUAL, 1):
        data = text(30, {number: "new"}).splitlines(keepends=True)[:10]
        write(repo.folder, {name: "".join(data)})
    repo.commit({f"new {name}": "1\n" for name in UNUSUAL if "/" not in name})
    changed = {name: {number} for number, name in enumerate(UNUSUAL, 1) if number < 11}
    new = {f"new {name}": {1} for name in UNUSUAL if "/" not in name}
    assert both(repo) == {**changed, **new}
    repo.git("remote", "remove", "origin")
    assert pushed(repo) == by_hand(repo) == dict.fromkeys((*UNUSUAL, *new), "all")


def test_files_that_were_moved(tmp_path: Path) -> None:
    """Only what has changed in them counts, also in one from outside of the project."""
    files = {"app/a.cpp": text(30), "app/b.cpp": text(40), "lib/c.txt": text(50)}
    repo = clone(tmp_path / "demo", files)
    for old, new in (("a", "x y"), ("b", "sub/b")):
        (repo.folder / f"app/{new}.cpp").parent.mkdir(exist_ok=True)
        repo.git("mv", f"app/{old}.cpp", f"app/{new}.cpp")
    repo.git("mv", "lib/c.txt", "app/c.cpp")
    repo.change("app/x y.cpp", 7)
    repo.change("app/c.cpp", 9)
    repo.commit()
    base = repo.git("rev-parse", "HEAD~1")
    expected = {"app/x y.cpp": {7}, "app/c.cpp": {9}}
    assert pushed(repo, base, project="app") == expected
    assert by_hand(repo, project="app") == expected


@pytest.mark.parametrize("attribute", ["-diff", "binary", "diff=own"])
def test_a_file_that_git_takes_for_a_binary_one(
    attribute: str, tmp_path: Path, repo: Repository
) -> None:
    mark = tmp_path / "started"
    program = tmp_path / "convert"
    program.write_text(f"#!/bin/sh\ntouch '{mark}'\n", encoding="utf-8")
    program.chmod(0o755)
    repo.git("config", "diff.own.textconv", str(program))
    repo.git("config", "diff.own.command", str(program))
    repo.commit({".gitattributes": f"*.cpp {attribute}\n"})
    repo.push("HEAD:refs/heads/main")
    repo.commit_lines(A, 5)
    assert both(repo) == {A: {5}}
    assert not mark.exists()


def test_other_kinds_of_changes(tmp_path: Path) -> None:
    """A file counts by what it is now, and one with another kind before is a new one."""
    library = clone(tmp_path / "library", {"lib.h": "1\n"})
    kinds = {"to_file.cpp": "", "to_link.cpp": text(5), "to_module.cpp": text(5)}
    others = {"mode.cpp": text(5), "to_empty.cpp": text(5), "to_folder.cpp": text(5)}
    repo = repository(tmp_path / "demo", {**kinds, **others, "crlf.cpp": "1\n2\n3\n"})
    add = ("submodule", "--quiet", "add", str(library.folder))
    repo.git(*add, "changed.cpp")
    repo.git(*add, "from_module.cpp")
    (repo.folder / "to_file.cpp").unlink()
    (repo.folder / "to_file.cpp").symlink_to("mode.cpp")
    base = repo.commit()

    for name in ("to_file.cpp", "to_link.cpp", "to_module.cpp", "to_folder.cpp"):
        (repo.folder / name).unlink()
    (repo.folder / "to_link.cpp").symlink_to("mode.cpp")
    repo.git("rm", "--quiet", "--cached", "to_module.cpp")
    repo.git(*add, "to_module.cpp")
    repo.git("rm", "--quiet", "from_module.cpp")
    (repo.folder / "mode.cpp").chmod(0o755)
    Repository(repo.folder / "changed.cpp").commit({"lib.h": "2\n"})
    repo.commit(
        {
            "to_file.cpp": text(3),
            "from_module.cpp": text(4),
            "to_empty.cpp": "",
            "to_folder.cpp/a.cpp": "1\n",
            "new_empty.cpp": "",
            "crlf.cpp": "1\r\n2\n3\r\n",
        }
    )
    expected = {
        "to_file.cpp": {1, 2, 3},
        "from_module.cpp": {1, 2, 3, 4},
        "to_folder.cpp/a.cpp": {1},
        "crlf.cpp": {1, 3},
    }
    assert pushed(repo, base) == expected
    # On the disk also what git says of a submodule with a new file changes nothing.
    write(repo.folder / "changed.cpp", {"new.cpp": "1\n"})
    push = Push(None, "", (base,), has_news=True, is_shallow_end=False)
    assert lines_of(push, repo) == expected


def test_all_lines(tmp_path: Path) -> None:
    """Without something to compare with, only files with a line count."""
    library = clone(tmp_path / "library", {"lib.h": "1\n"})
    names = ("a.cpp", "b/c.hpp", "a\nb.cpp", os.fsdecode(b"\xff.c"))
    repo = repository(
        tmp_path / "demo", {**dict.fromkeys(names, "1"), "empty.cpp": "", "a.txt": "1"}
    )
    (repo.folder / "a.cpp").chmod(0o755)
    (repo.folder / "link.cpp").symlink_to("a.cpp")
    repo.git("submodule", "--quiet", "add", str(library.folder), "library.cpp")
    repo.commit()
    expected = dict.fromkeys(names, "all")
    assert pushed(repo) == expected
    assert by_hand(repo) == expected


def test_the_id_of_an_empty_file_with_longer_names(tmp_path: Path) -> None:
    """A repository can have names of another length for its commits and its files."""
    (tmp_path / "demo").mkdir()
    repo = Repository(tmp_path / "demo")
    repo.git("init", "--quiet", "--object-format=sha256")
    repo.commit({"empty.cpp": "", "a.cpp": "1\n"})
    assert pushed(repo) == {"a.cpp": "all"}
    repo.commit({"empty.cpp": "1\n"})
    assert pushed(repo, repo.git("rev-parse", "HEAD~1")) == {"empty.cpp": {1}}


# --- What a user has set

SETTINGS: Final = """\
[core]
    abbrev = 20
    attributesFile = {folder}/attributes
    fsmonitor = {folder}/program
    pager = {folder}/program
    quotePath = false
    whitespace = cr-at-eol
[color]
    diff = always
    ui = always
[diff]
    algorithm = patience
    autoRefreshIndex = false
    colorMoved = zebra
    context = 5
    dirstat = files
    external = {folder}/program
    ignoreSubmodules = all
    indentHeuristic = false
    interHunkContext = 10
    mnemonicPrefix = true
    noprefix = true
    orderFile = {folder}/order
    relative = true
    renameLimit = 1
    renames = false
    statGraphWidth = 1
    submodule = log
    suppressBlankEmpty = true
    wordRegex = .
    wsErrorHighlight = all
[pager]
    diff = true
[status]
    renames = false
"""


def with_settings(patch: pytest.MonkeyPatch, folder: Path) -> Path:
    """Set all that could disturb an answer of git, and return what must not start."""
    program, mark = folder / "program", folder / "started"
    program.write_text(f"#!/bin/sh\ntouch '{mark}'\n", encoding="utf-8")
    program.chmod(0o755)
    settings = {
        "settings": SETTINGS.format(folder=folder),
        "order": "*.h\nz*\n*.cpp\n",
        "attributes": "*.cpp -diff\n",
    }
    write(folder, settings)
    patch.setenv("GIT_CONFIG_GLOBAL", str(folder / "settings"))
    patch.setenv("GIT_DIFF_OPTS", "--unified=3")
    patch.setenv("GIT_EXTERNAL_DIFF", str(program))
    return mark


def test_all_settings_of_a_user_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing of `git diff` that a user can set changes which lines count."""
    library = clone(tmp_path / "library", {"lib.h": "1\n"})
    names = ("a.cpp", "b.cpp", "c.cpp", "z.cpp", "app/a.h", "touched.cpp")
    repo = clone(
        tmp_path / "demo",
        {name: text(30, {1: name, 2: ""}) for name in names},
    )
    repo.git("submodule", "--quiet", "add", str(library.folder), "library")
    base = repo.commit()
    repo.push("HEAD:refs/heads/main")
    Repository(repo.folder / "library").commit({"lib.h": "2\n"})
    for old in ("a", "b", "c"):
        repo.git("mv", f"{old}.cpp", f"moved {old}.cpp")
        repo.change(f"moved {old}.cpp", 3, 7)
    repo.change("z.cpp", 5, 6, 12)
    repo.change("app/a.h", 9)
    repo.commit()
    os.utime(repo.folder / "touched.cpp", (1, 1))
    mark = with_settings(monkeypatch, tmp_path)
    expected = {
        **{f"moved {old}.cpp": {3, 7} for old in ("a", "b", "c")},
        "z.cpp": {5, 6, 12},
        "app/a.h": {9},
    }
    assert pushed(repo, base) == expected
    assert by_hand(repo) == expected
    assert pushed(repo, base, project="app") == {"app/a.h": {9}}
    assert by_hand(repo, project="app") == {"app/a.h": {9}}
    assert not mark.exists()


# --- The files on the disk


def test_what_is_not_committed(repo: Repository) -> None:
    """Staged or not, and staged and changed again: the disk counts."""
    repo.change(A, 5, 6)
    repo.git("add", A)
    repo.commit_lines("src/b.cpp", 1)
    repo.push("HEAD:refs/heads/main")
    repo.change(A, 10, 11)
    repo.git("add", A)
    repo.change(A, 12)
    repo.change(A, 11, to="line")
    assert by_hand(repo) == {A: {10, 12}}
    repo.git("add", "--all")
    assert by_hand(repo) == {A: {10, 12}}


def test_what_is_staged_and_taken_back_on_the_disk(repo: Repository) -> None:
    repo.change(A, 5)
    repo.git("add", A)
    write(repo.folder, {A: text(30)})
    assert by_hand(repo) == {}


def test_a_file_that_was_only_touched(repo: Repository) -> None:
    """Git would have to look into it, and could name it without a change."""
    os.utime(repo.folder / A, (1, 1))
    repo.change(B, 3)
    assert by_hand(repo) == {B: {3}}


def test_new_files(repo: Repository) -> None:
    """Those that git would add count with all lines, but not what a build has made."""
    kept = ("new.cpp", "src/new.h", "a\nb.cpp", "build/a.cpp")
    made = (
        "build/dev/moc_a.cpp",
        "build/pre-push/strict-gcc/ui_a.h",
        "build/check/a.cpp",
        "ignored.cpp",
        "note.txt",
    )
    write(repo.folder, dict.fromkeys((*kept, *made), "1\n"))
    write(repo.folder, {"build/dev/CMakeCache.txt": "", "empty.cpp": ""})
    write(repo.folder, {".git/info/exclude": "ignored.*\n"})
    (repo.folder / "link.cpp").symlink_to("new.cpp")
    os.mkfifo(repo.folder / "pipe.cpp")
    repository(repo.folder / "other.cpp", {"a.cpp": "1\n"})
    expected: Mapping[str, set[int] | str] = dict.fromkeys(kept, "all")
    assert by_hand(repo) == expected
    repo.git("remote", "remove", "origin")
    assert by_hand(repo) == {**expected, A: "all", B: "all"}


def test_a_new_file_that_git_already_expects(repo: Repository) -> None:
    write(repo.folder, {"new.cpp": "1\n2\n", "empty.cpp": ""})
    repo.git("add", "--intent-to-add", "new.cpp", "empty.cpp")
    assert by_hand(repo) == {"new.cpp": {1, 2}}


def test_a_file_that_is_removed(repo: Repository) -> None:
    (repo.folder / A).unlink()
    assert by_hand(repo) == {}
    repo.git("remote", "remove", "origin")
    assert by_hand(repo) == {B: "all"}


def test_a_folder_that_is_a_link_now(repo: Repository, tmp_path: Path) -> None:
    """Git still knows the files in it, but they are others."""
    write(tmp_path / "other", {"a.cpp": "1\n", "b.cpp": "1\n"})
    (repo.folder / "src").rename(repo.folder.with_name("old src"))
    (repo.folder / "src").symlink_to(tmp_path / "other")
    assert by_hand(repo) == {}
    repo.git("remote", "remove", "origin")
    assert by_hand(repo) == {}


def test_a_conflict(repo: Repository) -> None:
    """Git has three versions of the file, and the one on the disk counts."""
    repo.git("switch", "--quiet", "--create", "other")
    repo.commit_lines(A, 5, to="other")
    repo.git("switch", "--quiet", "main")
    repo.commit_lines(A, 5, to="main")
    repo.push("main")
    with pytest.raises(subprocess.CalledProcessError):
        repo.git("merge", "--quiet", "other")
    # The marks, and the line of the other branch; that of `main` is not new.
    assert by_hand(repo) == {A: {5, 7, 8, 9}}


def test_a_repository_without_a_commit(tmp_path: Path) -> None:
    """The index can be missing too."""
    (tmp_path / "demo").mkdir()
    repo = Repository(tmp_path / "demo")
    repo.git("init", "--quiet")
    write(repo.folder, {"a.cpp": "1\n", "b.cpp": "1\n", "c.txt": "1\n"})
    assert by_hand(repo) == {"a.cpp": "all", "b.cpp": "all"}
    repo.git("add", "a.cpp")
    assert by_hand(repo) == {"a.cpp": "all", "b.cpp": "all"}


def test_an_index_that_is_missing(repo: Repository) -> None:
    """Git then knows no file, so it would add all of them."""
    (repo.folder / ".git/index").rename(repo.folder.with_name("moved away"))
    assert by_hand(repo) == {A: "all", B: "all"}


def test_a_change_just_after_git_has_looked(repo: Repository) -> None:
    """Such a file has the size and the time that the index names.

    Git then looks into the file, but only when the index is not newer than it. So a copy
    of the index needs its time too.
    """
    repo.git("config", "core.trustctime", "false")
    moment = (10**18, 10**18)
    os.utime(repo.folder / A, ns=moment)
    repo.git("add", "--all")
    repo.change(A, 5, to="LINE")  # as long as before
    assert (repo.folder / A).stat().st_size == len(text(30))
    os.utime(repo.folder / A, ns=moment)
    os.utime(repo.folder / ".git/index", ns=moment)
    assert by_hand(repo) == {A: {5}}


# --- The repository


@pytest.mark.parametrize("split", [False, True], ids=["index", "split index"])
def test_nothing_is_written_and_no_remote_is_asked(
    split: bool, repo: Repository, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git writes into the index of a user what it finds out about a touched file."""
    write(repo.folder, {f"src/{number}.h": "1\n" for number in range(20)})
    base = repo.commit()
    repo.push("HEAD:refs/heads/main")
    repo.commit_lines(A, 5)
    if split:
        repo.git("config", "core.splitIndex", "true")
        repo.git("config", "splitIndex.maxPercentChange", "0")
        repo.git("update-index", "--split-index")
    for number in range(20):
        os.utime(repo.folder / f"src/{number}.h", (1, 1))
    repo.folder.with_name("demo-origin.git").rename(tmp_path / "away")

    def contents() -> dict[str, bytes]:
        found = snapshot(repo.folder)
        return {name: content for name, (_, content) in found.items()}

    before = contents()
    assert by_hand(repo) == {A: {5}}
    assert pushed(repo, base) == {A: {5}}
    assert contents() == before
    # The test would notice it: this is what git does by itself.
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")
    null = subprocess.DEVNULL
    subprocess.run(["git", "diff", base], cwd=repo.folder, check=True, stdout=null)
    assert contents() != before


def test_a_linked_worktree(repo: Repository, tmp_path: Path) -> None:
    """It has an index of its own."""
    repo.git("worktree", "add", "--quiet", "--detach", str(tmp_path / "tree"))
    tree = Repository(tmp_path / "tree")
    tree.change(A, 5)
    tree.git("add", A)
    repo.change(A, 8)
    assert by_hand(tree) == {A: {5}}
    assert by_hand(repo) == {A: {8}}


@not_as_root
def test_files_that_nobody_may_look_at(repo: Repository) -> None:
    """To leave them out would be a success for something that nobody has seen."""
    index, closed = repo.folder / ".git/index", repo.folder / "src"
    repo.change(A, 5)
    index.chmod(0)
    with pytest.raises(ToolError) as error:
        by_hand(repo)
    index.chmod(0o600)
    assert str(error.value).startswith(f"cannot copy {index}: ")
    repo.git("remote", "remove", "origin")
    closed.chmod(0)
    try:
        with pytest.raises(ToolError) as error:
            by_hand(repo)
    finally:
        closed.chmod(0o700)
    assert str(error.value).startswith(f"cannot read {closed}/")


def test_an_answer_that_does_not_fit() -> None:
    """No version of git is known that gives one, so here it is written by hand."""
    record = b":100644 100644 1111111 2222222 M\0a.cpp\0\0"
    part = b"diff --git a/a.cpp b/a.cpp\n@@ -1 +1,2 @@\n-1\n+2\n+3\n"
    assert _read(record + part) == {b"a.cpp": {1, 2}}
    for answer, count in ((record, 0), (record + part * 2, 2)):
        with pytest.raises(ToolError) as error:
            _read(answer)
        assert (error.value.status, str(error.value)) == (
            Status.FAILED,
            f"git shows {count} differences, but names files for 1, so nobody can tell "
            "which lines are new; report this with your version of git",
        )


def test_git_needs_too_long(
    repo: Repository, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Many files that were moved and changed take minutes, so this limit is another one."""
    assert changed_lines._LIMIT_S > QUESTION_LIMIT
    program = shutil.which("git")
    slow = tmp_path / "bin/git"
    slow.parent.mkdir()
    slow.write_text(
        f"#!/bin/sh\ncase \" $* \" in *' diff '*) sleep 60 ;; esac\nexec '{program}' \"$@\"\n",
        encoding="utf-8",
    )
    slow.chmod(0o700)
    monkeypatch.setenv("PATH", str(slow.parent), prepend=os.pathsep)
    monkeypatch.setattr(changed_lines, "_LIMIT_S", 0.5)
    with pytest.raises(NoAnswerError) as error:
        by_hand(repo)
    assert str(error.value) == (
        "git gave no answer within 0.5 seconds; when the push moves thousands of files, "
        "push the commit that moves them first, and the changes in them after it"
    )


def test_a_commit_that_is_not_there(
    repo: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nobody can say then which lines are new."""
    with pytest.raises(ToolError) as error:
        pushed(repo, "1" * 40)
    assert (error.value.status, str(error.value)) == (
        Status.FAILED,
        f"git cannot read the repository of {repo.folder}; see its message above",
    )
    assert complaint(repo.folder, "diff", "1" * 40) in capfd.readouterr().err


# --- Whether the numbers are those of clang


@pytest.mark.parametrize(
    ("content", "is_lone"),
    [
        (b"", False),
        (b"int a;\nint b;\n", False),
        (b"int a;\r\nint b;\r\n", False),
        (b"int a;\rint b;\r", True),
        (b"int a;\r\r\nint b;\n", True),
        (b"// \xff banner\rint a;\n", True),
    ],
)
def test_a_carriage_return_alone(content: bytes, is_lone: bool, tmp_path: Path) -> None:
    """clang counts a line for it, and git none."""
    path = tmp_path / "a.cpp"
    path.write_bytes(content)
    assert has_lone_return(path) == is_lone


@not_as_root
def test_a_file_whose_lines_nobody_can_count(tmp_path: Path) -> None:
    path = tmp_path / "a.cpp"
    path.touch(mode=0)
    with pytest.raises(ToolError) as error:
        has_lone_return(path)
    assert (
        str(error.value) == f"cannot read {path}: Permission denied; allow reading it"
    )

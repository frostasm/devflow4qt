"""Whether the files on the disk are those of a pushed commit."""

import os
import shlex
from pathlib import Path

import pytest

from devflow4qt.output import Output, Status, ToolError
from devflow4qt.pushed import Push, find_push
from devflow4qt.sources import git_of
from devflow4qt.work_tree import check_settings_known, check_work_tree, unknown_files
from tests.samples_format import write
from tests.samples_push import (
    FEAT,
    MAIN,
    A,
    B,
    Repository,
    clone,
    complaint,
    tell,
    told,
)
from tests.support import paste, snapshot

pytestmark = pytest.mark.usefixtures("home")

LIB = "lib"
START = ", and the hook looks at the files on the disk; "
END = ", so the result is not for the pushed commit; "
STASH = (
    "put your changes away with git stash, push again, and get them back with git stash "
    "pop --index"
)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    """A clone with `A`, `B` and the submodule `LIB`, on `feat`; the current folder."""
    library = clone(tmp_path / "library", {"lib.h": "1\n"})
    library.commit({"lib.h": "2\n"})
    library.push(MAIN)
    repo = clone(tmp_path / "demo")
    repo.git("switch", "--quiet", "--create", FEAT)
    source = str(tmp_path / "library-origin.git")
    repo.git("submodule", "--quiet", "add", source, LIB)
    repo.commit({".clang-tidy": "Checks: 'bugprone-*'\n"})
    monkeypatch.chdir(repo.folder)
    tell(monkeypatch, told(repo.git("rev-parse", FEAT)))
    return repo


def library(repo: Repository) -> Repository:
    return Repository(repo.folder / LIB)


def push_of(repo: Repository) -> Push:
    return find_push(git_of(repo.folder, Output()))


def check(repo: Repository, *files: str, at_end: bool = False) -> None:
    git = git_of(repo.folder, Output())
    paths = (repo.folder / name for name in files)
    check_work_tree(git, push_of(repo), paths, at_end=at_end)


def refusal(repo: Repository, *files: str) -> str:
    """Return why the push is refused; at the end the reason is the same."""
    messages = []
    for at_end in (False, True):
        with pytest.raises(ToolError) as error:
            check(repo, *files, at_end=at_end)
        assert error.value.status == Status.FAILED
        messages.append(str(error.value))
    start, end = messages
    assert end == start.replace(START, END) != start
    return start


# --- The pushed commit


def test_the_work_tree_of_the_pushed_commit(repo: Repository) -> None:
    """New files, ignored ones and a touched one are no difference."""
    write(repo.folder, {"new.cpp": "", ".git/info/exclude": "*.o\n", "a.o": ""})
    write(library(repo).folder, {"new.h": ""})
    os.utime(repo.folder / A, (1, 1))
    check(repo, A, B)
    check(repo, A, B, at_end=True)
    # Another branch with the same commit is the same work tree.
    repo.git("switch", "--quiet", "--create", "same")
    check(repo, A)
    repo.git("switch", "--quiet", "--detach")
    check(repo, A)


def test_another_commit(repo: Repository) -> None:
    """The same files are not enough: what a build says can depend on the commit."""
    expected = (
        f"feat is pushed, but another commit is checked out{START}switch to it first "
        "with git switch feat, and push again"
    )
    repo.git("switch", "--quiet", MAIN)
    assert refusal(repo, A) == expected
    repo.git("switch", "--quiet", "--create", "same", FEAT)
    repo.commit()
    assert refusal(repo) == expected


def test_a_branch_that_has_gone_on(repo: Repository) -> None:
    """It is checked out, so nobody can switch to it."""
    repo.commit()
    assert refusal(repo) == (
        f"feat has another commit than the pushed one now{START}push again"
    )


def test_the_command_for_another_commit(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A shell can run it for every name, and for a tag, which is no branch."""
    name = "it's;$HOME"
    for ref, called in (
        (f"refs/heads/{name}", name),
        ("refs/tags/v1", None),
    ):
        repo.git("update-ref", ref, FEAT)
        repo.git("switch", "--quiet", MAIN)
        tell(monkeypatch, told("", ref))
        push = push_of(repo)
        assert push.commit is not None
        message = refusal(repo)
        command = message.split(" first with ")[1].removesuffix(", and push again")
        *options, target = shlex.split(command)
        if called is None:
            assert options == ["git", "switch", "--detach"]
            assert push.commit.startswith(target)
        else:
            assert (options, target) == (["git", "switch"], called)
        paste([command], repo.folder)
        check(repo)


def test_a_head_without_a_commit(repo: Repository) -> None:
    repo.git("switch", "--quiet", "--orphan", "empty")
    assert refusal(repo).startswith("feat is pushed, but another commit is checked out")


# --- Tracked files


def test_a_change_that_is_not_staged(repo: Repository) -> None:
    """The first file is named, also when the push has not changed it."""
    repo.change(B, 1)
    repo.change(A, 1)
    assert refusal(repo) == f"{A} is not as in the pushed commit{START}{STASH}"


def test_a_staged_change(repo: Repository) -> None:
    write(repo.folder, {".clang-tidy": "Checks: '-*'\n"})
    repo.git("add", ".clang-tidy")
    expected = f".clang-tidy is not as in the pushed commit{START}{STASH}"
    assert refusal(repo) == expected
    # Also when the file on the disk is the right one again.
    write(repo.folder, {".clang-tidy": "Checks: 'bugprone-*'\n"})
    assert refusal(repo) == expected


def test_what_helps_with_a_change(repo: Repository) -> None:
    """All is as before afterwards, what was staged too."""
    repo.change(A, 1)
    repo.git("add", A)
    repo.change(A, 2)
    (repo.folder / B).unlink()
    before = repo.git("status", "--porcelain")
    identity = {"GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.com"}
    identity |= {"GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "t@example.com"}
    assert STASH in refusal(repo)
    paste(["git stash"], repo.folder, identity)
    check(repo, A, B)
    paste(["git stash pop --index"], repo.folder)
    assert repo.git("status", "--porcelain") == before


def test_files_that_come_and_go(repo: Repository) -> None:
    """A new file counts as soon as it is staged, and a moved one by its old name."""
    repo.git("mv", A, "src/z.cpp")
    assert refusal(repo).startswith(f"{A} is not as in the pushed commit")
    repo.git("mv", "src/z.cpp", A)
    write(repo.folder, {"new.cpp": "1\n"})
    repo.git("add", "new.cpp")
    assert refusal(repo).startswith("new.cpp is not as in the pushed commit")
    repo.git("rm", "--quiet", "--cached", "new.cpp")
    (repo.folder / B).chmod(0o755)
    assert refusal(repo).startswith(f"{B} is not as in the pushed commit")


@pytest.mark.parametrize("name", ["a b.txt", "a\nb.txt", 'a"b.txt', "u b.txt"])
def test_an_unusual_name(name: str, repo: Repository) -> None:
    repo.commit({name: "1\n"})
    repo.push(FEAT)
    write(repo.folder, {name: "2\n"})
    with pytest.MonkeyPatch.context() as patch:
        tell(patch, told(repo.git("rev-parse", FEAT)))
        message = refusal(repo)
    assert message.startswith(
        f"{name if name.isprintable() else repr(name)} is not as in the pushed commit"
    )
    assert "\n" not in message


def test_a_conflict(repo: Repository, monkeypatch: pytest.MonkeyPatch) -> None:
    """Git puts nothing away then, whatever else has changed."""
    repo.git("switch", "--quiet", "--create", "other", MAIN)
    repo.change(A, 1)
    repo.commit_lines(B, 5, to="other")
    repo.git("switch", "--quiet", FEAT)
    tell(monkeypatch, told(repo.commit_lines(B, 5)))
    complaint(repo.folder, "-c", "user.name=t", "-c", "user.email=t", "merge", "other")
    assert refusal(repo) == (
        f"{B} has a conflict that is not solved{START}solve it and commit, or give up "
        "what has led to it, and push again"
    )


def test_a_file_that_is_not_on_the_disk(repo: Repository) -> None:
    """Git shows no difference for what a sparse checkout leaves out."""
    write(repo.folder, {"docs/a.txt": "1\n"})
    with pytest.MonkeyPatch.context() as patch:
        tell(patch, told(repo.commit()))
        repo.git("sparse-checkout", "set", "docs")
        check(repo, "docs/a.txt")
        assert refusal(repo, "docs/a.txt", B, A) == (
            f"{A} is not on the disk{START}add its folder with git sparse-checkout add, "
            "and push again"
        )
        paste(["git sparse-checkout add src"], repo.folder)
        check(repo, A, B)


# --- Submodules


def test_a_submodule_at_another_commit(repo: Repository) -> None:
    library(repo).git("switch", "--quiet", "--detach", "HEAD~1")
    assert refusal(repo) == (
        f"the submodule {LIB} is not at the commit that the pushed one names{START}"
        "commit it, or take it back with git submodule update, and push again"
    )
    paste(["git submodule update"], repo.folder)
    check(repo)


def test_a_submodule_whose_other_commit_is_staged(repo: Repository) -> None:
    """Neither git stash nor git submodule update alone takes this back."""
    library(repo).git("switch", "--quiet", "--detach", "HEAD~1")
    repo.git("add", LIB)
    expected = (
        f"the submodule {LIB} is not at the commit that the pushed one names{START}"
        f"commit it, or take it back with git restore --staged {LIB} and git submodule "
        "update, and push again"
    )
    assert refusal(repo) == expected
    # Also when the right commit is checked out in it again.
    library(repo).git("switch", "--quiet", "--detach", "-")
    assert refusal(repo) == expected
    paste([f"git restore --staged {LIB}", "git submodule update"], repo.folder)
    check(repo)


def test_a_submodule_with_a_changed_file(repo: Repository) -> None:
    write(library(repo).folder, {"lib.h": "3\n"})
    assert refusal(repo) == (
        f"the submodule {LIB} has a changed file{START}commit it, or put it away with "
        f"git -C {LIB} stash, and push again"
    )


def test_a_submodule_whose_folder_is_gone(repo: Repository) -> None:
    library(repo).folder.rename(repo.folder.with_name("moved away"))
    assert refusal(repo).startswith(f"the submodule {LIB} is not at the commit ")
    paste(["git submodule update"], repo.folder)
    check(repo)


def test_a_submodule_that_was_never_fetched(
    repo: Repository, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its folder is empty. Whoever needs it hears that from CMake."""
    repo.push(FEAT)
    repo.git("clone", "--quiet", "-b", FEAT, "../demo-origin.git", "../fresh")
    fresh = Repository(tmp_path / "fresh")
    tell(monkeypatch, told(fresh.git("rev-parse", "HEAD")))
    assert list((fresh.folder / LIB).iterdir()) == []
    check(fresh, A)


# --- Git


def test_all_settings_of_a_user_at_once(
    repo: Repository, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """None hides a difference, or adds one: here something is in the stash."""
    repo.change(A, 1)
    repo.git("stash")
    settings = """\
[core]
    quotePath = false
[diff]
    ignoreSubmodules = all
    relative = true
    renames = false
[status]
    aheadBehind = true
    branch = true
    relativePaths = true
    renames = copies
    short = true
    showStash = true
    showUntrackedFiles = all
    submoduleSummary = true
"""
    write(tmp_path, {"settings": settings})
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "settings"))
    repo.git("config", f"submodule.{LIB}.ignore", "all")
    write(repo.folder, {"new.cpp": ""})
    git = git_of(repo.folder / "src", Output())
    monkeypatch.chdir(repo.folder / "src")
    push = push_of(repo)
    check_work_tree(git, push, ())
    library(repo).git("switch", "--quiet", "--detach", "HEAD~1")
    with pytest.raises(ToolError) as error:
        check_work_tree(git, push, ())
    assert str(error.value).startswith(f"the submodule ../{LIB} is not at the commit")


def test_nothing_is_written_and_no_remote_is_asked(
    repo: Repository, tmp_path: Path
) -> None:
    write(library(repo).folder, {"lib.h": "3\n"})
    os.utime(repo.folder / A, (1, 1))
    for name in ("demo", "library"):
        (tmp_path / f"{name}-origin.git").rename(tmp_path / f"{name} away")
    before = snapshot(repo.folder)
    refusal(repo, A)
    unknown(repo)
    assert snapshot(repo.folder) == before
    repo.git("status")
    assert snapshot(repo.folder) != before  # git by itself writes into the index


# --- Files that git does not know


def unknown(repo: Repository, project: str = ".") -> set[str]:
    """Return the unknown files by their paths from the top of the repository."""
    git = git_of(repo.folder / project, Output())
    found = unknown_files(git, repo.folder / project)
    return {str(path.relative_to(repo.folder)) for path in found}


def test_unknown_files(repo: Repository) -> None:
    """In the whole repository, but not what a build has made, nor what git ignores."""
    kept = {"top.h", "app/src/b.h", "app/build/a.txt", "other/x\ny.h"}
    made = {"app/build/dev/CMakeCache.txt", "app/build/dev/ui_a.h"}
    made |= {"app/build/pre-push/strict-gcc/a.h", "out/CMakeCache.txt", "out/x/a.h"}
    write(repo.folder, dict.fromkeys(kept | made | {"a.o"}, ""))
    write(repo.folder, {".git/info/exclude": "*.o\n"})
    write(library(repo).folder, {"new.h": ""})
    assert unknown(repo, "app") == kept
    repo.git("add", "top.h")
    assert unknown(repo, "app") == kept - {"top.h"}


def test_unknown_files_of_a_later_moment(repo: Repository) -> None:
    """A run asks twice, and a build can have made something meanwhile."""
    git = git_of(repo.folder, Output())
    write(repo.folder, {"a.h": "", "out/b.h": ""})
    assert unknown_files(git, repo.folder) == {
        repo.folder / name for name in ("a.h", "out/b.h")
    }
    write(repo.folder, {"c.h": "", "out/CMakeCache.txt": ""})
    (repo.folder / "a.h").unlink()
    assert unknown_files(git, repo.folder) == {repo.folder / "c.h"}


def test_unknown_files_in_another_repository(repo: Repository) -> None:
    """Git names only the folder of one that was cloned here and never added."""
    write(repo.folder, {"cloned/a.h": "", "cloned/x/b.h": "", "cloned/c.o": ""})
    made = Repository(repo.folder / "cloned")
    made.git("init", "--quiet")
    made.commit()
    assert unknown(repo) == {"cloned/a.h", "cloned/x/b.h", "cloned/c.o"}


def test_an_unknown_link(repo: Repository) -> None:
    """It is unknown itself, and not that to which it leads."""
    (repo.folder / "src/link.h").symlink_to("a.cpp")
    (repo.folder / "folder").symlink_to("src")
    assert unknown(repo) == {"src/link.h", "folder"}


def look_at_settings(repo: Repository, project: str) -> None:
    folder = repo.folder / project
    folder.mkdir(exist_ok=True)
    unknown = unknown_files(git_of(folder, Output()), folder)
    check_settings_known(unknown, folder)


def unknown_settings(repo: Repository, project: str) -> str:
    """Return the message about settings that git does not know."""
    with pytest.raises(ToolError) as error:
        look_at_settings(repo, project)
    assert error.value.status == Status.FAILED
    return str(error.value)


@pytest.mark.parametrize("place", [".", "app", "app/src/x"])
def test_unknown_settings(place: str, repo: Repository) -> None:
    """Those in the project and above it count for its files."""
    repo.git("rm", "--quiet", ".clang-tidy")
    write(repo.folder / place, {".clang-tidy": "Checks: '-*'\n"})
    name = os.path.normpath(f"{place}/.clang-tidy")
    assert unknown_settings(repo, "app") == (
        f"{name} is new, and git neither knows nor ignores it, so the push would come "
        "without these settings; add it to git and commit it, or let git ignore it"
    )
    write(repo.folder, {".git/info/exclude": ".clang-tidy\n"})
    look_at_settings(repo, "app")


def test_unknown_settings_that_do_not_count(repo: Repository) -> None:
    others = ("other/.clang-tidy", "app/x.clang-tidy", "app/.clang-tidy.txt")
    write(repo.folder, dict.fromkeys((*others, "app/build/x/CMakeCache.txt"), ""))
    write(repo.folder, {"app/build/x/_deps/.clang-tidy": ""})
    look_at_settings(repo, "app")
    look_at_settings(repo, "oth")


def test_unknown_settings_that_are_a_link(repo: Repository) -> None:
    """The name counts, also when git knows the file to which it leads."""
    (repo.folder / "src/.clang-tidy").symlink_to("../.clang-tidy")
    assert unknown_settings(repo, ".").startswith("src/.clang-tidy is new, and git ")


def test_unknown_settings_of_a_project_behind_a_link(
    repo: Repository, tmp_path: Path
) -> None:
    write(repo.folder, {"src/.clang-tidy": ""})
    (tmp_path / "link").symlink_to(repo.folder / "src")
    git = git_of(tmp_path / "link", Output())
    unknown = unknown_files(git, tmp_path / "link")
    with pytest.raises(ToolError):
        check_settings_known(unknown, tmp_path / "link")

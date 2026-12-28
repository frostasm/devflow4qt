"""Whether the files on the disk are those of a pushed commit."""

import os
import shlex
from collections.abc import Collection, Iterable, Iterator
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.folder import REPOSITORY
from devflow4qt.output import ToolError, shown
from devflow4qt.pushed import BRANCHES, Push
from devflow4qt.qt import real_path
from devflow4qt.sources import Git, would_add

_SETTINGS: Final = ".clang-tidy"
# New files are left out: for those of the repository there is another question, and those
# of a submodule do not count. A moved file has two entries, so each entry has one name.
_STATUS: Final = (
    *("status", "--porcelain=v2", "-z", "--no-renames"),
    *("--untracked-files=no", "--ignore-submodules=untracked"),
)
# How an entry of a file begins, and how many fields stand before its name. All others are
# heads, such as the one about the stash.
_CHANGED: Final = b"1 "
_CONFLICT: Final = b"u "
_FIELDS: Final = {_CHANGED: 8, _CONFLICT: 10}
_SAME: Final = "."  # for a state in an entry

_AT_START: Final = "and the hook looks at the files on the disk"
_AT_END: Final = "so the result is not for the pushed commit"
_AGAIN: Final = "and push again"


class _Difference(NamedTuple):
    """Something on the disk that is not as in the pushed commit.

    Attributes:
        what: What it is.
        helps: What helps.
    """

    what: str
    helps: str


def check_work_tree(
    git: Git, push: Push, files: Iterable[Path], *, at_end: bool = False
) -> None:
    """Refuse a push when the files on the disk are not those of its commit.

    New files are no difference, see `unknown_files()`. What the user has hidden from git
    with `git update-index` stays hidden here.

    Args:
        git: The questions to git.
        push: A push, no start by hand.
        files: The files with changed lines. They have to be on the disk.
        at_end: Whether the hook has done its work, and only its result is in question.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: There is a difference, or git gives no answer.
    """
    found = _other_commit(git, push) or _changed_file(git) or _missing_file(files)
    if found:
        reason = _AT_END if at_end else _AT_START
        raise ToolError(f"{found.what}, {reason}; {found.helps}")


def unknown_files(git: Git, project: Path) -> frozenset[Path]:
    """Return the files of the whole repository that git neither knows nor ignores.

    Those that a build has made are not among them. A link has its own path, and not that
    to which it leads.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Git gives no list.
    """
    found = would_add(git, real_path(project), git.root)
    return frozenset(file for path in found for file in _files_at(path))


def check_settings_known(unknown: Collection[Path], project: Path) -> None:
    """Refuse a push when settings of clang-tidy for the project are not in git.

    Args:
        unknown: What `unknown_files()` returns.
        project: The folder of the project.

    Raises:
        ToolError: One of the files is such a one, in the project or above it.
    """
    project = real_path(project)
    for path in sorted(unknown):
        counts = path.is_relative_to(project) or project.is_relative_to(path.parent)
        if path.name == _SETTINGS and counts:
            raise ToolError(
                f"{shown(_from_here(path))} is new, and git neither knows nor ignores it, "
                "so the push would come without these settings; add it to git and commit "
                "it, or let git ignore it"
            )


def _other_commit(git: Git, push: Push) -> _Difference | None:
    """Return the difference when another commit than the pushed one is checked out."""
    head = git.commit("HEAD")
    if head == push.commit:
        return None
    name = shown(push.name)
    if push.is_branch and head == git.commit(f"{BRANCHES}{push.name}"):
        return _Difference(
            f"{name} has another commit than the pushed one now", "push again"
        )
    options = "" if push.is_branch else "--detach "
    return _Difference(
        f"{name} is pushed, but another commit is checked out",
        f"switch to it first with git switch {options}{_word(push.name)}, {_AGAIN}",
    )


def _changed_file(git: Git) -> _Difference | None:
    """Return the first difference that git shows, staged or not."""
    answer = git.read(*_STATUS)
    entries = [e for e in answer.split(b"\0") if e.startswith(tuple(_FIELDS))]
    if not entries:
        return None
    # With a conflict git puts no other change away either.
    entry = next((e for e in entries if e.startswith(_CONFLICT)), entries[0])
    kind = entry[:2]
    _, states, module, *_, name = os.fsdecode(entry).split(" ", _FIELDS[kind])
    path = _from_here(git.root / name)
    if kind == _CONFLICT:
        return _Difference(
            f"{shown(path)} has a conflict that is not solved",
            f"solve it and commit, or give up what has led to it, {_AGAIN}",
        )
    if module.startswith("S"):
        return _changed_module(path, states, module)
    return _Difference(
        f"{shown(path)} is not as in the pushed commit",
        "put your changes away with git stash, push again, and get them back with "
        "git stash pop --index",
    )


def _changed_module(path: str, states: str, module: str) -> _Difference:
    """Return what is different in a submodule. `git stash` does not put it away.

    Args:
        path: Where it is.
        states: That of the index and that of the disk.
        module: `S`, then `C` when another commit is checked out, `M` when a file has
            changed, and what does not count.
    """
    is_staged = states[0] != _SAME
    if module[1:3] == ".M" and not is_staged:
        return _Difference(
            f"the submodule {shown(path)} has a changed file",
            f"commit it, or put it away with git -C {_word(path)} stash, {_AGAIN}",
        )
    before = f"git restore --staged {_word(path)} and " if is_staged else ""
    return _Difference(
        f"the submodule {shown(path)} is not at the commit that the pushed one names",
        f"commit it, or take it back with {before}git submodule update, {_AGAIN}",
    )


def _missing_file(files: Iterable[Path]) -> _Difference | None:
    """Return the first file that is not on the disk. Git shows some of them as unchanged."""
    for path in sorted(files):
        if not os.path.lexists(path):
            return _Difference(
                f"{shown(_from_here(path))} is not on the disk",
                f"add its folder with git sparse-checkout add, {_AGAIN}",
            )
    return None


def _files_at(path: Path) -> Iterator[Path]:
    """Yield a file, or all files of another repository, of which git names the folder."""
    if path.is_symlink() or not path.is_dir():
        yield path
        return
    for folder, below, names in os.walk(path):
        if REPOSITORY in below:
            below.remove(REPOSITORY)  # git keeps its data there
        yield from (Path(folder, name) for name in names if name != REPOSITORY)


def _from_here(path: Path) -> str:
    """Return a path as it is reached from the current folder."""
    return os.path.relpath(path)


def _word(text: str) -> str:
    """Return a name for a command in a message."""
    return shown(shlex.quote(text))

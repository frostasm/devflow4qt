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
from devflow4qt.sources import C_AND_CPP, HEADERS, MODULES, Git, would_add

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
# What git keeps as long as something is not finished, and the command that has begun it.
_UNFINISHED: Final = {
    "MERGE_HEAD": "merge",
    "CHERRY_PICK_HEAD": "cherry-pick",
    "REVERT_HEAD": "revert",
}

_AT_START: Final = "and the hook looks at the files on the disk"
_AT_END: Final = "so the result is not for the pushed commit"
_AGAIN: Final = "and push again"
# What helps with a file that differs after the hook has done its work. A push with the
# file as it is would be refused at its start, and when the build of the hook has written
# the file, it does so again after `git stash`.
_WRITTEN: Final = (
    "commit it or take it back, and push again; when the project writes it while it is "
    "configured, let it write into the build folder instead"
)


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

    New files are no difference, see `unknown_paths()`. What the user has hidden from git
    with `git update-index` stays hidden here.

    Args:
        git: The questions to git.
        push: A push, no start by hand.
        files: The files with changed lines. They have to be on the disk, and so have the
            settings of clang-tidy that git has for their folders and those above. When
            one of them is a header, this holds for the settings of all sources on the
            disk too, because it is looked at with those of one that includes it.
        at_end: Whether the hook has done its work, and only its result is in question.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: There is a difference, or git gives no answer.
    """
    files = tuple(files)
    found = (
        _other_commit(git, push)
        or _changed_file(git, at_end=at_end)
        or _missing_file(files)
        or _missing_file(_settings_for(git, [*files, *_includers(git, files)]))
    )
    if found:
        reason = _AT_END if at_end else _AT_START
        raise ToolError(f"{found.what}, {reason}; {found.helps}")


def unknown_paths(git: Git, project: Path) -> frozenset[Path]:
    """Return what git neither knows nor ignores in the whole repository, as git names it.

    What a build has made is not among it. A link has its own path, and not that to which
    it leads. Of another repository or worktree git names only the folder.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Git gives no list.
    """
    return would_add(git, real_path(project), git.root)


def unknown_files(paths: Iterable[Path]) -> frozenset[Path]:
    """Return the files of what `unknown_paths()` names, also of other repositories."""
    return frozenset(file for path in paths for file in _files_at(path))


def check_settings_known(unknown: Collection[Path], project: Path) -> None:
    """Refuse a push when settings of clang-tidy for the project are not in git.

    Args:
        unknown: What `unknown_paths()` returns. Settings in another repository or worktree
            count for no file of the project.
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
    helps = f"switch to it first with git switch {options}{_word(push.name)}, {_AGAIN}"
    if push.is_branch:  # git does not switch to a branch of another worktree
        helps += ", or push from the worktree that has it"
    return _Difference(
        f"this push is for {name}, but another commit is checked out", helps
    )


def _changed_file(git: Git, *, at_end: bool) -> _Difference | None:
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
    is_module = module.startswith("S")
    what = f"the submodule {shown(path)}" if is_module else shown(path)
    if at_end:
        return _Difference(f"{what} has changed while the hook ran", _WRITTEN)
    # `git stash` would end what is not finished, and `git restore --staged` would take back
    # what it has staged. A file that has only changed in a submodule is not part of it.
    is_only_in_module = is_module and states[0] == _SAME
    if not is_only_in_module and (found := _unfinished(git, what)):
        return found
    if is_module:
        own = _unfinished(git, what, git.root / name)
        return own or _changed_module(path, states, module)
    return _Difference(
        f"{what} is not as in the pushed commit",
        "put your changes away with git stash, push again, and get them back with "
        "git stash pop --index",
    )


def _unfinished(git: Git, what: str, module: Path | None = None) -> _Difference | None:
    """Return the difference while a merge or its like is not finished; None without one.

    Args:
        git: The questions to git.
        what: What differs.
        module: The folder of a submodule whose repository is asked; None for the one
            around it.
    """
    where: tuple[str, ...] = ()
    in_it, there, at = "", "", ""
    if module is not None:
        # A folder without this would be a part of the repository around it.
        if not (module / REPOSITORY).exists():
            return None
        where = ("-C", str(module))
        in_it, there = " in it", " there"
        at = f"-C {_word(_from_here(module))} "
    for head, command in _UNFINISHED.items():
        question = (*where, "rev-parse", "--verify", "--quiet", "--end-of-options")
        if git.find(*question, f"{head}^{{commit}}") is not None:
            return _Difference(
                f"{what} is not as in the pushed commit while a {command} is not "
                f"finished{in_it}",
                f"finish the {command} with a commit{there}, or give it up with git "
                f"{at}{command} --abort, {_AGAIN}",
            )
    return None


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


def _settings_for(git: Git, files: Iterable[Path]) -> set[Path]:
    """Return the settings of clang-tidy that git has in the folders of files and above.

    A sparse checkout can leave them out, and git shows that as unchanged.
    """
    folders = {folder for file in files for folder in file.parents}
    places = [
        folder / _SETTINGS for folder in folders if folder.is_relative_to(git.root)
    ]
    return git.tracked(places) if places else set()  # without one git would name all


def _includers(git: Git, files: Iterable[Path]) -> list[Path]:
    """Return the sources that can include the headers among some files.

    Nobody knows which do before the build, and a source without its settings would not
    be asked. So these are all sources of the project that git has and the disk too.

    Returns:
        Nothing when there is no header among the files.
    """
    if not any(path.suffix in HEADERS for path in files):
        return []
    return [
        path
        for path in git.tracked([git.project])
        if path.suffix in C_AND_CPP
        and path.suffix not in HEADERS + MODULES
        and path.exists()
    ]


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

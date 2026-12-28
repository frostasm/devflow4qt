"""Which lines of C and C++ a push brings, from the answers of git."""

import os
import re
import shutil
import stat
import sys
from collections.abc import Container, Iterator, Mapping
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.output import ToolError, shown, unreadable
from devflow4qt.pushed import Push
from devflow4qt.qt import real_path
from devflow4qt.sources import Git, is_c_or_cpp, would_add


@dataclass(frozen=True)
class Lines:
    """Some lines of a file.

    Attributes:
        numbers: Their numbers; the first line is 1.
    """

    numbers: Container[int]

    def __contains__(self, number: int) -> bool:
        return number in self.numbers


ALL: Final = Lines(range(1, sys.maxsize))
# One question for all files, whatever the settings of the user are. First comes a record
# for each file with its modes and its name, then the patch without other lines around.
_DIFF: Final = (
    # The files on the disk are compared with a copy of the index. Without the first one
    # git names files that were only touched, and with a split index it writes one half
    # into the repository.
    *("-c", "diff.autoRefreshIndex=true", "-c", "core.splitIndex=false"),
    *("diff", "--raw", "-z", "-p", "-U0", "--inter-hunk-context=0", "-M", "-l0"),
    *("--submodule=short", "--ignore-submodules=none", "--no-relative", "--text"),
    *("--no-ext-diff", "--no-textconv", "--no-color"),
)
# Git compares each removed file with each new one: 3000 files that were moved and changed
# took 22 seconds, and twice as many take four times as long.
_LIMIT_S: Final = 600.0
_MOVE_FIRST: Final = (
    "when the push moves thousands of files, push the commit that moves them first, and "
    "the changes in them after it"
)
_OPTIONS_OF_DIFF: Final = "GIT_DIFF_OPTS"  # it would win over `-U0`
_INDEX: Final = "GIT_INDEX_FILE"
# In a patch every other line begins with the sign of a line of a file.
_HEAD: Final = re.compile(
    rb"^(?:(diff --git )|@@ -\S+ \+(\d+)(?:,(\d+))? @@)", re.MULTILINE
)
_LONE_RETURN: Final = re.compile(rb"\r(?!\n)")
_MOVED: Final = (b"R", b"C")  # their records have the old name before the new one
_OTHER_TYPE: Final = b"T"  # such as a link that is a file now
# An empty file as git names it, with SHA-1 and with SHA-256.
_EMPTY: Final = (
    b"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
    b"473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813",
)


class _Record(NamedTuple):
    """A file that differs.

    Attributes:
        name: Its path from the top of the repository.
        mode: What it is now; 0 when it is removed.
        parts: How many parts of the patch it has.
    """

    name: bytes
    mode: int
    parts: int


def added_lines(
    git: Git, push: Push, project: Path, index: Path
) -> Mapping[Path, Lines]:
    """Return the lines that a push brings to the C and C++ files of a project.

    Args:
        git: The questions to git.
        push: The commit, or the files on the disk, and with what they are compared.
        project: The folder of the project.
        index: A path in the temporary folder of the run, for a copy of the index: git
            writes into the one that it reads for the files on the disk.

    Returns:
        The lines of each file that has some, by its absolute path with links resolved.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Git does not say it, or a file on the disk cannot be looked at.
    """
    if not push.has_news:
        return {}
    project = real_path(project)
    found = dict[Path, Lines]()
    if push.bases:
        found |= _new_for_all(git, push, index)
    elif push.commit:
        found |= dict.fromkeys(_files_of(git, push.commit), ALL)
    if push.commit is None:
        files = would_add(git, project, project)
        if not push.bases:
            files |= git.tracked((project,))
        found |= dict.fromkeys(filter(_has_a_line, files), ALL)
    return {
        path: found[path]
        for path in sorted(found)
        if is_c_or_cpp(path) and path.is_relative_to(project)
    }


def has_lone_return(path: Path) -> bool:
    """Whether git and clang number the lines of a file on the disk in another way.

    That is so behind a carriage return without a line feed, which ends a line for clang.

    Raises:
        ToolError: The file cannot be read.
    """
    try:
        return _LONE_RETURN.search(path.read_bytes()) is not None
    except OSError as error:
        raise unreadable(error) from error


def _new_for_all(git: Git, push: Push, index: Path) -> dict[Path, Lines]:
    """Return the lines of files that git knows and that are new against every base."""
    variables: dict[str, str | None] = {_OPTIONS_OF_DIFF: None}
    if push.commit is None:
        _copy_index(git, index)
        variables[_INDEX] = str(index)
    commits = (push.commit,) if push.commit else ()
    first, *others = (
        _read(
            git.read(
                *_DIFF,
                base,
                *commits,
                variables=variables,
                limit=_LIMIT_S,
                helps=_MOVE_FIRST,
            )
        )
        for base in push.bases
    )
    return {
        git.root / os.fsdecode(name): Lines(frozenset(new))
        for name, numbers in first.items()
        if (new := numbers.intersection(*(other.get(name, ()) for other in others)))
    }


def _copy_index(git: Git, copy: Path) -> None:
    """Copy the index of the user with its time.

    By this time git knows which files can have changed since it has looked at them.
    Without an index there is no copy, which means the same to git.
    """
    name = git.read("rev-parse", "--git-path", "index").removesuffix(b"\n")
    index = git.project / os.fsdecode(name)
    if not index.exists():
        return
    try:
        shutil.copy2(index, copy)
    except OSError as error:
        raise ToolError(
            f"cannot copy {shown(index)}: {error.strerror}; allow reading it, or make "
            "room in the temporary folder"
        ) from error


def _read(answer: bytes) -> dict[bytes, set[int]]:
    """Return the numbers of the added lines for each regular file in an answer.

    The files have their names from the records: in the patch some have quotes. The parts
    of the patch have the order of the records.

    Raises:
        ToolError: The numbers of both do not fit.
    """
    # No name and nothing else in the records is empty, so this is their end.
    text, _, patch = answer.partition(b"\0\0")
    records = list(_records(text))
    parts = _numbers(patch)
    expected = sum(record.parts for record in records)
    if len(parts) != expected:
        raise ToolError(
            f"git shows {len(parts)} differences, but names files for {expected}, so "
            "nobody can tell which lines are new; report this with your version of git"
        )
    found, rest = dict[bytes, set[int]](), iter(parts)
    for record in records:
        added = set[int]().union(*islice(rest, record.parts))
        if stat.S_ISREG(record.mode):
            found[record.name] = added
    return found


def _records(text: bytes) -> Iterator[_Record]:
    """Yield the records at the beginning of an answer."""
    fields = iter(text.split(b"\0") if text else ())
    for about in fields:
        _, mode, _, _, status = about.split()
        name = next(fields)
        if status.startswith(_MOVED):
            name = next(fields)
        # Git shows a file of another type as one that is removed and one that is new.
        yield _Record(name, int(mode, 8), 2 if status == _OTHER_TYPE else 1)


def _numbers(patch: bytes) -> list[set[int]]:
    """Return the numbers of the added lines in each part of a patch."""
    parts = list[set[int]]()
    for begins, line, count in _HEAD.findall(patch):
        if begins:
            parts.append(set())
        else:
            parts[-1].update(range(int(line), int(line) + int(count or 1)))
    return parts


def _files_of(git: Git, commit: str) -> Iterator[Path]:
    """Yield the regular files of a commit that have a line."""
    answer = git.read("ls-tree", "-r", "-z", "--full-tree", commit)
    for entry in answer.split(b"\0")[:-1]:
        about, _, name = entry.partition(b"\t")
        mode, _, content = about.split()
        if stat.S_ISREG(int(mode, 8)) and content not in _EMPTY:
            yield git.root / os.fsdecode(name)


def _has_a_line(path: Path) -> bool:
    """Whether a name of git is that of a regular file on the disk, which is not empty.

    What is behind a link is none: git still names the files of a folder that is one now.
    """
    try:
        status = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as error:
        raise unreadable(error) from error
    is_full = stat.S_ISREG(status.st_mode) and status.st_size > 0
    return is_full and real_path(path) == path

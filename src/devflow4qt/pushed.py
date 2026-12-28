"""What a push brings: its commit, and the commits with which it is compared."""

import os
from dataclasses import dataclass
from typing import Final, NamedTuple

from devflow4qt.output import ToolError, shown
from devflow4qt.sources import Git

WORK_TREE: Final = "what is on the disk"
# The variables with which prek and pre-commit tell their hooks of a push. The commit from
# which it begins is not among them: after a forced push each of the two names another one,
# and for a new branch it can be much older than what the remotes have.
_COMMIT: Final = "PRE_COMMIT_TO_REF"
_BRANCH: Final = "PRE_COMMIT_LOCAL_BRANCH"
_REMOTE: Final = "PRE_COMMIT_REMOTE_NAME"
_REMOTE_BRANCH: Final = "PRE_COMMIT_REMOTE_BRANCH"
BRANCHES: Final = "refs/heads/"  # what the full name of a branch begins with
_SHORT: Final = 10  # digits of a commit in a message


@dataclass(frozen=True)
class Push:
    """What is looked at: a pushed commit, or the files on the disk.

    Attributes:
        commit: The full name of the pushed commit; None for a start by hand.
        name: How a message names it: the branch, the first digits of the commit when no
            branch is known, or `WORK_TREE`.
        bases: The commits to compare with. A line is new when it is new against each of
            them; without one all lines are.
        has_news: False for a push whose commit a remote has: then no line is new.
        is_shallow_end: Whether there is nothing to compare with because the clone is a
            shallow one, so that also old lines count.
    """

    commit: str | None
    name: str
    bases: tuple[str, ...]
    has_news: bool
    is_shallow_end: bool

    @property
    def is_branch(self) -> bool:
        """Whether `name` is that of a branch."""
        return self.commit is not None and self.name != self.commit[:_SHORT]


class _Below(NamedTuple):
    """What is known below the new commits, with the names of `Push`."""

    bases: tuple[str, ...] = ()
    has_news: bool = True
    is_shallow_end: bool = False


def find_push(git: Git) -> Push:
    """Return what prek or pre-commit has told of a push, or else a start by hand.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: A push is named, but no commit of this clone; or git has failed.
    """
    names = (_COMMIT, _BRANCH, _REMOTE, _REMOTE_BRANCH)
    told = {name: value for name in names if (value := os.environ.get(name))}
    return _named_push(git, told) if told else _start_by_hand(git)


def _named_push(git: Git, told: dict[str, str]) -> Push:
    """Return the push of which a runner has told with these variables."""
    branch = told.get(_BRANCH, "")
    pushed = told.get(_COMMIT, branch)  # pre-commit names no commit in a first push
    if not pushed:
        raise ToolError(
            f"{next(iter(told))} says that the hook runs for a push, but the runner names "
            "neither its commit nor its branch; update prek or pre-commit, or unset this "
            "variable to look at the files on the disk"
        )
    commit = git.commit(pushed)
    if commit is None:
        raise ToolError(
            f"the runner of the hook says that the push is for {shown(pushed)}, but this "
            "clone has no such commit; push a commit that is there"
        )
    is_branch = branch.startswith(BRANCHES)
    name = branch.removeprefix(BRANCHES) if is_branch else commit[:_SHORT]
    old_tip, remote_branch = None, told.get(_REMOTE_BRANCH, "")
    if remote_branch.startswith(BRANCHES):
        known_as = remote_branch.removeprefix(BRANCHES)
        old_tip = f"refs/remotes/{told.get(_REMOTE)}/{known_as}"
    below = _below_the_news(git, commit, old_tip)
    return Push(
        commit,
        name,
        below.bases,
        has_news=below.has_news,
        is_shallow_end=below.is_shallow_end,
    )


def _start_by_hand(git: Git) -> Push:
    """Return what is compared with the files on the disk."""
    head = git.commit("HEAD")
    if head is None:  # a new repository
        return Push(None, WORK_TREE, (), has_news=True, is_shallow_end=False)
    below = _below_the_news(git, head, "@{push}")
    return Push(
        None,
        WORK_TREE,
        below.bases if below.has_news else (head,),
        has_news=True,
        is_shallow_end=below.is_shallow_end,
    )


def _below_the_news(git: Git, commit: str, old_tip: str | None) -> _Below:
    """Return what the remotes have below a commit, as far as the clone knows them.

    Args:
        git: The questions to git.
        commit: The full name of the commit.
        old_tip: A name of the commit that the remote has for the same branch; None or a
            name that leads to nothing when nobody knows it.
    """
    question = ("rev-list", "--boundary", commit, "--not", "--remotes")
    found = os.fsdecode(git.read(*question)).split()
    bases = [name[1:] for name in found if name.startswith("-")]
    if len(bases) == len(found):  # a remote has the commit itself
        return _Below(has_news=False)
    if len(bases) > 1:
        # One below another comes from a branch that has merged `main`. With it a line
        # that `main` has corrected, and the merge brings back, would not be new.
        bases = os.fsdecode(git.read("merge-base", "--independent", *bases)).split()
    old = old_tip and git.commit(old_tip)
    # One that is below the commit is no rewritten branch, and it is among the others or
    # below them.
    if old and git.find("merge-base", "--is-ancestor", old, commit) is None:
        bases.append(old)
    is_shallow = not bases and (
        git.read("rev-parse", "--is-shallow-repository").strip() == b"true"
    )
    return _Below(tuple(bases), is_shallow_end=is_shallow)

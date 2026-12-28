"""Clones with remotes for the tests of the hook for a push, and what a runner tells."""

import os
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from tests.samples_format import write

MAIN: Final = "main"
FEAT: Final = "feat"
ORIGIN: Final = "origin"
A: Final = "src/a.cpp"  # it has 30 lines
B: Final = "src/b.cpp"  # it has 10 lines
HOOK: Final = ("hook", "pre-push")
# The end of a last line that is about a push of `FEAT`.
ONLY_FEAT: Final = (
    "; this is only about feat, because prek and pre-commit name one branch of a push"
)


def text(count: int, changed: Mapping[int, str] = {}) -> str:
    """Return lines that all differ, some of them with another content."""
    return "".join(f"{changed.get(n, f'line {n}')}\n" for n in range(1, count + 1))


def complaint(folder: Path, *arguments: str) -> str:
    """Return what git says when it fails, whatever the words of its version are."""
    answer = subprocess.run(
        ["git", *arguments],
        cwd=folder,
        env={**os.environ, "LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert answer.returncode != 0
    return answer.stderr


@dataclass(frozen=True)
class Repository:
    """A repository of git below the folder of pytest."""

    folder: Path

    def git(self, *arguments: str) -> str:
        """Run git without the settings of the user, and return what it prints.

        It gets no variable of a hook: with one, a test would change the repository of the
        developer whose push runs the tests.
        """
        env = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith("GIT_")
        }
        settings = {
            "user.name": "test",
            "user.email": "test@example.com",
            # A newer git tidies up in the background, and writes into the repository.
            "maintenance.auto": "false",
            "gc.auto": "0",
            "protocol.file.allow": "always",
        }
        options = [
            word
            for name, value in settings.items()
            for word in ("-c", f"{name}={value}")
        ]
        return subprocess.run(
            ["git", *options, *arguments],
            cwd=self.folder,
            env={**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def commit(self, files: Mapping[str, str | bytes] = {}) -> str:
        """Write files, commit all that has changed, and return the name of the commit."""
        write(self.folder, files)
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "--message", "change")
        return self.git("rev-parse", "HEAD")

    def change(self, name: str, *numbers: int, to: str = "new") -> None:
        """Give lines of a file another content, which names the line."""
        path = self.folder / name
        lines = path.read_text(encoding="utf-8").splitlines()
        for number in numbers:
            lines[number - 1] = f"{to} {number}"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def commit_lines(self, name: str, *numbers: int, to: str = "new") -> str:
        """Change lines of a file in a commit of their own, and return its name."""
        self.change(name, *numbers, to=to)
        return self.commit()

    def push(self, branch: str, *options: str, remote: str = ORIGIN) -> None:
        """Push a branch, which knows from then on where it was pushed."""
        self.git("push", "--quiet", "--set-upstream", *options, remote, branch)

    def add_remote(self, name: str = ORIGIN) -> Path:
        """Make an empty repository beside this one, and return its folder."""
        folder = self.folder.with_name(f"{self.folder.name}-{name}.git")
        self.git("init", "--quiet", "--bare", "--initial-branch", MAIN, str(folder))
        self.git("remote", "add", name, str(folder))
        return folder


def repository(folder: Path, files: Mapping[str, str | bytes] = {}) -> Repository:
    """Make a repository with these files in its first commit, on `main`."""
    folder.mkdir(parents=True)
    made = Repository(folder)
    made.git("init", "--quiet", "--initial-branch", MAIN)
    made.commit(files)
    return made


def clone(folder: Path, files: Mapping[str, str | bytes] = {}) -> Repository:
    """Make a repository whose `main` was pushed to `origin`.

    Without files it has `A` and `B`.
    """
    made = repository(folder, files or {A: text(30), B: text(10)})
    made.add_remote()
    made.push(MAIN)
    return made


def told(
    commit: str = "",
    branch: str = f"refs/heads/{FEAT}",
    *,
    remote: str = ORIGIN,
    remote_branch: str | None = None,
) -> dict[str, str]:
    """Return the variables with which prek and pre-commit tell of a push.

    `PRE_COMMIT_FROM_REF`, which does not count, names a commit that is not there.

    Args:
        commit: The pushed commit; empty when the runner names none.
        branch: The local name of what is pushed, as git names it.
        remote: The name of the remote, or its address.
        remote_branch: The name there; None for the same as the local one.
    """
    variables = {
        "PRE_COMMIT_FROM_REF": "1" * 40,
        "PRE_COMMIT_TO_REF": commit,
        "PRE_COMMIT_LOCAL_BRANCH": branch,
        "PRE_COMMIT_REMOTE_NAME": remote,
        "PRE_COMMIT_REMOTE_BRANCH": branch if remote_branch is None else remote_branch,
    }
    return {name: value for name, value in variables.items() if value}


def said(status: int, last: str) -> tuple[int, str]:
    """Return the end of a run as `end()` returns it."""
    return status, f"devflow4qt: {last}"


def forget_runner(patch: pytest.MonkeyPatch) -> None:
    """Remove what a runner has told: these tests can run in a hook of this project."""
    for name in list(os.environ):
        if name.startswith("PRE_COMMIT"):
            patch.delenv(name)


def tell(patch: pytest.MonkeyPatch, variables: Mapping[str, str]) -> None:
    """Set the variables of a runner, and only these."""
    forget_runner(patch)
    for name, value in variables.items():
        patch.setenv(name, value)


class History(NamedTuple):
    """What a push of `feat`, which is checked out, brings.

    Attributes:
        bases: The commits to compare with.
        lines: The numbers of the lines that count, for each file.
    """

    bases: set[str]
    lines: dict[str, set[int]]


def _new_branch(repo: Repository) -> History:
    main = repo.git("rev-parse", MAIN)
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit_lines(A, 5)
    return History({main}, {A: {5}})


def _known_branch(repo: Repository) -> History:
    _new_branch(repo)
    repo.push(FEAT)
    old = repo.git("rev-parse", FEAT)
    repo.commit_lines(A, 8)
    return History({old}, {A: {8}})


def _branch_on_a_pushed_one(repo: Repository) -> History:
    repo.git("switch", "--quiet", "--create", "below")
    below = repo.commit_lines(A, 5)
    repo.push("below")
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit_lines(A, 8)
    return History({below}, {A: {8}})


def _merge_of_a_pushed_main(repo: Repository) -> History:
    _new_branch(repo)
    repo.push(FEAT)
    old = repo.git("rev-parse", FEAT)
    repo.git("switch", "--quiet", MAIN)
    repo.change(A, 20)
    main = repo.commit_lines(B, 3)
    repo.push(MAIN)
    repo.git("switch", "--quiet", FEAT)
    repo.commit_lines(A, 10)
    repo.git("merge", "--quiet", "--no-edit", MAIN)
    return History({main, old}, {A: {10}})


def _merge_with_a_conflict(repo: Repository) -> History:
    _new_branch(repo)
    repo.push(FEAT)
    old = repo.git("rev-parse", FEAT)
    repo.git("switch", "--quiet", MAIN)
    main = repo.commit_lines(A, 5, 25, to="main")
    repo.push(MAIN)
    repo.git("switch", "--quiet", FEAT)
    with pytest.raises(subprocess.CalledProcessError):
        repo.git("merge", "--quiet", "--no-edit", MAIN)
    repo.commit({A: text(30, {5: "solved", 25: "main 25"})})
    return History({main, old}, {A: {5}})


def _error_that_a_merge_brings_back(repo: Repository) -> History:
    """Main has corrected line 5 since, and the merge keeps it as it was."""
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit_lines(A, 10)
    repo.git("switch", "--quiet", MAIN)
    main = repo.commit_lines(A, 5, to="corrected")
    repo.push(MAIN)
    repo.git("switch", "--quiet", FEAT)
    repo.git("merge", "--quiet", "--no-commit", "--no-ff", MAIN)
    repo.commit({A: text(30, {10: "new 10"})})
    return History({main}, {A: {5, 10}})


def _error_that_a_pushed_branch_has(repo: Repository) -> History:
    """The same merge, but the branch with the old line 5 was pushed before."""
    repo.git("switch", "--quiet", "--create", FEAT)
    old = repo.commit_lines(A, 10)
    repo.push(FEAT)
    repo.git("switch", "--quiet", MAIN)
    main = repo.commit_lines(A, 5, to="corrected")
    repo.push(MAIN)
    repo.git("switch", "--quiet", FEAT)
    repo.git("merge", "--quiet", "--no-commit", "--no-ff", MAIN)
    repo.commit({A: text(30, {10: "new 10", 20: "new 20"})})
    return History({main, old}, {A: {20}})


def _error_that_comes_back(repo: Repository) -> History:
    main = repo.commit_lines(A, 5, to="corrected")
    repo.push(MAIN)
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.git("revert", "--no-edit", main)
    return History({main}, {A: {5}})


def _rebased_branch(repo: Repository) -> History:
    _new_branch(repo)
    repo.push(FEAT)
    old = repo.git("rev-parse", FEAT)
    repo.git("switch", "--quiet", MAIN)
    main = repo.commit_lines(A, 20)
    repo.push(MAIN)
    repo.git("switch", "--quiet", FEAT)
    repo.git("rebase", "--quiet", MAIN)
    repo.commit_lines(A, 10)
    return History({main, old}, {A: {10}})


def _amended_commit(repo: Repository) -> History:
    """What the pushed commit has changed in line 6 is taken back."""
    main = repo.git("rev-parse", MAIN)
    repo.git("switch", "--quiet", "--create", FEAT)
    old = repo.commit_lines(A, 5, 6)
    repo.push(FEAT)
    repo.git("reset", "--quiet", "--soft", MAIN)
    repo.commit({A: text(30, {5: "new 5", 8: "new 8"})})
    return History({main, old}, {A: {8}})


def _change_that_the_push_takes_back(repo: Repository) -> History:
    main = repo.git("rev-parse", MAIN)
    repo.git("switch", "--quiet", "--create", FEAT)
    repo.commit_lines(A, 8)
    repo.commit_lines(B, 2)
    repo.commit({B: text(10)})
    return History({main}, {A: {8}})


def _merge_of_a_main_that_is_not_pushed(repo: Repository) -> History:
    bases, _ = _new_branch(repo)
    repo.git("switch", "--quiet", MAIN)
    repo.commit_lines(A, 20)
    repo.git("switch", "--quiet", FEAT)
    repo.git("merge", "--quiet", "--no-edit", MAIN)
    return History(bases, {A: {5, 20}})


# Each makes its commits in a `clone()`, and leaves `feat` to be pushed.
HISTORIES: Final[Mapping[str, Callable[[Repository], History]]] = {
    "new branch": _new_branch,
    "known branch": _known_branch,
    "branch on a pushed one": _branch_on_a_pushed_one,
    "merge of a pushed main": _merge_of_a_pushed_main,
    "merge with a conflict": _merge_with_a_conflict,
    "error that a merge brings back": _error_that_a_merge_brings_back,
    "error that a pushed branch has": _error_that_a_pushed_branch_has,
    "error that comes back": _error_that_comes_back,
    "rebased branch": _rebased_branch,
    "amended commit": _amended_commit,
    "change that the push takes back": _change_that_the_push_takes_back,
    "merge of a main that is not pushed": _merge_of_a_main_that_is_not_pushed,
}

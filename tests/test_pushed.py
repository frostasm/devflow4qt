"""Which commit a push brings, and with which commits it is compared."""

from pathlib import Path
from typing import Final

import pytest

from devflow4qt.output import Output, Status, ToolError
from devflow4qt.pushed import Push, find_push
from devflow4qt.sources import git_of
from tests.samples_push import (
    FEAT,
    HISTORIES,
    MAIN,
    A,
    Repository,
    clone,
    complaint,
    forget_runner,
    repository,
    tell,
    told,
)

pytestmark = pytest.mark.usefixtures("home")

WORK_TREE: Final = "what is on the disk"
NOT_THERE: Final = "2" * 40


@pytest.fixture(autouse=True)
def _no_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    forget_runner(monkeypatch)


@pytest.fixture
def repo(tmp_path: Path) -> Repository:
    """A clone whose `main` was pushed to `origin`."""
    return clone(tmp_path / "demo")


def push_of(repo: Repository) -> Push:
    return find_push(git_of(repo.folder, Output()))


def failure(repo: Repository) -> tuple[Status, str]:
    with pytest.raises(ToolError) as error:
        push_of(repo)
    return error.value.status, str(error.value)


# --- A push that a runner names


@pytest.mark.parametrize("name", HISTORIES)
def test_the_commits_to_compare_with(
    name: str, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    bases = HISTORIES[name](repo).bases
    commit = repo.git("rev-parse", FEAT)
    tell(monkeypatch, told(commit))
    push = push_of(repo)
    assert push == Push(commit, FEAT, push.bases, has_news=True, is_shallow_end=False)
    assert (set(push.bases), len(push.bases)) == (bases, len(bases))


@pytest.mark.parametrize("name", HISTORIES)
def test_the_same_by_hand(name: str, repo: Repository) -> None:
    """They are those of a push of `HEAD`, and `@{push}` is the old tip."""
    bases = HISTORIES[name](repo).bases
    push = push_of(repo)
    assert push == Push(
        None, WORK_TREE, push.bases, has_news=True, is_shallow_end=False
    )
    assert (set(push.bases), len(push.bases)) == (bases, len(bases))


def test_a_commit_that_a_remote_has(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whichever remote it is, and also when a later commit is there."""
    commit = repo.git("rev-parse", MAIN)
    repo.commit_lines(A, 5)
    repo.push(MAIN)
    tell(monkeypatch, told(commit, f"refs/heads/{FEAT}", remote="fork"))
    assert push_of(repo) == Push(commit, FEAT, (), has_news=False, is_shallow_end=False)


@pytest.mark.parametrize("remote", ["fork", "https://example.com/demo.git"])
def test_a_remote_from_which_nothing_is_there(
    remote: str, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new fork, or the address of one, is no reason to look at a whole project."""
    repo.add_remote("fork")
    main = repo.git("rev-parse", MAIN)
    commit = repo.commit_lines(A, 5)
    tell(monkeypatch, told(commit, remote=remote))
    assert push_of(repo).bases == (main,)


def test_a_first_push(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = repository(tmp_path / "demo", {A: "int a;\n"})
    repo.add_remote()
    commit = repo.git("rev-parse", MAIN)
    tell(monkeypatch, told(commit, f"refs/heads/{MAIN}"))
    assert push_of(repo) == Push(commit, MAIN, (), has_news=True, is_shallow_end=False)


def test_a_rewritten_branch_without_a_common_commit(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old tip is then the only commit to compare with."""
    old = repo.git("rev-parse", MAIN)
    repo.git("switch", "--quiet", "--orphan", FEAT)
    commit = repo.commit({A: "int a;\n"})
    tell(monkeypatch, told(commit, remote_branch=f"refs/heads/{MAIN}"))
    assert push_of(repo).bases == (old,)


@pytest.mark.parametrize("remote_branch", ["refs/heads/other", "refs/tags/main", MAIN])
def test_an_old_tip_that_the_clone_does_not_know(
    remote_branch: str, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tag of the remote is no branch of it, and the runners name a branch in full."""
    repo.commit_lines(A, 5)
    repo.push(MAIN)
    repo.git("switch", "--quiet", "--create", FEAT, "HEAD~1")
    base = repo.git("rev-parse", "HEAD")
    commit = repo.commit_lines(A, 8)
    tell(monkeypatch, told(commit, remote_branch=remote_branch))
    assert push_of(repo).bases == (base,)


def test_a_shallow_clone(
    repo: Repository, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last commit of `main` is there, and that is enough to compare with."""
    main = repo.commit_lines(A, 5)
    repo.push(MAIN)
    source = f"file://{tmp_path}/demo-origin.git"
    repo.git("clone", "--quiet", "--depth=1", f"--branch={MAIN}", source, "../shallow")
    shallow = Repository(tmp_path / "shallow")
    shallow.commit_lines(A, 8)
    commit = shallow.commit_lines(A, 9)
    tell(monkeypatch, told(commit))
    assert push_of(shallow) == Push(
        commit, FEAT, (main,), has_news=True, is_shallow_end=False
    )
    # Without the names of the remote nobody knows where the new commits begin.
    shallow.git("remote", "remove", "origin")
    end = Push(commit, FEAT, (), has_news=True, is_shallow_end=True)
    assert push_of(shallow) == end
    forget_runner(monkeypatch)
    assert push_of(shallow) == Push(
        None, WORK_TREE, (), has_news=True, is_shallow_end=True
    )


# --- The names of a runner


def test_only_the_name_of_a_branch(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another branch is checked out, and its commit does not count."""
    repo.git("switch", "--quiet", "--create", FEAT)
    commit = repo.commit_lines(A, 5)
    repo.git("switch", "--quiet", MAIN)
    tell(monkeypatch, {"PRE_COMMIT_LOCAL_BRANCH": f"refs/heads/{FEAT}"})
    push = push_of(repo)
    assert (push.commit, push.name) == (commit, FEAT)


def test_the_named_commit_wins(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The branch can have gone on since git has started the hook."""
    repo.git("switch", "--quiet", "--create", FEAT)
    commit = repo.commit_lines(A, 5)
    repo.commit_lines(A, 6)
    tell(monkeypatch, told(commit))
    push = push_of(repo)
    assert (push.commit, push.name) == (commit, FEAT)


@pytest.mark.parametrize("option", ["--annotate", "--no-annotate"])
def test_a_tag(option: str, repo: Repository, monkeypatch: pytest.MonkeyPatch) -> None:
    """The commit counts, also when the runner names the object of the tag."""
    main = repo.git("rev-parse", MAIN)
    commit = repo.commit_lines(A, 5)
    message = ("--message=1",) if option == "--annotate" else ()
    repo.git("tag", option, *message, "v1")
    tell(monkeypatch, told(repo.git("rev-parse", "v1"), "refs/tags/v1"))
    push = push_of(repo)
    assert push == Push(commit, push.name, (main,), has_news=True, is_shallow_end=False)
    assert commit.startswith(push.name)
    assert 7 <= len(push.name) <= 12


def test_a_push_of_head(repo: Repository, monkeypatch: pytest.MonkeyPatch) -> None:
    """For `git push origin HEAD` git names no branch."""
    commit = repo.commit_lines(A, 5)
    tell(monkeypatch, told(commit, "HEAD", remote_branch=f"refs/heads/{MAIN}"))
    push = push_of(repo)
    assert push.commit == commit
    assert commit.startswith(push.name)


def test_a_branch_with_slashes(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also one that begins like the name of all branches, and one that looks like a tag."""
    for name in ("fix/a/1", "refs/heads/x", "refs/tags/x"):
        repo.git("branch", name)
        tell(monkeypatch, told("", f"refs/heads/{name}"))
        assert push_of(repo).name == name


def test_a_commit_that_is_not_there(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commit that is checked out is not looked at in its place."""
    tell(monkeypatch, told(NOT_THERE))
    assert failure(repo) == (
        Status.FAILED,
        f"the runner of the hook says that the push is for {NOT_THERE}, but this clone has no "
        "such commit; push a commit that is there",
    )
    tell(monkeypatch, told("", "refs/heads/none"))
    assert failure(repo) == (
        Status.FAILED,
        "the runner of the hook says that the push is for refs/heads/none, but this clone has "
        "no such commit; push a commit that is there",
    )


def test_a_tag_that_leads_to_no_commit(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.git("tag", "file", f"HEAD:{A}")
    blob = repo.git("rev-parse", "file")
    tell(monkeypatch, told(blob, "refs/tags/file"))
    status, message = failure(repo)
    assert status == Status.FAILED
    assert f"the push is for {blob}, but this clone has no such commit" in message


@pytest.mark.parametrize(
    "variable", ["PRE_COMMIT_REMOTE_NAME", "PRE_COMMIT_REMOTE_BRANCH"]
)
def test_a_push_without_a_commit(
    variable: str, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    tell(monkeypatch, {variable: "x"})
    assert failure(repo) == (
        Status.FAILED,
        f"{variable} says that the hook runs for a push, but the runner names neither "
        "its commit nor its branch; update prek or pre-commit, or unset this variable "
        "to look at the files on the disk",
    )


# --- By hand


def test_by_hand_without_a_new_commit(repo: Repository) -> None:
    head = repo.git("rev-parse", "HEAD")
    assert push_of(repo) == Push(
        None, WORK_TREE, (head,), has_news=True, is_shallow_end=False
    )


def test_by_hand_through_a_runner(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It sets variables too, but none that names a push; an empty one names nothing."""
    variables = {"PRE_COMMIT": "1", "PRE_COMMIT_FROM_REF": NOT_THERE}
    tell(monkeypatch, {**variables, "PRE_COMMIT_TO_REF": ""})
    assert push_of(repo).name == WORK_TREE


def test_by_hand_with_a_detached_head(repo: Repository) -> None:
    head = repo.git("rev-parse", "HEAD")
    repo.git("switch", "--quiet", "--detach")
    assert push_of(repo).bases == (head,)
    repo.commit_lines(A, 5)
    assert push_of(repo).bases == (head,)


def test_by_hand_without_the_place_of_a_push(repo: Repository) -> None:
    """Git does not know where this branch was pushed, so its old tip does not count."""
    bases = HISTORIES["amended commit"](repo).bases
    old = repo.git("rev-parse", f"origin/{FEAT}")
    repo.git("branch", "--unset-upstream")
    assert push_of(repo).bases == tuple(bases - {old})


def test_by_hand_without_a_remote(tmp_path: Path) -> None:
    repo = repository(tmp_path / "demo", {A: "int a;\n"})
    assert push_of(repo) == Push(
        None, WORK_TREE, (), has_news=True, is_shallow_end=False
    )


def test_by_hand_without_a_commit(tmp_path: Path) -> None:
    (tmp_path / "demo").mkdir()
    repo = Repository(tmp_path / "demo")
    repo.git("init", "--quiet")
    assert push_of(repo) == Push(
        None, WORK_TREE, (), has_news=True, is_shallow_end=False
    )


# --- Git


@pytest.mark.parametrize("variables", [told("HEAD"), {}], ids=["push", "by hand"])
def test_a_repository_that_git_refuses(
    variables: dict[str, str],
    repo: Repository,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """As for one of another user the message of git is shown."""
    tell(monkeypatch, variables)
    (repo.folder / ".git/HEAD").write_text("nothing\n", encoding="utf-8")
    assert failure(repo) == (
        Status.FAILED,
        f"git cannot read the repository of {repo.folder}; see its message above",
    )
    question = ("rev-parse", "--verify", "HEAD")
    assert complaint(repo.folder, *question) in capfd.readouterr().err

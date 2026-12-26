"""The commit hooks of this repository, tried in a temporary one."""

import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
CONFIG = ".pre-commit-config.yaml"
# `uv run --locked` in a hook needs the project; its environment is the one of this test run.
PROJECT_FILES = (CONFIG, "pyproject.toml", "uv.lock", "README.md", "LICENSE")
PREK = str(Path(sys.executable).parent / "prek")
MESSAGE = "chore: try the hooks"

# Built from parts, so that the hooks accept this file.
CYRILLIC = "\u0442\u0430\u043a"
HOME_PATH = "/ho" + "me/somebody/project"
KEY = "-----BEGIN RSA " + "PRIVATE KEY-----\n"
TOKEN = (
    "gh" + "p_" + hashlib.sha256(b"local synthetic scanner fixture").hexdigest()[:36]
)
CONFLICT = "<" * 7 + " HEAD\na\n" + "=" * 7 + "\nb\n" + ">" * 7 + " other\n"


def run(
    args: list[str], cwd: Path, *, skip: str = ""
) -> subprocess.CompletedProcess[str]:
    # Git sets variables such as GIT_INDEX_FILE for its hooks; the tests also run in one.
    env = {name: value for name, value in os.environ.items() if name[:4] != "GIT_"}
    env |= {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "UV_NO_SYNC": "1",
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        "SKIP": skip,
    }
    return subprocess.run(
        args, cwd=cwd, env=env, capture_output=True, text=True, check=False, timeout=60
    )


def git(repository: Path, *args: str, skip: str = "") -> str:
    result = run(["git", *args], repository, skip=skip)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return one repository for all tests, because a new one for each takes long."""
    path = tmp_path_factory.mktemp("hooks") / "project"
    path.mkdir()
    git(path, "init", "--quiet", "--initial-branch=main")
    git(path, "config", "user.name", "Test")
    git(path, "config", "user.email", "test@example.org")
    for name in PROJECT_FILES:
        shutil.copy(ROOT / name, path)
    git(path, "add", ".")
    git(path, "commit", "--quiet", "-m", MESSAGE)
    return path


@pytest.fixture
def repository(shared: Path) -> Iterator[Path]:
    yield shared
    git(shared, "reset", "--quiet", "--hard")


def hook(repository: Path, hook_id: str) -> subprocess.CompletedProcess[str]:
    return run([PREK, "run", hook_id], repository)


REFUSED = [
    ("never-commit-working-files", "CLAUDE.local.md", "x\n"),
    ("never-commit-working-files", ".agents-workdir/notes.md", "x\n"),
    ("no-local-paths", "a.md", f"See {HOME_PATH}.\n"),
    ("betterleaks", "a.py", f'token = "{TOKEN}"\n'),
    ("detect-private-key", "a.txt", KEY),
    ("no-cyrillic", "a.md", f"{CYRILLIC}\n"),
    ("no-cyrillic-names", f"{CYRILLIC}.md", "x\n"),
    ("check-merge-conflict", "a.md", CONFLICT),
    ("check-yaml", "a.yaml", "a: [\n"),
    ("check-toml", "a.toml", "a =\n"),
    ("check-json", "a.json", "{\n"),
    ("check-added-large-files", "a.txt", "word\n" * 120_000),
    ("end-of-file-fixer", "a.md", "x"),
    ("trailing-whitespace", "a.md", "x \n"),
    ("ruff-check", "a.py", "import os\n"),
    ("ruff-format", "a.py", "x  =  1\n"),
    ("typos", "a.md", "rec" + "ieve\n"),
]


@pytest.mark.parametrize(
    ("hook_id", "name", "text"),
    REFUSED,
    ids=[f"{case[0]}-{n}" for n, case in enumerate(REFUSED)],
)
def test_hook_refuses(repository: Path, hook_id: str, name: str, text: str) -> None:
    path = repository / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    git(repository, "add", "--force", name)
    result = hook(repository, hook_id)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Failed" in result.stdout


def test_secret_is_hidden_in_the_output(repository: Path) -> None:
    (repository / "a.py").write_text(f'token = "{TOKEN}"\n', encoding="utf-8")
    git(repository, "add", "a.py")
    result = hook(repository, "betterleaks")
    assert "a.py" in result.stdout
    assert TOKEN not in result.stdout + result.stderr


def test_example_of_a_home_folder_is_accepted(repository: Path) -> None:
    (repository / "a.md").write_text("Use /home/user/Qt.\n", encoding="utf-8")
    git(repository, "add", "a.md")
    assert hook(repository, "no-local-paths").returncode == 0


@pytest.mark.parametrize(
    ("message", "accepted"),
    [
        (MESSAGE, True),
        ("feat(cli)!: add a command\n\nWith a body.", True),
        ("Merge branch 'docs/foundations'", True),
        ('Revert "feat: add a command"', True),
        ("fixup! feat: add a command", True),
        ("Add a command", False),
        ("feature: add a command", False),
        ("feat:add a command", False),
        (f"docs: {CYRILLIC}", False),
        (f"docs: explain\n\nSee {HOME_PATH}.", False),
    ],
)
def test_message_of_a_commit(repository: Path, message: str, accepted: bool) -> None:
    path = repository / ".git" / "COMMIT_EDITMSG"
    path.write_text(message + "\n", encoding="utf-8")
    result = run(
        [PREK, "run", "--stage", "commit-msg", "--commit-msg-filename", str(path)],
        repository,
    )
    assert (result.returncode == 0) is accepted, result.stdout + result.stderr


def test_installed_hooks_run_in_git(repository: Path) -> None:
    (repository / "a.py").write_text('"""A module."""\n', encoding="utf-8")
    git(repository, "add", "a.py")
    assert run([PREK, "install"], repository).returncode == 0
    refused = run(["git", "commit", "-m", "No type"], repository)
    assert refused.returncode == 1
    assert "conventional commit message" in refused.stderr
    git(repository, "commit", "-m", MESSAGE)
    assert git(repository, "status", "--porcelain") == ""
    # Without `full-check`, which would start these tests again.
    git(repository.parent, "init", "--quiet", "--bare", "remote.git")
    remote = str(repository.parent / "remote.git")
    pushed = git(repository, "push", remote, "main", skip="full-check")
    assert "full check" in pushed

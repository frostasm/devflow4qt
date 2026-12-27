"""The hooks of this repository, tried in a temporary one."""

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.samples import CONFLICT, CYRILLIC, HOME, KEY, LARGE, TOKEN

ROOT = Path(__file__).parents[1]
# `uv run --locked` in a hook needs the project; its environment is the one of this test run.
PROJECT_FILES = (
    ".pre-commit-config.yaml",
    "LICENSE",
    "README.md",
    "pyproject.toml",
    "scripts/check_commit.py",
    "scripts/private_text.py",
    "uv.lock",
)
PREK = str(Path(sys.executable).parent / "prek")
MESSAGE = "chore: try the hooks"
# Stands in for the full check, which would start these tests again.
FULL_CHECK = "scripts/check.py"
# Variables of the caller that change what git or a hook does. Git sets some for its hooks, and
# the tests also run in one.
FOREIGN = (
    *("GIT_", "PREK_", "BETTERLEAKS_", "SKIP", "XDG_CONFIG_HOME"),
    # Coding agents set these, and then the hook asks for their trailer.
    *("CLAUDECODE", "CODEX_", "OPENCODE_", "ANTIGRAVITY_"),
)


def run(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(FOREIGN)}
    env |= {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "XDG_CONFIG_HOME": str(cwd / ".git"),
        "UV_NO_SYNC": "1",
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
    }
    return subprocess.run(
        args, cwd=cwd, env=env, capture_output=True, text=True, check=False, timeout=60
    )


def git(repository: Path, *args: str) -> str:
    result = run(["git", *args], repository)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr


def refused(repository: Path, *args: str) -> str:
    result = run(["git", *args], repository)
    assert result.returncode == 1, result.stdout + result.stderr
    return result.stdout + result.stderr


def stage(repository: Path, name: str, text: str) -> None:
    path = repository / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    git(repository, "add", "--force", name)


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return one repository for all tests, because a new one for each takes long."""
    path = tmp_path_factory.mktemp("hooks") / "project"
    (path / "scripts").mkdir(parents=True)
    git(path, "init", "--quiet", "--initial-branch=main")
    git(path, "config", "user.name", "Test")
    git(path, "config", "user.email", "test@example.org")
    for name in PROJECT_FILES:
        shutil.copy(ROOT / name, path / name)
    git(path, "add", ".")
    assert run([PREK, "install"], path).returncode == 0
    git(path, "commit", "-m", MESSAGE)
    return path


@pytest.fixture
def repository(shared: Path) -> Iterator[Path]:
    start = git(shared, "rev-parse", "HEAD").strip()
    yield shared
    git(shared, "switch", "--quiet", "--force", "main")
    git(shared, "reset", "--quiet", "--hard", start)


REFUSED = [
    ("never-commit-working-files", "CLAUDE.local.md", "x\n"),
    ("never-commit-working-files", ".agents-workdir/notes.md", "x\n"),
    ("never-commit-working-files", ".claude/settings.local.json", "{}\n"),
    ("english-names", f"{CYRILLIC}.md", "x\n"),
    ("text", "a.md", f"See {HOME}/somebody.\n"),
    ("text", "no-suffix", f"{CYRILLIC}\n"),
    ("secrets", "a.py", f'token = "{TOKEN}"\n'),
    ("secrets", "a.py", f'token = "{TOKEN}"  # gitleaks:allow\n'),
    ("detect-private-key", "a.txt", KEY),
    ("check-merge-conflict", "a.md", CONFLICT),
    ("check-yaml", "a.yaml", "a: [\n"),
    ("check-toml", "a.toml", "a =\n"),
    ("check-json", "a.json", "{\n"),
    ("check-added-large-files", "README.md", LARGE),
    ("end-of-file-fixer", "a.md", "x"),
    ("trailing-whitespace", "a.txt", "x \n"),
    ("ruff-check", "a.py", "import os\n"),
    ("ruff-format", "a.py", "x  =  1\n"),
    ("typos", "a.md", "rec" + "ieve\n"),
]


@pytest.mark.parametrize(
    ("hook_id", "name", "text"),
    REFUSED,
    ids=[f"{case[0]}-{number}" for number, case in enumerate(REFUSED)],
)
def test_hook_refuses(repository: Path, hook_id: str, name: str, text: str) -> None:
    stage(repository, name, text)
    result = run([PREK, "run", hook_id], repository)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Failed" in result.stdout
    assert f"hook id: {hook_id}" in result.stdout
    assert TOKEN not in result.stdout + result.stderr


def test_name_like_an_option(repository: Path) -> None:
    private_list = repository / ".git/info/private-denylist"
    private_list.write_text("boojum\n", encoding="utf-8")
    stage(repository, "a.md", f"boojum {CYRILLIC}\n")
    (repository / "-h").write_text("x\n", encoding="utf-8")
    git(repository, "add", "--", "-h")
    try:
        for hook_id in ("text", "private-text"):
            result = run([PREK, "run", hook_id], repository)
            assert result.returncode == 1, result.stdout + result.stderr
            assert "a.md:1: " in result.stdout
    finally:
        private_list.unlink()


def test_attributes_do_not_hide_a_secret(repository: Path) -> None:
    stage(repository, ".gitattributes", "a.py -diff\n")
    stage(repository, "a.py", f'\n\nboojum, token = "{TOKEN}"\n')
    result = run([PREK, "run", "secrets"], repository)
    assert result.returncode == 1
    # The place of the secret, but not the text around it.
    assert "a.py:3: secret (github-pat)" in result.stdout
    assert "boojum" not in result.stdout + result.stderr


def test_line_break_of_markdown_stays(repository: Path) -> None:
    stage(repository, "a.md", "one  \ntwo\n")
    assert run([PREK, "run", "trailing-whitespace"], repository).returncode == 0


def test_commit(repository: Path) -> None:
    stage(repository, "a.md", f"{HOME}/somebody\n")
    assert "hook id: text" in refused(repository, "commit", "-m", MESSAGE)
    stage(repository, "a.md", f"{HOME}/user\n")
    assert "hook id: message" in refused(repository, "commit", "-m", "No type")
    output = refused(repository, "commit", "-m", MESSAGE, "-m", "Generated-by: A B")
    assert "message: generated-by is not `<tool>" in output
    git(repository, "commit", "-m", MESSAGE)
    assert git(repository, "status", "--porcelain") == ""


def test_private_text(repository: Path) -> None:
    private_list = repository / ".git/info/private-denylist"
    private_list.write_text("boojum\n", encoding="utf-8")
    try:
        stage(repository, "a.md", "The Boojum.\n")
        output = refused(repository, "commit", "-m", MESSAGE)
        assert "hook id: private-text\n" in output
        assert "a.md:1: private text (repository list, line 1)" in output
        stage(repository, "a.md", "x\n")
        output = refused(repository, "commit", "-m", f"{MESSAGE} of a boojum")
        assert "hook id: private-text-message\n" in output
        assert "message:1: private text" in output
        # The editor shows the changes and the names of files.
        editor = f"sed -i '1s/^/{MESSAGE}/'"
        stage(repository, "a.md", "x\n")
        git(repository, "commit", "--no-verify", "-m", MESSAGE)
        stage(repository, "boojum.md", "boojum\n")
        git(repository, "commit", "--no-verify", "-m", MESSAGE)
        git(repository, "rm", "--quiet", "boojum.md")
        git(repository, "-c", f"core.editor={editor}", "commit", "--verbose")

        worktree = repository.parent / "worktree"
        git(repository, "worktree", "add", "--quiet", "--detach", str(worktree))
        stage(worktree, "boojum.md", "x\n")
        output = refused(worktree, "commit", "-m", MESSAGE)
        assert "***.md: private text in the name" in output
        git(repository, "worktree", "remove", "--force", str(worktree))
    finally:
        private_list.unlink()


def test_commit_with_an_editor_in_another_language(repository: Path) -> None:
    stage(repository, "a.md", "x\n")
    editor = f"printf '{MESSAGE}\\n\\n# {CYRILLIC}\\n' >"
    git(repository, "-c", f"core.editor={editor}", "commit")
    assert git(repository, "log", "-1", "--format=%B").strip() == MESSAGE


def test_merge_without_conflicts(repository: Path) -> None:
    git(repository, "switch", "--quiet", "--create", "other")
    stage(repository, "CLAUDE.local.md", "x\n")
    git(repository, "commit", "--no-verify", "-m", MESSAGE)
    git(repository, "switch", "--quiet", "main")
    output = refused(repository, "merge", "--no-ff", "other")
    assert "hook id: never-commit-working-files" in output
    git(repository, "merge", "--abort")


def test_push(repository: Path) -> None:
    remote = str(repository.parent / "remote.git")
    git(repository.parent, "init", "--quiet", "--bare", remote)
    stage(repository, FULL_CHECK, "raise SystemExit(1)\n")
    git(repository, "commit", "-m", MESSAGE)
    assert "hook id: full-check" in refused(repository, "push", remote, "main")
    # Passes only with the option, with which a check that has just passed counts.
    stub = 'import sys\n\nraise SystemExit(sys.argv[1:] != ["--unless-passed"])\n'
    stage(repository, FULL_CHECK, stub)
    git(repository, "commit", "-m", MESSAGE)
    assert "full check" in git(repository, "push", remote, "main")

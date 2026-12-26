"""The script that checks the files and the message of a commit."""

import runpy
from pathlib import Path

import pytest

from tests.samples import CYRILLIC, HOME, TOKEN

SCRIPT = runpy.run_path(str(Path(__file__).parents[1] / "scripts/check_commit.py"))
SCISSORS = SCRIPT["SCISSORS"]
GOOD = "feat: add a command"


def problems(text: str) -> list[str]:
    return list(SCRIPT["find_problems"]("a.md", text))


@pytest.mark.parametrize(
    "text",
    [
        f"{HOME}/somebody/project",
        f"{HOME}/user.name/project",
        f"{HOME}/user-name/project",
        f"{HOME}/user42",
        f"{HOME}/\u00c9lodie/project",
        f"file://{HOME}/somebody",
        f"-I{HOME}/somebody/include",
        f"/var{HOME}/somebody",
        "/mnt/c/Us" + "ers/somebody",
        "C:\\Us" + "ers\\somebody",
        "C:\\\\Us" + "ers\\\\somebody",
    ],
)
def test_path_of_a_home_folder_is_found(text: str) -> None:
    assert problems(f"first line\nSee {text}.") == [
        "a.md:2: path of a home folder; an example is /home/user/"
    ]


@pytest.mark.parametrize(
    "text",
    [
        f"{HOME}/user/Qt",
        f"Use {HOME}/user.",
        f"{HOME}/<name>/Qt",
        f"{HOME}/$USER/Qt",
        f"{HOME}/...",
        f"tests{HOME}/tst_config",
        f"https://www.example.org{HOME}/about",
    ],
)
def test_other_paths_are_accepted(text: str) -> None:
    assert problems(text) == []


@pytest.mark.parametrize("letter", [*CYRILLIC, "\u0491", "\u1d2b", "\u1d78", "\ufe2e"])
def test_cyrillic_text_is_found(letter: str) -> None:
    assert problems(f"a {letter}") == [
        "a.md:1: Cyrillic text; this repository is in English"
    ]


def test_other_alphabets_are_accepted() -> None:
    assert problems("\u00e9 \u03b1 \u4e2d \u2026") == []


@pytest.mark.parametrize(
    ("message", "accepted"),
    [
        (GOOD, True),
        ("feat(cli)!: add a command\n\nWith a body.", True),
        ("fix(setup_qt): \u201ccheck\u201d must fail", True),
        ("Merge branch 'docs/foundations'", True),
        ("Merge branches 'a' and 'b'", True),
        ('Revert "feat: add a command"', True),
        ("fixup! feat: add a command", True),
        ("Add a command", False),
        ("feature: add a command", False),
        ("feat:add a command", False),
        (f"docs: explain {CYRILLIC}", False),
        (f"docs: explain\n\nSee {HOME}/somebody.", False),
        (f"docs: explain\n\nUse {TOKEN} here.", False),
        (f"docs: explain\n\n# {CYRILLIC}", False),
    ],
    ids=range(14),
)
def test_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, message: str, *, accepted: bool
) -> None:
    monkeypatch.setenv("GIT_EDITOR", ":")
    path = tmp_path / "COMMIT_EDITMSG"
    path.write_text(message + "\n", encoding="utf-8")
    assert SCRIPT["main"](["message", str(path)]) == (0 if accepted else 1)


def test_comments_of_an_editor_do_not_count() -> None:
    text = f"\n{GOOD}\n\nBody.\n# {CYRILLIC}\n{SCISSORS}\n-{HOME}/somebody\n"
    assert SCRIPT["clean_message"](text, edited=True) == f"{GOOD}\n\nBody."
    assert CYRILLIC in SCRIPT["clean_message"](text, edited=False)


def test_a_link_is_checked_by_its_target(tmp_path: Path) -> None:
    link = tmp_path / "link"
    link.symlink_to(f"{HOME}/somebody/notes")
    assert SCRIPT["main"](["files", str(link)]) == 1


def test_the_text_of_a_problem_is_not_printed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "a.md"
    path.write_text(f"{HOME}/somebody\n", encoding="utf-8")
    assert SCRIPT["main"](["files", str(path)]) == 1
    assert "somebody" not in capsys.readouterr().out

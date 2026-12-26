"""The script that checks the files and the message of a commit."""

import runpy
from pathlib import Path

import pytest

from tests.samples import CYRILLIC, HOME, TOKEN

SCRIPT = runpy.run_path(str(Path(__file__).parents[1] / "scripts/check_commit.py"))
SCISSORS = SCRIPT["SCISSORS"]
GOOD = "feat: add a command"


@pytest.fixture(autouse=True)
def _a_person(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run each test as a person would, also when an agent has started it."""
    for name in SCRIPT["AGENT_VARIABLES"]:
        monkeypatch.delenv(name, raising=False)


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


def trailer_problems(message: str, *, by_agent: bool = False) -> list[str]:
    return list(SCRIPT["find_trailer_problems"](message, by_agent=by_agent))


@pytest.mark.parametrize(
    "trailers",
    [
        "",
        "Generated-by: claude-code:claude-opus-5-6:high",
        "Generated-by: claude-code:claude-opus-5-6",
        "Generated-by: codex",
        "Generated-by: a:b\nAI-reviewed-by: codex:gpt-6.3-astra:high\nAI-reviewed-by: b",
        "generated-by: opencode:vendor/model-1.5",
        "Reviewed-by: Some Body <some.body@example.org>",
        "Co-authored-by: Some Body <some.body@example.org>",
        "Signed-off-by: Some Body <some.body@example.org>",
        "Refs: #12",
    ],
)
def test_trailers_are_accepted(trailers: str) -> None:
    assert trailer_problems(f"{GOOD}\n\nWith a body.\n\n{trailers}".strip()) == []


@pytest.mark.parametrize(
    ("trailers", "problem"),
    [
        ("AI-review-by: codex", "message:5: unknown trailer"),
        ("Generated-by:", "message:5: not `<tool>[:<model>[:<effort>]]`"),
        ("Generated-by: Claude Opus", "message:5: not `<tool>[:<model>[:<effort>]]`"),
        ("AI-reviewed-by: a:b:c:d", "message:5: not `<tool>[:<model>[:<effort>]]`"),
        ("AI-reviewed-by: a::high", "message:5: not `<tool>[:<model>[:<effort>]]`"),
        ("Reviewed-by: codex:gpt", "message:5: not `<name> <email>`"),
        (
            "Co-Authored-By: Claude <noreply@anthropic.com>",
            "message:5: an AI agent stands in `Generated-by`",
        ),
        (
            "Generated-by: codex\n\nMore text.",
            "message:5: a trailer stands in the last paragraph",
        ),
    ],
)
def test_wrong_trailers_are_found(trailers: str, problem: str) -> None:
    found = trailer_problems(f"{GOOD}\n\nWith a body.\n\n{trailers}")
    assert len(found) == 1
    assert found[0].startswith(problem)
    assert "anthropic" not in found[0]


def test_an_agent_has_to_name_itself() -> None:
    assert trailer_problems(GOOD, by_agent=True) == [
        "message: a commit by an AI agent needs `Generated-by: <tool>[:<model>[:<effort>]]`"
    ]
    assert trailer_problems(f"{GOOD}\n\nGenerated-by: codex", by_agent=True) == []
    # Git joins it to another commit, whose message stays.
    assert trailer_problems(f"fixup! {GOOD}", by_agent=True) == []


@pytest.mark.parametrize("variable", ["CLAUDECODE", "CODEX_THREAD_ID"])
def test_an_agent_is_known_by_its_variable(
    variable: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "message"
    path.write_text(f"{GOOD}\n", encoding="utf-8")
    assert SCRIPT["main"](["message", str(path)]) == 0
    monkeypatch.setenv(variable, "1")
    assert SCRIPT["main"](["message", str(path)]) == 1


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

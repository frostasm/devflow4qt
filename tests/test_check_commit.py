"""The script that checks the files and the message of a commit."""

import runpy
import subprocess
from pathlib import Path

import pytest

from tests.samples import CYRILLIC, HOME, TOKEN
from tests.support import git

SCRIPT = runpy.run_path(str(Path(__file__).parents[1] / "scripts/check_commit.py"))
SCISSORS = SCRIPT["SCISSORS"]
GOOD = "feat: add a command"
# Written out, so that a wrong name in the script is noticed.
AGENT_VARIABLES = (
    "CLAUDECODE",
    "CODEX_THREAD_ID",
    "OPENCODE_SESSION_ID",
    "ANTIGRAVITY_CONVERSATION_ID",
)


@pytest.fixture(autouse=True)
def _a_person(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run each test as a person would, also when an agent has started it."""
    for name in AGENT_VARIABLES:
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


AGENT_NEEDS = (
    "message: a commit by an AI agent needs `Generated-by: <tool>[:<model>[:<effort>]]`"
    " in the last paragraph"
)
MISPLACED = "Git reads trailers only in the last paragraph"


@pytest.mark.parametrize(
    "trailers",
    [
        "",
        "Generated-by: claude-code:claude-opus-5-6:high",
        "Generated-by: claude-code:claude-opus-5-6[1m]:high",
        "Generated-by: claude-code:claude-opus-5-6",
        "Generated-by: codex",
        "Generated-by: a:b\nAI-reviewed-by: codex:gpt-6.3-astra:high\nAI-reviewed-by: b",
        "generated-by: opencode:vendor/model-1.5",
        "Reviewed-by: Some Body <some.body@example.org>",
        "Reviewed-by: Some Body <some.body@openai.com>",
        "Co-authored-by: Some Body <some.body@example.org>",
        "Signed-off-by: Some Body <some.body@anthropic.com>",
        "Refs: #12",
        f"Generated-by: codex\n(cherry picked from commit {'1' * 40})",
        "A line of a patch does not end the message.\n---\n\nGenerated-by: codex",
        # Ordinary text, also for Git.
        "The API reads this header.\nSort-by: date\nNewer entries come first.",
        "This paragraph explains that\nReviewed-by: is only for people.",
        "This is the header:\nGenerated-by: server\nIt is optional.\n\nMore text.",
    ],
)
def test_trailers_are_accepted(trailers: str) -> None:
    assert trailer_problems(f"{GOOD}\n\nWith a body.\n\n{trailers}".strip()) == []


@pytest.mark.parametrize(
    ("trailers", "problem"),
    [
        (
            "AI-review-by: boojum",
            "message: unknown trailer; known are generated-by, ai-reviewed-by, "
            "reviewed-by, co-authored-by, signed-off-by",
        ),
        (
            "Generated-by:",
            "message: generated-by is not `<tool>[:<model>[:<effort>]]`",
        ),
        (
            "Generated-by: The Boojum",
            "message: generated-by is not `<tool>[:<model>[:<effort>]]`",
        ),
        (
            "Generated-by: codex\n  boojum",
            "message: generated-by is not `<tool>[:<model>[:<effort>]]`",
        ),
        (
            "AI-reviewed-by: a:b:c:boojum",
            "message: ai-reviewed-by is not `<tool>[:<model>[:<effort>]]`",
        ),
        (
            "AI-reviewed-by: a::boojum",
            "message: ai-reviewed-by is not `<tool>[:<model>[:<effort>]]`",
        ),
        ("Reviewed-by: boojum", "message: reviewed-by is not `<name> <email>`"),
        ("Reviewed-by : boojum", "message: reviewed-by is not `<name> <email>`"),
        (
            "Reviewed-by: <boojum@example.org>",
            "message: reviewed-by is not `<name> <email>`",
        ),
        (
            "Reviewed-by: The Boojum <boojum>",
            "message: reviewed-by is not `<name> <email>`",
        ),
        (
            "Generated-by: Boojum <noreply@anthropic.com>",
            "message: generated-by is not `<tool>[:<model>[:<effort>]]`",
        ),
        (
            "Co-Authored-By: Boojum <noreply@anthropic.com>",
            "message: an AI agent stands in `Generated-by` or `AI-reviewed-by`",
        ),
        (
            "Co-Authored-By: Boojum <noreply@openai.com>",
            "message: an AI agent stands in `Generated-by` or `AI-reviewed-by`",
        ),
        ("Generated-by: boojum\n\nMore text.", f"message:5: {MISPLACED}"),
        ("Generated-by : boojum\n\nMore text.", f"message:5: {MISPLACED}"),
        ("AI-reviewed-by: boojum\n\nAI-reviewed-by: b", f"message:5: {MISPLACED}"),
        ("AI-reviewed-by: boojum\n\nGenerated-by: boojum", f"message:5: {MISPLACED}"),
        # Also when it is wrong, or the beginning of a later one.
        ("AI-reviewed-by: The Boojum\n\nGenerated-by: b", f"message:5: {MISPLACED}"),
        ("AI-review-by: boojum\n\nGenerated-by: b", f"message:5: {MISPLACED}"),
        ("AI-reviewed-by: b\n\nAI-reviewed-by: b:c", f"message:5: {MISPLACED}"),
        ("Refs: #1\nGenerated-by: boojum\n\nMore.", f"message:6: {MISPLACED}"),
    ],
)
def test_wrong_trailers_are_found(trailers: str, problem: str) -> None:
    # The whole text of the problem: nothing of the message may stand in it.
    assert trailer_problems(f"{GOOD}\n\nWith a body.\n\n{trailers}") == [problem]


def test_a_trailer_below_the_subject_is_none() -> None:
    assert trailer_problems(f"{GOOD}\nGenerated-by: codex", by_agent=True) == [
        f"message:2: {MISPLACED}",
        AGENT_NEEDS,
    ]


@pytest.mark.parametrize("variable", AGENT_VARIABLES)
def test_an_agent_is_known_by_its_variable(
    variable: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "message"
    path.write_text(f"{GOOD}\n", encoding="utf-8")
    assert SCRIPT["main"](["message", str(path)]) == 0
    monkeypatch.setenv(variable, "1")
    capsys.readouterr()
    assert SCRIPT["main"](["message", str(path)]) == 1
    assert capsys.readouterr().out == f"{AGENT_NEEDS}\n"
    path.write_text(f"{GOOD}\n\nGenerated-by: codex\n", encoding="utf-8")
    assert SCRIPT["main"](["message", str(path)]) == 0


@pytest.mark.parametrize(
    "message",
    [
        f"{GOOD}\n\nAI-reviewed-by: codex",
        f"{GOOD}\n\nGenerated-by: codex\nMore text.",
        f"{GOOD}\n\nMore text.\nGenerated-by: codex",
        f"{GOOD}\n\nRefs: #1\u2028Generated-by: codex",
        f"fixup! {GOOD}",
        f"squash! {GOOD}",
        f"amend! {GOOD}\n\n{GOOD}",
        "Merge branch 'docs/foundations'",
    ],
)
def test_every_commit_of_an_agent_names_it(
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "message"
    path.write_text(f"{message}\n", encoding="utf-8")
    assert SCRIPT["main"](["message", str(path)]) == 0
    monkeypatch.setenv("CLAUDECODE", "1")
    capsys.readouterr()
    assert SCRIPT["main"](["message", str(path)]) == 1
    assert capsys.readouterr().out == f"{AGENT_NEEDS}\n"


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("trailer.separators", "=:"),
        ("trailer.gen.key", "Reviewed-by"),
        ("core.commentChar", "R"),
    ],
)
@pytest.mark.parametrize("place", ["variable", "file"])
def test_settings_of_git_do_not_change_the_trailers(
    setting: str,
    value: str,
    place: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if place == "variable":
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", setting)
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", value)
    else:
        config = tmp_path / ".gitconfig"
        git(tmp_path, "config", "--file", str(config), setting, value)
        monkeypatch.setenv("HOME", str(tmp_path))
    assert trailer_problems(f"{GOOD}\n\nGenerated-by: codex", by_agent=True) == []
    assert trailer_problems(f"{GOOD}\n\nReviewed-by: broken") == [
        "message: reviewed-by is not `<name> <email>`"
    ]
    assert trailer_problems(f"{GOOD}\n\ngen: broken") == []


def test_a_failure_of_git_does_not_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = tmp_path / "git"
    program.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(subprocess.CalledProcessError):
        trailer_problems(f"{GOOD}\n\nReviewed-by: broken")


def test_spaces_after_the_trailers_do_not_count() -> None:
    text = f"{GOOD}\n\nGenerated-by: codex\n\t \n# comment\n"
    message = SCRIPT["clean_message"](text, edited=True)
    assert trailer_problems(message, by_agent=True) == []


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


def test_the_text_around_a_secret_is_not_printed(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "message"
    path.write_text(
        f"{GOOD}\n\nReviewed-by: Boojum <boojum@example.org> {TOKEN}\n",
        encoding="utf-8",
    )
    assert SCRIPT["main"](["message", str(path)]) == 1
    # The whole output: nothing of the message may stand in it.
    assert capfd.readouterr() == (
        "message: reviewed-by is not `<name> <email>`\n"
        "message:3: secret (github-pat)\n",
        "",
    )


@pytest.mark.parametrize("status", [1, 126])
def test_a_failure_of_betterleaks_is_a_problem(
    status: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    program = tmp_path / "betterleaks"
    program.write_text(
        f"#!/bin/sh\necho boojum\necho boojum >&2\nexit {status}\n", encoding="utf-8"
    )
    program.chmod(0o755)
    monkeypatch.setattr("sys.executable", str(tmp_path / "python"))
    assert SCRIPT["find_secrets"]("message", b"text\n") == [
        f"message: betterleaks failed with status {status}"
    ]
    # An error could repeat the text.
    assert capfd.readouterr() == ("", "")


def test_the_caller_does_not_change_the_rules_for_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "no-rules.toml"
    config.write_text('title = "no rules"\n', encoding="utf-8")
    monkeypatch.setenv("BETTERLEAKS_CONFIG", str(config))
    assert SCRIPT["find_secrets"]("message", TOKEN.encode()) == [
        "message:1: secret (github-pat)"
    ]


def test_staged_changes_that_cannot_be_read_do_not_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "missing"))
    assert SCRIPT["main"](["staged"]) == 1


@pytest.mark.parametrize(
    ("body", "editor", "status"),
    [
        # Git keeps a comment with some of its settings.
        (f"# {TOKEN}", "vi", 1),
        # The changes below this line are not in the message, but without an editor they are.
        (f"{SCISSORS}\n-{TOKEN}", "vi", 0),
        (f"{SCISSORS}\n-{TOKEN}", ":", 1),
    ],
)
def test_a_secret_in_a_comment(
    body: str, editor: str, status: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_EDITOR", editor)
    path = tmp_path / "message"
    path.write_text(f"{GOOD}\n\n{body}\n", encoding="utf-8")
    assert SCRIPT["main"](["message", str(path)]) == status

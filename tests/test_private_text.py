"""The script that looks for text from the private lists."""

import os
import runpy
import subprocess
from pathlib import Path

import pytest

SCRIPT = runpy.run_path(str(Path(__file__).parents[1] / "scripts/private_text.py"))
FILE = "a.md"


@pytest.fixture(autouse=True)
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Work in a new repository, with an empty configuration directory next to it."""
    for name in os.environ:
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)
    # The settings of the developer could leave out `.git/info`.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    path = tmp_path / "project"
    subprocess.run(["git", "init", "--quiet", str(path)], check=True)
    monkeypatch.chdir(path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return path


def write_user_list(text: str) -> None:
    path = Path(os.environ["XDG_CONFIG_HOME"], SCRIPT["USER_LIST"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_repository_list(text: str) -> Path:
    path = Path(".git", SCRIPT["REPOSITORY_LIST"])
    path.write_text(text, encoding="utf-8")
    return path


def check(*args: str) -> int:
    code = SCRIPT["main"](args)
    assert isinstance(code, int)
    return code


def finds(text: str) -> bool:
    Path(FILE).write_text(text, encoding="utf-8")
    code = check(FILE)
    assert code in {0, 1}
    return code == 1


def test_without_lists_everything_passes(capsys: pytest.CaptureFixture[str]) -> None:
    assert not finds("Boojum")
    assert capsys.readouterr() == ("", "")


def test_both_lists_and_the_output(capsys: pytest.CaptureFixture[str]) -> None:
    write_user_list("# words\n\nboojum\n")
    write_repository_list("snark\n")
    assert finds("one\nThe Boojum.\nA SNARK\n")
    assert capsys.readouterr().out.splitlines() == [
        "a.md:2: private text (user list, line 3)",
        "a.md:3: private text (repository list, line 1)",
    ]


@pytest.mark.parametrize(
    ("line", "text", "found"),
    [
        ("boojum", "boojum-api", True),
        ("boojum", "BOOJUM_API", True),
        ("boojum", "boojums", False),
        ("a.b", "a.b", True),
        ("a.b", "axb", False),
        ("Big Customer", "for a big customer", True),
        ("# boojum", "# boojum", False),
        (r"re:\w+\.corp\.example\.com", "see DB.corp.example.com/x", True),
        (r"re:\w+\.corp\.example\.com", "see corp.example.com", False),
        ("re: boojum", "boojum", True),
        (r"re:\b(?-i:Boojum)\b", "a boojum", False),
        (r"re:\b(?-i:Boojum)\b", "a Boojum", True),
        ("re:boojum", "boojums", True),
        ("\ufeffboojum", "boojum", True),
        ("  boojum \r", "boojum", True),
    ],
)
def test_line_of_a_list(line: str, text: str, found: bool) -> None:
    write_user_list(f"{line}\n")
    assert finds(text) is found


def test_exception_of_the_repository() -> None:
    write_user_list("boojum\nre:snark\n")
    write_repository_list("!boojum\n!re:snark\n")
    assert not finds("boojum snark")
    write_repository_list("!boojum\n")
    assert finds("snark")
    write_repository_list("boojum\n!boojum\n")
    assert finds("boojum")


@pytest.mark.parametrize(
    "line",
    [
        "re:boojum(",
        "re:(boojum)*",
        "re:",
        "re:boojum{99999999999}",
        "re:(?a)(?u)boojum",
        "boojum  # a comment",
        "!boojum",
    ],
)
def test_line_with_an_error(line: str, capsys: pytest.CaptureFixture[str]) -> None:
    write_user_list(f"snark\n{line}\n")
    assert check() == 2
    output = capsys.readouterr()
    assert output.err.startswith("user list, line 2: ")
    assert "boojum" not in output.err
    assert output.out == ""


def test_list_that_cannot_be_read(capsys: pytest.CaptureFixture[str]) -> None:
    write_repository_list("").write_bytes(b"boojum \xff\n")
    assert check() == 2
    assert capsys.readouterr().err.startswith("repository list: cannot be read")
    path = write_repository_list("")
    path.write_text("boojum\n", encoding="utf-16-le")
    assert check() == 2
    path.unlink()
    path.mkdir()
    assert check() == 2
    path.rmdir()
    path.symlink_to("nowhere")
    assert check() == 2


def test_name_link_and_binary_file(capsys: pytest.CaptureFixture[str]) -> None:
    write_user_list("boojum\n")
    Path("boojum.bin").write_bytes(b"\0 boojum")
    Path("Boojum-1.md").write_text("boojum\n", encoding="utf-8")
    Path("link").symlink_to("../boojum/file")
    Path("folder").mkdir()
    assert check("boojum.bin", "Boojum-1.md", "link", "folder") == 1
    assert capsys.readouterr().out.splitlines() == [
        "***.bin: private text in the name (user list, line 1)",
        "***-1.md: private text in the name (user list, line 1)",
        "***-1.md:1: private text (user list, line 1)",
        "link:1: private text (user list, line 1)",
    ]


def test_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_user_list("boojum\n")
    message = Path("message")
    comments = f"# deleted: boojum.md\n{SCRIPT['SCISSORS']}\n-boojum\n"
    message.write_text(f"fix: a problem\n\n{comments}", encoding="utf-8")
    assert check("--message", str(message)) == 0
    message.write_text(f"fix: a problem\n\nOf Boojum.\n{comments}", encoding="utf-8")
    assert check("--message", str(message)) == 1
    assert capsys.readouterr().out == "message:3: private text (user list, line 1)\n"
    # Without an editor Git keeps the lines that look like comments.
    monkeypatch.setenv("GIT_EDITOR", SCRIPT["NO_EDITOR"])
    message.write_text("fix: a problem\n\n# Boojum\n", encoding="utf-8")
    assert check("--message", str(message)) == 1
    message.write_text(f"fix: x\n\n{SCRIPT['SCISSORS']}\nboojum\n", encoding="utf-8")
    assert check("--message", str(message)) == 1

"""Check what a commit adds: its files, its message, and secrets in both.

The commit hooks start this script. It names the place of a problem and never repeats
the text there, because the text can be private.
"""

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Final

# The Cyrillic blocks of Unicode and the Cyrillic letters outside of them.
CYRILLIC: Final = re.compile(
    r"[\u0400-\u052F\u1C80-\u1C8F\u1D2B\u1D78\u2DE0-\u2DFF\uA640-\uA69F\uFE2E\uFE2F"
    r"\U0001E030-\U0001E08F]"
)
HOME_PATH: Final = re.compile(
    r"""
    # Not in the middle of a relative path or an address, but after -I, /var and /mnt/c.
    (?: (?<![\w.>}-]) | (?<=-[A-Z]) | (?<=/var) | (?<=/mnt/[a-z]) )
    [/\\]{1,2} (?:home|Users) [/\\]{1,2}
    (?! user (?! [\w-] | \.\w ) )           # the name for examples
    (?! \. ) [^\s/\\<>$%{}*"'`()\u2026]+    # a name, not a placeholder
    """,
    re.VERBOSE,
)
SUBJECT: Final = re.compile(
    r"(?:feat|fix|docs|test|refactor|perf|build|ci|chore|style|revert)"
    r"(?:\([A-Za-z0-9][A-Za-z0-9_./-]*\))?!?: \S"
    # Git's own subjects.
    r"|Merge (?:remote-tracking )?(?:branch(?:es)?|tag|commit|pull request) "
    r'|(?:Revert|Reapply) "'
    r"|(?:fixup|squash|amend)! \S"
)
# Git joins such a commit to another one, whose message stays.
JOINED: Final = re.compile(r"(?:fixup|squash|amend)! ")
# The trailers of AGENTS.md, and two that Git itself knows, all in small letters.
TRAILER: Final = re.compile(r"(?P<key>[a-z][a-z-]*-by):(?P<value>.*)", re.IGNORECASE)
AGENT_FORM: Final = "<tool>[:<model>[:<effort>]]"
AGENT: Final = re.compile(r"[\w.-]+(?::[\w./@-]+(?::[\w-]+)?)?")
PERSON_FORM: Final = "<name> <email>"
PERSON: Final = re.compile(r"[^<>]*[^<>\s] <[^<>@\s]+@[^<>@\s]+>")
GENERATED_BY: Final = "generated-by"
TRAILERS: Final = {
    GENERATED_BY: (AGENT, AGENT_FORM),
    "ai-reviewed-by": (AGENT, AGENT_FORM),
    "reviewed-by": (PERSON, PERSON_FORM),
    "co-authored-by": (PERSON, PERSON_FORM),
    "signed-off-by": (PERSON, PERSON_FORM),
}
# The addresses that coding agents write for themselves as a person.
AGENT_ADDRESS: Final = re.compile(r"@(?:anthropic|openai)\.com>", re.IGNORECASE)
# Coding agents set one of these for the commands that they start.
AGENT_VARIABLES: Final = (
    "CLAUDECODE",
    "CODEX_THREAD_ID",
    "OPENCODE_SESSION_ID",
    "ANTIGRAVITY_CONVERSATION_ID",
)
# `git commit --verbose` puts the changes below this line.
SCISSORS: Final = "# ------------------------ >8 ------------------------"
# Git sets this editor for its hooks when it opens none.
NO_EDITOR: Final = ":"


def find_problems(name: str, text: str) -> Iterator[str]:
    """Yield the place and the kind of every problem in a text."""
    for number, line in enumerate(text.splitlines(), start=1):
        if CYRILLIC.search(line):
            yield f"{name}:{number}: Cyrillic text; this repository is in English"
        if HOME_PATH.search(line):
            yield f"{name}:{number}: path of a home folder; an example is /home/user/"


def clean_message(text: str, *, edited: bool) -> str:
    """Return the message as Git is going to store it.

    Args:
        text: The file with the message, as the hook gets it.
        edited: Whether an editor was open. Only then does Git remove comments.
    """
    lines = text.splitlines()
    if edited:
        if SCISSORS in lines:
            lines = lines[: lines.index(SCISSORS)]
        lines = [line for line in lines if not line.startswith("#")]
    return "\n".join(lines).strip("\n")


def find_trailer_problems(message: str, *, by_agent: bool) -> Iterator[str]:
    """Yield what is wrong with the trailers of a message.

    Args:
        message: The message as Git is going to store it.
        by_agent: Whether an AI agent makes the commit, which has to name itself then.
    """
    lines = message.splitlines()
    last_paragraph = max(
        (n for n, x in enumerate(lines, 1) if not x.strip()), default=0
    )
    keys: set[str] = set()
    for number, line in enumerate(lines, start=1):
        match = TRAILER.fullmatch(line)
        if not match:
            continue
        key, value = match["key"].lower(), match["value"].strip()
        keys.add(key)
        if key not in TRAILERS:
            yield f"message:{number}: unknown trailer; known are {', '.join(TRAILERS)}"
        elif AGENT_ADDRESS.search(value):
            yield f"message:{number}: an AI agent stands in `Generated-by`"
        elif not TRAILERS[key][0].fullmatch(value):
            yield f"message:{number}: not `{TRAILERS[key][1]}`"
        elif number < last_paragraph:
            yield f"message:{number}: a trailer stands in the last paragraph"
    if by_agent and GENERATED_BY not in keys and not JOINED.match(message):
        yield f"message: a commit by an AI agent needs `Generated-by: {AGENT_FORM}`"


def has_secrets(content: bytes, *options: str) -> bool:
    """Return whether betterleaks refuses the content; it also does so when it fails."""
    # Variables of the caller could replace its rules.
    env = {k: v for k, v in os.environ.items() if not k.startswith("BETTERLEAKS_")}
    command = [
        str(Path(sys.executable).parent / "betterleaks"),
        "stdin",
        *options,
        "--redact",
        "--no-allow-signatures",
        "--no-color",
        "--log-level=warn",
    ]
    return subprocess.run(command, input=content, env=env, check=False).returncode != 0


def check_files(names: Sequence[str]) -> bool:
    """Check the text of files, and of a link the place that it leads to."""
    problems: list[str] = []
    for name in names:
        path = Path(name)
        if path.is_symlink():
            text = str(path.readlink())
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
        problems += find_problems(name, text)
    print("\n".join(problems))
    return not problems


def check_message(path: Path) -> bool:
    """Check the message of a commit."""
    edited = os.environ.get("GIT_EDITOR") != NO_EDITOR
    raw = path.read_text(encoding="utf-8", errors="replace")
    message = clean_message(raw, edited=edited)
    problems = list(find_problems("message", message))
    if message and not SUBJECT.match(message):
        problems.append(
            "message:1: not a subject such as `fix: ...` or `feat(cli): ...`"
        )
    by_agent = any(name in os.environ for name in AGENT_VARIABLES)
    problems += find_trailer_problems(message, by_agent=by_agent)
    print("\n".join(problems))
    return not has_secrets(message.encode()) and not problems


def check_staged() -> bool:
    """Look for secrets in the staged changes."""
    # Independent of settings and attributes, which can hide a change or its text.
    command = ["git", "diff", "--cached", "--text", "--no-renames", "--no-color"]
    command += ["--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/"]
    changes = subprocess.run(command, stdout=subprocess.PIPE, check=False)
    return changes.returncode == 0 and not has_secrets(changes.stdout, "--git-diff")


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 when nothing was found, 1 for a problem, 2 for invalid usage."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    files = commands.add_parser("files", help="English only, no paths of a home folder")
    files.add_argument("file", nargs="*", help="files and links to check")
    message = commands.add_parser("message", help="the message of a commit")
    message.add_argument("file", type=Path, help="the file that Git gives to the hook")
    commands.add_parser("staged", help="secrets in the staged changes")
    arguments = parser.parse_args(argv)
    match arguments.command:
        case "files":
            passed = check_files(arguments.file)
        case "message":
            passed = check_message(arguments.file)
        case _:
            passed = check_staged()
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

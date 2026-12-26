"""Check what a commit adds: its files, its message, and secrets in both.

The commit hooks start this script. It names the place of a problem and never repeats
the text there, because the text can be private.
"""

import argparse
import itertools
import json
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
# The form of a trailer, which a subject such as `fix: ...` has too.
TRAILER: Final = re.compile(r"[a-z][a-z-]*[ \t]*:.*", re.IGNORECASE)
AGENT_FORM: Final = "<tool>[:<model>[:<effort>]]"
AGENT: Final = re.compile(r"[\w.-]+(?::[\w./@\[\]-]+(?::[\w-]+)?)?")
PERSON_FORM: Final = "<name> <email>"
PERSON: Final = re.compile(r"[^<>]*[^<>\s] <[^<>@\s]+@[^<>@\s]+>")
GENERATED_BY: Final = "generated-by"
# The trailers of AGENTS.md, and two that Git itself knows, all in small letters.
TRAILERS: Final = {
    GENERATED_BY: (AGENT, AGENT_FORM),
    "ai-reviewed-by": (AGENT, AGENT_FORM),
    "reviewed-by": (PERSON, PERSON_FORM),
    "co-authored-by": (PERSON, PERSON_FORM),
    "signed-off-by": (PERSON, PERSON_FORM),
}
# The addresses that coding agents write for themselves as a person.
AGENT_ADDRESS: Final = re.compile(r"<noreply@(?:anthropic|openai)\.com>", re.IGNORECASE)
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
    # Only what Git takes for the end of a line.
    lines = text.split("\n")
    if edited:
        if SCISSORS in lines:
            lines = lines[: lines.index(SCISSORS)]
        lines = [line for line in lines if not line.startswith("#")]
    return "\n".join(lines).strip("\n")


def split_trailer(line: str) -> tuple[str, str]:
    """Return the key in small letters and the value; the value is empty without a colon."""
    key, _, value = line.partition(":")
    return key.rstrip().lower(), value.strip()


def split_paragraphs(message: str) -> list[list[tuple[int, str]]]:
    """Return the paragraphs, each as its lines with their numbers."""
    lines = enumerate(message.split("\n"), start=1)
    groups = itertools.groupby(lines, lambda line: bool(line[1].strip()))
    return [list(group) for filled, group in groups if filled]


def read_trailers(message: str) -> list[tuple[str, str]]:
    """Return the keys and values of the lines that Git reads as trailers."""
    # Settings can rename a trailer. Those of the repository do not count in another folder.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    parsed = subprocess.run(
        ["git", "interpret-trailers", "--parse", "--no-divider"],
        cwd="/",
        env=env,
        input=f"{message}\n".encode(),
        stdout=subprocess.PIPE,
        check=True,
    ).stdout.decode()
    return [split_trailer(line) for line in parsed.split("\n") if line]


def find_trailer_problems(message: str, *, by_agent: bool) -> Iterator[str]:
    """Yield what is wrong with the trailers of a message.

    Args:
        message: The message as Git is going to store it.
        by_agent: Whether an AI agent makes the commit, which has to name itself then.
    """
    trailers = read_trailers(message)
    # Every `-m` of `git commit` begins a new paragraph.
    for paragraph in split_paragraphs(message)[: -1 if trailers else None]:
        if all(TRAILER.fullmatch(line) for _, line in paragraph):
            yield from (
                f"message:{number}: Git reads trailers only in the last paragraph"
                for number, line in paragraph
                if split_trailer(line)[0].endswith("-by")
            )
    for key, value in trailers:
        if key not in TRAILERS:
            # A typing error would otherwise stay unnoticed.
            if key.endswith("-by"):
                yield f"message: unknown trailer; known are {', '.join(TRAILERS)}"
        elif not TRAILERS[key][0].fullmatch(value):
            yield f"message: {key} is not `{TRAILERS[key][1]}`"
        elif AGENT_ADDRESS.search(value):
            yield "message: an AI agent stands in `Generated-by` or `AI-reviewed-by`"
    if by_agent and GENERATED_BY not in dict(trailers):
        yield (
            f"message: a commit by an AI agent needs `Generated-by: {AGENT_FORM}`"
            " in the last paragraph"
        )


def find_secrets(name: str, content: bytes, *options: str) -> list[str]:
    """Return the place and the kind of every secret, or that the search has failed.

    Args:
        name: The name of the content, for a secret that stands in no file.
        content: The text to search.
        options: More options for betterleaks.
    """
    # Variables of the caller could replace its rules.
    env = {k: v for k, v in os.environ.items() if not k.startswith("BETTERLEAKS_")}
    command = [
        str(Path(sys.executable).parent / "betterleaks"),
        "stdin",
        *options,
        "--redact",
        "--no-allow-signatures",
        "--log-level=error",
        "--jsonl",
        "--output=-",
    ]
    # What it prints for people repeats the text around a secret.
    result = subprocess.run(
        command, input=content, env=env, capture_output=True, check=False
    )
    problems: list[str] = []
    for line in result.stdout.splitlines():
        if line.startswith(b'{"schema_version":') and (
            finding := json.loads(line).get("finding")
        ):
            place = finding["location"]
            problems.append(
                f"{place.get('path', name)}:{place['start_line']}: secret ({finding['rule_id']})"
            )
    if result.returncode != 0 and not problems:
        problems.append(f"{name}: betterleaks failed with status {result.returncode}")
    return problems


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
    # With some settings Git keeps the comments, but never the changes below the scissors.
    stored = raw.partition(SCISSORS)[0] if edited else raw
    problems += find_secrets("message", stored.encode())
    print("\n".join(problems))
    return not problems


def check_staged() -> bool:
    """Look for secrets in the staged changes."""
    # Independent of settings and attributes, which can hide a change or its text.
    command = ["git", "diff", "--cached", "--text", "--no-renames", "--no-color"]
    command += ["--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/"]
    changes = subprocess.run(command, stdout=subprocess.PIPE, check=False)
    problems = find_secrets("staged changes", changes.stdout, "--git-diff")
    print("\n".join(problems))
    return changes.returncode == 0 and not problems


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

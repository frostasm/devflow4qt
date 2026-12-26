"""Refuse text from the private lists of the developer, for the commit hooks.

Two optional lists stay on the computer: one of the user, for all repositories, and one of this
repository. Without a list everything passes. The output names the place of the text and the line
of the list, and never the text, because it is private.
"""

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Final

# Below the configuration directory of the user, and in the git directory.
USER_LIST: Final = "block-private-text/denylist.txt"
REPOSITORY_LIST: Final = "info/private-denylist"
# How a line of a list begins; any other line is a word or a phrase.
COMMENT: Final = "#"
EXPRESSION: Final = "re:"
EXCEPTION: Final = "!"
# Stands for private text in the name of a file.
HIDDEN: Final = "***"
# A letter or a digit; other characters separate words, also `_` and `-`.
WORD_CHARACTER: Final = r"[^\W_]"
# `git commit --verbose` puts the changes below this line.
SCISSORS: Final = "# ------------------------ >8 ------------------------"
# Git sets this editor for its hooks when it opens none.
NO_EDITOR: Final = ":"

# The place of a line in a list, and what the line looks for.
type Pattern = tuple[str, re.Pattern[str]]


class ListError(Exception):
    """A list cannot be used; the message names the place and not the text."""


def read_list(name: str, path: Path) -> dict[str, str]:
    """Return the lines of a list with their places; a missing list has none."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError):
        if path.is_symlink():
            raise ListError(f"{name}: a link that leads nowhere") from None
        return {}
    except (OSError, UnicodeDecodeError):
        raise ListError(f"{name}: cannot be read as UTF-8 text") from None
    if "\0" in text:  # UTF-16
        raise ListError(f"{name}: cannot be read as UTF-8 text")
    lines = enumerate(map(str.strip, text.splitlines()), start=1)
    return {
        line: f"{name}, line {number}"
        for number, line in lines
        if line and not line.startswith(COMMENT)
    }


def compile_line(line: str, place: str) -> re.Pattern[str]:
    """Return the pattern for a line of a list."""
    if line.startswith(EXCEPTION):
        raise ListError(f"{place}: only the repository list can have exceptions")
    if not line.startswith(EXPRESSION):
        if f" {COMMENT}" in line:
            raise ListError(f"{place}: a comment needs a line of its own")
        source = f"(?<!{WORD_CHARACTER}){re.escape(line)}(?!{WORD_CHARACTER})"
        return re.compile(source, re.IGNORECASE)
    try:
        pattern = re.compile(line.removeprefix(EXPRESSION).strip(), re.IGNORECASE)
    except (re.error, ValueError, OverflowError, RecursionError):
        raise ListError(f"{place}: not a valid regular expression") from None
    if pattern.search(""):
        raise ListError(f"{place}: this expression also matches an empty text")
    return pattern


def read_patterns() -> list[Pattern]:
    """Return what both lists look for; the repository can except lines of the user."""
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    command = ["git", "rev-parse", "--git-path", REPOSITORY_LIST]
    git = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=True)
    user = read_list("user list", Path(config, USER_LIST))
    repository = read_list("repository list", Path(git.stdout.rstrip("\n")))
    lines = {k: v for k, v in user.items() if EXCEPTION + k not in repository}
    lines |= {k: v for k, v in repository.items() if not k.startswith(EXCEPTION)}
    return [(place, compile_line(line, place)) for line, place in lines.items()]


def find_in_text(name: str, text: str, patterns: Sequence[Pattern]) -> Iterator[str]:
    """Yield the place of every line with private text."""
    for number, line in enumerate(text.splitlines(), start=1):
        for place, pattern in patterns:
            if pattern.search(line):
                yield f"{name}:{number}: private text ({place})"


def find_in_file(name: str, patterns: Sequence[Pattern]) -> Iterator[str]:
    """Yield the private text in the name and in the content of a file."""
    shown = name
    for _, pattern in patterns:
        shown = pattern.sub(HIDDEN, shown)
    for place, pattern in patterns:
        if pattern.search(name):
            yield f"{shown}: private text in the name ({place})"
    path = Path(name)
    if path.is_symlink():
        yield from find_in_text(shown, str(path.readlink()), patterns)
    elif path.is_file():
        content = path.read_bytes()
        if b"\0" not in content:  # a binary file
            text = content.decode("utf-8", errors="replace")
            yield from find_in_text(shown, text, patterns)


def read_message(path: Path) -> str:
    """Return the message as Git is going to store it, with the same line numbers."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if os.environ.get("GIT_EDITOR") != NO_EDITOR:
        if SCISSORS in lines:
            lines = lines[: lines.index(SCISSORS)]
        lines = ["" if line.startswith(COMMENT) else line for line in lines]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 when nothing was found, 1 for private text, 2 for a list with an error."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--message", action="store_true", help="the file is the message of a commit"
    )
    parser.add_argument("file", nargs="*", help="files and links to check")
    arguments = parser.parse_args(argv)
    try:
        patterns = read_patterns()
    except ListError as error:
        print(error, file=sys.stderr)
        return 2
    problems: list[str] = []
    for name in arguments.file:
        if arguments.message:
            problems += find_in_text("message", read_message(Path(name)), patterns)
        else:
            problems += find_in_file(name, patterns)
    if problems:
        print("\n".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())

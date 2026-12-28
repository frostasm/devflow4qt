"""Words of a message: similar names, short lists of names, and numbers with a plural."""

import difflib
from collections.abc import Callable, Sequence
from typing import Final

from devflow4qt.output import listed

# How many names a message lists.
MOST_LISTED: Final = 10


def similar(name: str, known: Sequence[str]) -> list[str]:
    """Return up to three names that hold a name, or else resemble it.

    Those that begin with it come first.

    Args:
        name: The name that no one has.
        known: The names that there are.
    """
    longer = [other for other in known if name in other]
    longer.sort(key=lambda other: not other.startswith(name))
    return longer[:3] or difflib.get_close_matches(name, known, n=3)


def some(words: Sequence[str], say: Callable[[str], str] = repr) -> str:
    """Return names for a message, not more than anybody reads.

    Args:
        words: One or more names.
        say: How a name stands in the message.
    """
    said = [say(word) for word in words[:MOST_LISTED]]
    if more := len(words) - len(said):
        said.append(f"{more} more")
    return listed(said)


def counted(number: int, what: str) -> str:
    """Return a number with what it counts, such as `1 file` or `2 files`."""
    return f"{number} {what}{'' if number == 1 else 's'}"

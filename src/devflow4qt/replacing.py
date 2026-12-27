"""Read a source file of the user, and replace it as a whole."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Original:
    """A file as it was before a formatter looked at it.

    Attributes:
        path: Its absolute path; the last part is no link.
        content: Its bytes. The result of a formatter belongs to exactly these.
        status: That of the open file, asked before its content was read, so a change
            since then can be seen.
    """

    path: Path
    content: bytes
    status: os.stat_result


def read(path: Path) -> Original:
    """Read a file before a formatter sees it.

    Args:
        path: Its absolute path.

    Raises:
        OSError: It cannot be read, or its last part is a link, which is not followed.
    """
    with open(path, "rb", opener=_without_links) as file:
        status = os.fstat(file.fileno())
        return Original(path, file.read(), status)


def _without_links(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NOFOLLOW)


def why_not(original: Original) -> str | None:
    """Return why a file cannot be replaced, as far as a dry run can see it.

    Returns:
        The reason for a message, or None when nothing is in the way.
    """
    raise NotImplementedError


def replace(original: Original, content: bytes) -> str | None:
    """Give a file a new content as a whole, unless somebody has changed it meanwhile.

    Args:
        original: The file as the formatter has seen it.
        content: Its new content.

    Returns:
        Why the file has stayed as it is; None when it has the new content.
    """
    raise NotImplementedError

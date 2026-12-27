"""The temporary folder of a run."""

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from devflow4qt.output import COMMAND, ToolError


@contextmanager
def private_folder() -> Generator[Path]:
    """Give an empty folder that only the user can open, and remove it at the end.

    Raises:
        ToolError: There is no place for it.
    """
    try:
        folder = TemporaryDirectory(prefix=f"{COMMAND}-")
    except OSError as error:
        raise no_place("make", str(error.strerror)) from error
    with folder as name:
        yield Path(name)


def no_place(action: str, reason: str) -> ToolError:
    """Return the end of a run that cannot use a temporary folder."""
    return ToolError(
        f"cannot {action} a temporary folder: {reason}; "
        "make room, or name another place with TMPDIR"
    )

"""The files of a project before and after a run of `check`."""

import os
import stat
from collections.abc import Mapping
from pathlib import Path

from devflow4qt.output import LostOutputError, Output, ToolError

# Each file that git names with its size and the time of its last change in nanoseconds.
type Files = Mapping[Path, tuple[int, int]]


def look(project: Path, output: Output) -> Files | None:
    """Return the files of a project as they are now.

    Args:
        project: The folder of the project.
        output: Where the messages of git go.

    Returns:
        The files that git tracks or would add, without those that are not on the disk;
        None when git gives no answer or there is no repository.

    Raises:
        Stopped: A signal has asked the tool to stop.
        LostOutputError: The output cannot be written.
    """
    try:
        paths = _names_of(project, output)
    except LostOutputError:
        raise
    except ToolError:
        return None
    files = {}
    for path in paths:
        try:
            status = path.lstat()
        except OSError:
            continue  # removed, or not checked out
        if not stat.S_ISDIR(status.st_mode):  # such as a submodule
            files[path] = (status.st_size, status.st_mtime_ns)
    return files


def changed(before: Files | None, after: Files | None) -> tuple[Path, ...] | None:
    """Return the files that have changed, come or gone between two looks.

    Returns:
        Their paths, sorted; none without a first look, and None when only the second
        one is missing, so that nobody knows.
    """
    if before is None:
        return ()
    if after is None:
        return None
    paths = before.keys() | after.keys()
    differ = (path for path in paths if before.get(path) != after.get(path))
    return tuple(sorted(differ, key=os.fsencode))


def _names_of(project: Path, output: Output) -> frozenset[Path]:
    from devflow4qt.sources import (  # type: ignore[attr-defined]  # noqa: PLC0415
        files_of_the_project,  # ty: ignore[unresolved-import]
    )

    files: frozenset[Path] = files_of_the_project(project, output)
    return files

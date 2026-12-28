"""The files of a project before and after a run of `check`."""

import os
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import override

from devflow4qt.output import Output, ToolError
from devflow4qt.sources import files_of_the_project

# Each file that git names with its size and the time of its last change in nanoseconds.
type Files = Mapping[Path, tuple[int, int]]


class _Nowhere(Output):
    """An output for a question whose messages belong to those who need the answer."""

    @override
    def failure(self, line: str, text: str) -> None:
        """Print nothing."""

    @override
    def last(self, text: str) -> None:
        """Print nothing."""


def look(project: Path) -> Files | None:
    """Return the files of a project as they are now.

    What git says besides is not shown: a step that looks at files asks it too.

    Args:
        project: The folder of the project.

    Returns:
        The files that git tracks or would add, without those that are not on the disk;
        None when git gives no answer or there is no repository.

    Raises:
        Stopped: A signal has asked the tool to stop.
    """
    try:
        paths = files_of_the_project(project, _Nowhere())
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

"""What a run finds in its build folder, and what it leaves there."""

import re
from collections.abc import Generator, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, replace
from enum import Enum, auto
from functools import cached_property
from pathlib import Path
from typing import Final

from devflow4qt.build_choice import Build
from devflow4qt.cmake import CACHE, HOME_VARIABLE, is_generated, read_cache
from devflow4qt.defines import last_ones, values_of
from devflow4qt.folder import Owner, find_owner, home_of, place_of
from devflow4qt.output import Status, ToolError, shown
from devflow4qt.programs import Program
from devflow4qt.qt import Qt, qts_of_cache, real_path
from devflow4qt.qt_choice import (
    Choice,
    QtRefusedError,
    choice_of_options,
    defines_without_qt,
)
from devflow4qt.record import RECORD, Record, kept_cache, read_record, write_record
from devflow4qt.suggest import Arguments, remove_and, way_to_another_folder

_FRESH: Final = (3, 24)  # the first version of CMake that has --fresh


class Content(Enum):
    """What is in a build folder that the tool may use.

    `NEW` and `TRIED` are new folders: a record of failed runs counts for both.
    `PLAIN_FAILED` is configured with the settings of a new folder that its cache lacks.
    """

    NEW = auto()  # no cache
    ACCEPTED = auto()
    ACCEPTED_WITHOUT_CACHE = auto()
    TRIED = auto()  # the cache that a failed run of the tool has left
    PLAIN = auto()  # plain CMake has made it
    PLAIN_FAILED = auto()  # plain CMake has failed, or the tool was killed


def find_content(
    folder: Path, cache: Mapping[str, str], record: Record | None
) -> Content:
    """Tell what is in a build folder.

    Args:
        folder: The build folder.
        cache: The values of its cache, as `read_cache` returns them.
        record: Its record. It counts only when the cache names no other project.

    Returns:
        The first row of the table of the design that fits.

    Raises:
        ToolError: The folder cannot be read, or its cache has gone meanwhile.
    """
    home = cache.get(HOME_VARIABLE)
    if record and home and real_path(home) != real_path(record.project):
        record = None
    if record and record.accepted:
        return Content.ACCEPTED if cache else Content.ACCEPTED_WITHOUT_CACHE
    if not cache:
        return Content.NEW
    if record and record.cache_time and record.cache_time == _time_as_read(folder):
        return Content.TRIED
    return Content.PLAIN if is_generated(folder) else Content.PLAIN_FAILED


@dataclass(frozen=True)
class Found:
    """What a run has found in its build folder.

    Attributes:
        content: What is in it.
        cache: The values of its cache.
        record: Its record.
    """

    content: Content
    cache: Mapping[str, str]
    record: Record | None

    @property
    def is_new(self) -> bool:
        """Whether CMake has not configured the folder yet with a Qt that counts."""
        return self.content in (Content.NEW, Content.TRIED, Content.PLAIN_FAILED)

    @property
    def keeps_settings(self) -> bool:
        """Whether the folder is configured as it is, without settings of the tool."""
        return self.content in (Content.ACCEPTED, Content.PLAIN)

    @property
    def plain_has_failed(self) -> bool:
        """Whether plain CMake has failed here; its cache can have variables of a user."""
        return self.content is Content.PLAIN_FAILED

    @cached_property
    def qt(self) -> Qt | None:
        """The Qt that the folder keeps, maybe a gone one; None when it can get any."""
        if self.is_new:
            return None
        if self.record and self.record.qt:
            return self.record.qt
        # Plain CMake can also have given one to a folder that had none. A Qt that is not
        # there does not count then: it can be from a preset for another computer.
        is_plain = self.content is Content.PLAIN
        of_cache = qts_of_cache(self.cache)
        return next((qt for qt in of_cache if is_plain or qt.version), None)

    @property
    def is_retry(self) -> bool:
        """Whether a run has failed here, and nobody has changed its cache since."""
        return self.record is not None and self.content in (Content.NEW, Content.TRIED)

    @property
    def qt_path(self) -> Path | None:
        """`--qt-path` of the runs before, unless plain CMake has configured since."""
        plain = self.content in (Content.PLAIN, Content.PLAIN_FAILED)
        if plain or self.record is None or not self.record.qt_path:
            return None
        return Path(self.record.qt_path)

    def defines_with(self, defines: Iterable[str]) -> tuple[str, ...]:
        """Return the `-D` of the failed runs together with those of this run."""
        earlier = self.record.defines if self.record else ()
        return last_ones([*earlier, *defines])


def look_into(arguments: Arguments, chosen: Build) -> Found:
    """Return what is in the build folder of a run, which has to be one of its project.

    It is called behind the lock. That changes nothing in a folder that is there, and a
    folder that is not there is never refused.

    Args:
        arguments: What the command that a refusal offers repeats of the run.
        chosen: What is built.

    Raises:
        ToolError: The folder is not one of this project, or was moved, or cannot be read.
    """
    folder, project = chosen.folder, chosen.project
    cache, record = read_cache(folder), read_record(folder)
    _check_owner(arguments, chosen, cache, record)
    # Beside a cache of this project, a record of another one is left from before the
    # project was moved; nothing of it counts, also not its `-D`.
    if record and real_path(record.project) != real_path(project):
        record = None
    return Found(find_content(folder, cache, record), cache, record)


def _check_owner(
    arguments: Arguments,
    chosen: Build,
    cache: Mapping[str, str],
    record: Record | None,
) -> None:
    folder = chosen.folder
    another = way_to_another_folder(chosen)
    match find_owner(folder, chosen.project, cache, record):
        case Owner.OURS | Owner.UNUSED:
            return
        case Owner.MOVED:
            helps = _way_to_begin_anew(arguments, chosen)
            place = shown(str(place_of(cache, record)))
            was = f"{shown(folder)} was configured as {place}"
            if cache:  # only there CMake finds the other place
                was = f"CMake refuses {shown(folder)}, which was configured as {place}"
            message = (
                f"the project or its build folder was moved or copied: {was}; {helps}"
            )
        case Owner.OTHER_PROJECT:
            home = shown(str(home_of(cache, record)))
            message = (
                f"{shown(folder)} is the build folder of another project, {home}; "
                f"{another}"
            )
        case Owner.NOBODY:
            message = (
                f"{shown(folder)} is not empty, and no {CACHE} or {RECORD} in it says "
                f"which project it belongs to; {another}"
            )
    raise ToolError(message, Status.WRONG)


def check_retry(
    arguments: Arguments, chosen: Build, found: Found, cmake: Program
) -> None:
    """Refuse to begin anew after a failed run with a CMake that has no `--fresh`.

    Args:
        arguments: What the command that a refusal offers repeats of the run.
        chosen: What is built.
        found: What is in its folder, with the options of the failed runs that count.
        cmake: The program CMake; its version can be unknown.

    Raises:
        ToolError: Such a CMake would only say that it does not know this option.
    """
    version = tuple(map(int, re.findall(r"\d+", cmake.version)[:2]))
    if not found.is_retry or not version or version >= _FRESH:
        return
    again = replace(
        arguments,
        qt_path=arguments.qt_path or found.qt_path,
        defines=found.defines_with(arguments.defines),
    )
    raise ToolError(
        f"CMake {cmake.version}, the version of {cmake.origin}, cannot configure "
        f"{shown(chosen.place)} anew after a run that did not finish, because only CMake "
        f"{'.'.join(map(str, _FRESH))} or newer has the option --fresh; "
        f"{_way_to_begin_anew(again, chosen)}",
        Status.WRONG,
    )


def _way_to_begin_anew(arguments: Arguments, chosen: Build) -> str:
    """Return what helps when a folder cannot be used as it is."""
    if command := remove_and(chosen, arguments):
        return f"remove it and build again: {command}"
    return way_to_another_folder(chosen)


def count_failed_runs(
    found: Found, choice: Choice, defines: Sequence[str], project: Path
) -> tuple[Found, Choice]:
    """Let the names of a Qt of the failed runs count when this run has none.

    Args:
        found: What is in the build folder.
        choice: The names of this run.
        defines: The `-D` of this run.
        project: The folder of the project.

    Returns:
        What was found, without the names of the failed runs when this run has its own,
        and the names that count.

    Raises:
        ToolError: A Qt that a failed run was given is gone.
    """
    if choice.expected and found.is_new and found.record:
        # A direct name wins over CMAKE_PREFIX_PATH, so other libraries in it can stay.
        record = _without_qt(found.record, project, prefixes=not choice.is_direct)
        return replace(found, record=record), choice
    if found.is_retry:
        values = values_of(found.defines_with(defines))
        choice = choice_of_options(found.qt_path, values, project, " of a failed run")
    return found, choice


def kept_folder(
    chosen: Build, found: Found, defines: Sequence[str], qt_path: Path | None
) -> AbstractContextManager[None]:
    """Let a build folder stay what it is, however configuring ends inside.

    A new folder stays new, and one that has a Qt gets its cache back after an error. Only
    `accept_folder()` afterwards changes that.

    Args:
        chosen: What is built.
        found: What is in its folder.
        defines: The `-D` of this run.
        qt_path: The `--qt-path` that counts for this run.
    """
    if found.is_new:
        return _kept_new(chosen, found, defines, qt_path)
    return kept_cache(chosen.folder)


def accept_folder(
    chosen: Build, found: Found, qt: Qt | None, qt_path: Path | None
) -> None:
    """Write down that a build folder is configured, and with which Qt.

    Args:
        chosen: What is built.
        found: What was in its folder.
        qt: The Qt that CMake has taken; None without one.
        qt_path: The `--qt-path` that counts for this run.
    """
    kept_path = str(qt_path or found.qt_path or "")
    kept_qt = qt or found.qt  # also when the project was told to do without it
    record = Record(chosen.project, accepted=True, qt=kept_qt, qt_path=kept_path)
    write_record(chosen.folder, record)


@contextmanager
def _kept_new(
    chosen: Build, found: Found, defines: Sequence[str], qt_path: Path | None
) -> Generator[None]:
    """Let a new folder stay new, however configuring ends inside.

    The record is there before CMake starts, so a run that is killed leaves a folder that
    belongs to the project.
    """
    folder, project = chosen.folder, chosen.project
    tried = Record(
        project,
        accepted=False,
        qt_path=str(qt_path or ""),
        defines=found.defines_with(defines),
        cache_time=found.record.cache_time if found.record else 0,
    )
    write_record(folder, tried)
    # A cache with variables from plain CMake stays one of plain CMake: the next run must
    # not forget them.
    is_ours = not found.plain_has_failed
    try:
        yield
    except QtRefusedError:
        # But neither a refused Qt nor its name may come back.
        tried, is_ours = _without_qt(tried, project, prefixes=True), True
        raise
    finally:
        if is_ours:
            write_record(folder, replace(tried, cache_time=_time_as_left(folder)))


def _without_qt(record: Record, project: Path, *, prefixes: bool) -> Record:
    """Return a record without what names a Qt, as `defines_without_qt` tells it."""
    others = defines_without_qt(record.defines, project, prefixes=prefixes)
    return replace(record, qt_path="", defines=others)


def _time_as_left(folder: Path) -> int:
    """Return `st_mtime_ns` of the cache after configuring; 0 without a cache."""
    try:
        return (folder / CACHE).stat().st_mtime_ns
    except FileNotFoundError:
        return 0


def _time_as_read(folder: Path) -> int:
    """Return `st_mtime_ns` of the cache that has just been read."""
    try:
        return (folder / CACHE).stat().st_mtime_ns
    except OSError as error:
        raise ToolError(
            f"cannot read {shown(folder / CACHE)}: {error.strerror}; "
            "run the command again when nothing else changes the folder"
        ) from error

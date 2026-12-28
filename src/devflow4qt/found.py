"""What a run finds in its build folder, and what it leaves there."""

import os
import re
import shlex
from collections.abc import Generator, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, replace
from enum import Enum, auto
from functools import cached_property
from pathlib import Path
from typing import Final

from devflow4qt.build_choice import Build
from devflow4qt.cmake import (
    CACHE,
    GENERATED,
    is_generated,
    read_cache,
)
from devflow4qt.defines import last_ones, name_and_value, values_of
from devflow4qt.folder import Owner, find_owner, home_of, place_of
from devflow4qt.output import Output, Status, ToolError, listed, shown
from devflow4qt.programs import Program
from devflow4qt.qt import Qt, qt_below, qts_of_cache, real_path
from devflow4qt.qt_choice import (
    Choice,
    QtRefusedError,
    choice_of_options,
    defines_without_qt,
)
from devflow4qt.record import (
    RECORD,
    Record,
    kept_cache,
    read_record,
    remove_file,
    write_record,
)
from devflow4qt.suggest import (
    Arguments,
    remove_and,
    way_to_another_folder,
    what_goes,
)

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
        record: Its record, which is not one of another project.

    Returns:
        The first row of the table of the design that fits.

    Raises:
        ToolError: The folder cannot be read, or its cache has gone meanwhile.
    """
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
        """Return the `-D` of the failed runs together with those of this run.

        What `count_failed_runs` returns has only those that still count.
        """
        earlier = self.record.defines if self.record else ()
        return last_ones([*earlier, *defines])


def look_into(arguments: Arguments, chosen: Build, choice: Choice) -> Found:
    """Return what is in the build folder of a run, which has to be one of its project.

    It is called behind the lock. That changes nothing in a folder that is there, and a
    folder that is not there is never refused.

    Args:
        arguments: What the command that a refusal offers repeats of the run.
        chosen: What is built.
        choice: What names a Qt in this run.

    Raises:
        ToolError: The folder is not one of this project, or was moved, or cannot be read.
    """
    folder, project = chosen.folder, chosen.project
    cache, record = read_cache(folder), read_record(folder)
    # The line for a project that was moved keeps the Qt that was named for the folder.
    earlier = Path(record.qt_path) if record and record.qt_path else None
    if earlier and not choice.expected and qt_below(earlier):
        arguments = replace(arguments, qt_path=earlier)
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
) -> bool:
    """Tell whether CMake gets `--fresh`, because a failed run has been here.

    Also without a cache, because such a run can have left files in `CMakeFiles/`. A CMake
    that does not have this option yet goes on beside these files.

    Args:
        arguments: What the command that a refusal offers repeats of the run.
        chosen: What is built.
        found: What is in its folder, with the options of the failed runs that count.
        cmake: The program CMake; its version can be unknown.

    Raises:
        ToolError: The failed run has left a cache, and CMake does not have the option.
    """
    version = tuple(map(int, re.findall(r"\d+", cmake.version)))
    if not found.is_retry or not version or version >= _FRESH:
        return found.is_retry
    if not found.cache:
        return False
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
        return f"build anew, {what_goes(chosen)}: {command}"
    return way_to_another_folder(chosen)


def count_failed_runs(
    found: Found, choice: Choice, defines: Sequence[str], chosen: Build
) -> tuple[Found, Choice]:
    """Let the options of the failed runs count, as far as nobody has set others since.

    A preset sets its own values in every run, and plain CMake has left its own in the
    cache. The names of a Qt count only when this run has none.

    Args:
        found: What is in the build folder.
        choice: The names of this run.
        defines: The `-D` of this run.
        chosen: What is built.

    Returns:
        What was found, with only the options that count, and the names that count.

    Raises:
        ToolError: A Qt that a failed run was given is gone.
    """
    record, project = found.record, chosen.project
    if record is None:
        return found, choice
    if not found.is_retry and found.content is not Content.ACCEPTED_WITHOUT_CACHE:
        return replace(found, record=replace(record, defines=())), choice
    of_preset = chosen.preset.values if chosen.preset else {}
    record = replace(
        record,
        defines=tuple(
            define
            for define in record.defines
            if name_and_value(define)[0] not in of_preset
        ),
    )
    if choice.expected:
        # A direct name wins over CMAKE_PREFIX_PATH, so other libraries in it can stay.
        record = _without_qt(record, project, prefixes=not choice.is_direct)
        return replace(found, record=record), choice
    found = replace(found, record=record)
    path = found.qt_path if found.is_retry else None
    values = values_of(found.defines_with(defines))
    return found, choice_of_options(path, values, project, " of a failed run")


def tell_failed_runs(found: Found, defines: Iterable[str], output: Output) -> None:
    """Name the options of the failed runs that count again and are not in this run.

    Args:
        found: What is in the build folder, as `count_failed_runs` returns it.
        defines: The `-D` of this run.
        output: Where the notice goes.
    """
    if found.record is None:
        return
    given = values_of(defines)
    options = [
        shlex.quote(f"-D{define}")
        for define in found.record.defines
        if name_and_value(define)[0] not in given
    ]
    if found.is_retry and found.qt_path:
        options.insert(0, f"--qt-path {shlex.quote(str(found.qt_path))}")
    if not options:
        return
    count = "counts" if len(options) == 1 else "count"
    output.notice(
        "the run before did not finish configuring, "
        f"so its {listed(options)} {count} again"
    )


def kept_folder(
    chosen: Build, found: Found, defines: Sequence[str], qt_path: Path | None
) -> AbstractContextManager[None]:
    """Let a build folder stay what it is, however configuring ends inside.

    A new folder stays new, and one that is not new gets its cache back after an error, one
    of plain CMake that has failed only after a refused Qt. Only `accept_folder()` afterwards
    changes that.

    Args:
        chosen: What is built.
        found: What is in its folder.
        defines: The `-D` of this run.
        qt_path: The `--qt-path` that counts for this run.

    Raises:
        ToolError: Another folder has taken the place of a new one. It gets no record.
    """
    if found.content is Content.ACCEPTED_WITHOUT_CACHE and found.record:
        tried = replace(found.record, defines=found.defines_with(defines))
        return _kept_without_cache(chosen.folder, found.record, tried)
    if not found.is_new:
        return kept_cache(chosen.folder)
    tried = Record(
        chosen.project,
        accepted=False,
        qt_path=str(qt_path or ""),
        defines=found.defines_with(defines),
    )
    if found.plain_has_failed:
        return _kept_plain(chosen.folder, tried)
    # Until CMake changes the cache, it is still the one that a failed run has left.
    time = found.record.cache_time if found.record else 0
    return _kept_new(chosen.folder, replace(tried, cache_time=time))


def keep_without_cache(chosen: Build, found: Found) -> None:
    """Let an accepted folder that had no cache have none after a failed run either.

    So the next run configures it again with the settings of a new folder, such as the
    sanitizers.

    Args:
        chosen: What is built.
        found: What was in its folder.
    """
    if found.content is Content.ACCEPTED_WITHOUT_CACHE:
        remove_file(chosen.folder / CACHE)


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
def _kept_new(folder: Path, tried: Record) -> Generator[None]:
    """Let a new folder stay new, however configuring ends inside.

    The record is there before CMake starts, so a run that is killed leaves a folder that
    belongs to the project. By this record alone `check` and the hook empty a folder, so
    one that has come into its place gets none: files of the user can be in it.
    """
    write_record(folder, tried)
    before = folder.stat()
    try:
        yield
    except QtRefusedError:
        # The name of a refused Qt may not come back.
        tried = _without_qt(tried, tried.project, prefixes=True)
        raise
    finally:
        if is_same := _leads_to(folder, before):
            write_record(folder, replace(tried, cache_time=_time_as_left(folder)))
    if not is_same:
        raise ToolError(
            f"{shown(folder)} was changed by something else during this run; run the "
            "command again when nothing else changes it"
        )


@contextmanager
def _kept_without_cache(
    folder: Path, accepted: Record, tried: Record
) -> Generator[None]:
    """Let an accepted folder without a cache keep the `-D` of a run that does not finish.

    They are in its record before CMake starts, so they count again also when the tool is
    killed. After a refused Qt the record of before comes back.
    """
    write_record(folder, tried)
    try:
        with kept_cache(folder):
            yield
    except QtRefusedError:
        write_record(folder, accepted)
        raise


@contextmanager
def _kept_plain(folder: Path, tried: Record) -> Generator[None]:
    """Let a folder in which plain CMake has failed stay one of plain CMake.

    Its cache can have variables that only this one knows, so the next run must not
    forget them. A refused Qt may not stay in it, so then the one of before comes back.
    """
    write_record(folder, tried)
    try:
        with kept_cache(folder, after=QtRefusedError):
            yield
    except QtRefusedError:
        # The folder was not generated before, and with this file it would look like it.
        remove_file(folder / GENERATED)
        write_record(folder, Record(tried.project, accepted=False))
        raise


def _without_qt(record: Record, project: Path, *, prefixes: bool) -> Record:
    """Return a record without what names a Qt in the options of failed runs."""
    others = defines_without_qt(record.defines, project, prefixes=prefixes)
    path = record.qt_path if record.accepted else ""
    return replace(record, qt_path=path, defines=others)


def _leads_to(path: Path, folder: os.stat_result) -> bool:
    """Whether a path still leads to a folder."""
    try:
        return os.path.samestat(path.stat(), folder)
    except (FileNotFoundError, NotADirectoryError):
        return False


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

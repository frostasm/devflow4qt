"""The ways from a run to a build with another Qt, which its messages offer."""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Final

from devflow4qt.build_choice import Build
from devflow4qt.defines import last_ones, values_of
from devflow4qt.foretell import UNKNOWN_FOLDER
from devflow4qt.found import Found
from devflow4qt.missing import QtRequest
from devflow4qt.output import Output, shown
from devflow4qt.qt import Qt, installed_qts, qts_of_cache
from devflow4qt.qt_choice import (
    Choice,
    KeptQt,
    choice_with_preset,
    defines_without_qt,
)
from devflow4qt.suggest import (
    Arguments,
    remove_and,
    suggest,
    way_to_another_folder,
    what_goes,
)

# With NEW, `Qt6_ROOT` counts also below `cmake_minimum_required(VERSION 3.12)`.
_POLICY: Final = "CMAKE_POLICY_DEFAULT_CMP0074"


def kept_qt(
    arguments: Arguments, chosen: Build, found: Found, choice: Choice
) -> KeptQt | None:
    """Return the Qt that the build folder keeps, after a look at what names others.

    Args:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        found: What is in its folder.
        choice: The names of a Qt in this run.

    Returns:
        The Qt; None when the folder can still get any.

    Raises:
        ToolError: Only another Qt is named.
    """
    if found.qt is None:
        return None
    kept = KeptQt(
        found.qt,
        choice,
        earlier=found.qt_path,
        place=shown(chosen.place),
        build_with=partial(_way_to_build_with, arguments, chosen, choice),
    )
    kept.check_names(found.cache)
    return kept


def _way_to_build_with(
    arguments: Arguments, chosen: Build, choice: Choice, qt: Qt
) -> str:
    """Return the way to a build with another Qt than that of the build folder.

    Args:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        choice: The names of a Qt in this run.
        qt: The other Qt.
    """
    if not any(name.qt.is_same(qt) for name in choice.expected):
        if _is_named_by_preset(chosen, arguments.defines):
            return _way_by_the_preset(arguments, chosen, f"Qt {qt.version}")
        others = defines_without_qt(arguments.defines, chosen.project)
        arguments = replace(arguments, qt_path=qt.folder, defines=others)
    if line := remove_and(chosen, arguments):
        return f"build anew with Qt {qt.version}, {what_goes(chosen)}: {line}"
    return f"{way_to_another_folder(chosen)} for Qt {qt.version}"


def _way_by_the_preset(arguments: Arguments, chosen: Build, wanted: str) -> str:
    """Return the way to a build with another Qt when the preset names that of the folder.

    Beside the preset, `--qt-path` would be a second name. And the new name alone would be
    refused, because the folder keeps its Qt.

    Args:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        wanted: The Qt that the preset has to name.
    """
    # Not that of the arguments: a command with builds of its own has none.
    preset = chosen.preset.name if chosen.preset else arguments.preset
    name = f"name {wanted} in the preset {preset!r}"
    defines = defines_without_qt(arguments.defines, chosen.project)
    arguments = replace(arguments, qt_path=None, defines=defines)
    if line := remove_and(chosen, arguments):
        return f"{name} and build anew, {what_goes(chosen)}: {line}"
    return f"{name} and {way_to_another_folder(chosen)}"


def for_an_old_project(
    arguments: Arguments, chosen: Build, found: Found, choice: Choice
) -> str | None:
    """Return the command of a run by which an old project takes the named Qt too.

    `Qt6_DIR` does not help there: CMake would take the tools, such as `moc`, from
    another Qt.

    Args:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        found: What was in its folder.
        choice: What names a Qt, maybe since a failed run.

    Returns:
        The command; None when this run was already told so.
    """
    if _POLICY in values_of(found.defines_with(arguments.defines)):
        return None
    defines = last_ones([*arguments.defines, f"{_POLICY}=NEW"])
    if _is_named_by_preset(chosen, arguments.defines):
        return suggest(replace(arguments, defines=defines))
    return suggest(
        replace(
            arguments,
            qt_path=arguments.qt_path or choice.expected[0].qt.folder,
            defines=defines_without_qt(defines, chosen.project),
        )
    )


def with_path(arguments: Arguments, chosen: Build, found: Found, qt: Qt) -> str:
    """Return the command of a run that names a Qt with `--qt-path`.

    Args:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        found: What was in its folder.
        qt: The Qt, which is not named directly.
    """
    given = found.defines_with(arguments.defines)
    defines = defines_without_qt(given, chosen.project)
    return suggest(replace(arguments, qt_path=qt.folder, defines=defines))


def name_other_qts(
    arguments: Arguments, chosen: Build, found: Found, qt: Qt, output: Output
) -> None:
    """Tell which other Qts are in `~/Qt`, after nobody has named the one that was taken.

    The notice has the command that builds with the newest of them.

    Args:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        found: What was in its folder.
        qt: The Qt that CMake has taken for it.
        output: Where the notice goes.
    """
    others = _others(qt)
    if not others:
        return
    newest = others[0]
    defines = found.defines_with(arguments.defines)
    arguments = replace(arguments, qt_path=newest.folder, defines=defines)
    helps = "a new build folder gets one with --qt-path FOLDER"
    if line := remove_and(chosen, arguments):
        removing = what_goes(chosen)
        helps = f"to build with Qt {newest.version}, run this line, {removing}: {line}"
    output.notice(
        f"CMake has taken {qt} for {shown(chosen.place)}, and ~/Qt also has "
        f"{', '.join(map(str, others))}; {helps}"
    )


def offer_qts(
    arguments: Arguments,
    chosen: Build,
    found: Found,
    request: QtRequest,
    *,
    output: Output,
) -> str | None:
    """Print the commands that build with the Qts of `~/Qt` that a search accepts.

    Args:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        found: What was in its folder.
        request: What the search accepts.
        output: Where the commands go.

    Returns:
        What helps, for the last line; None when only a name of a Qt helps for a folder
        without one: there is no such Qt, or the preset names another one.
    """
    given = found.defines_with(arguments.defines)
    if _is_named_by_preset(chosen, arguments.defines):
        if found.qt is None:
            return None
        repeated = replace(arguments, defines=given)
        return _way_by_the_preset(repeated, chosen, str(request))
    # A name of -D beside --qt-path would be a second one.
    defines = defines_without_qt(given, chosen.project)
    qts = [qt for qt in installed_qts(Path.home()) if request.accepts(qt)]
    if not qts and found.qt:
        without_qt = replace(arguments, qt_path=None, defines=defines)
        return _way_to_a_new_qt(without_qt, chosen, request)
    if not qts:
        return None
    commands = []
    for qt in qts:
        with_qt = replace(arguments, qt_path=qt.folder, defines=defines)
        command = remove_and(chosen, with_qt) if found.qt else suggest(with_qt)
        if command is None:
            folders = " or ".join(shown(qt.folder) for qt in qts)
            return f"a new build folder gets one with --qt-path: {folders}"
        commands.append(command)
    for command in commands:
        output.command(command)
    by = "with a Qt of ~/Qt by one of the commands above, the newest first"
    return f"build anew {by}, {what_goes(chosen)}" if found.qt else f"build {by}"


def _way_to_a_new_qt(arguments: Arguments, chosen: Build, request: QtRequest) -> str:
    """Return what helps for a folder that has a Qt, when no Qt in `~/Qt` fits.

    Args:
        arguments: What an offered command repeats of the run, without a Qt.
        chosen: What is built.
        request: What the search accepts.
    """
    if line := remove_and(chosen, arguments):
        return (
            f"install {request} and build anew with its folder in the place of "
            f"{UNKNOWN_FOLDER}, {what_goes(chosen)}: {line} --qt-path {UNKNOWN_FOLDER}"
        )
    another = way_to_another_folder(chosen)
    return f"install {request}, {another}, and name the Qt with --qt-path"


def name_qts(cache: Mapping[str, str], place: str, output: Output) -> None:
    """Name the Qt of a failed configuring and the others; a missing module is usual."""
    qt = next((qt for qt in qts_of_cache(cache) if qt.version), None)
    if qt is None:
        return
    text = f"{place} has {qt}"
    others = _others(qt)
    if others:
        text += (
            f", and ~/Qt also has {', '.join(map(str, others))}; "
            "--qt-path names one of them for a new build folder"
        )
    output.notice(text)


def _is_named_by_preset(chosen: Build, defines: Iterable[str]) -> bool:
    """Whether a preset names the Qt; beside it `--qt-path` would be a second name.

    Args:
        chosen: What is built.
        defines: The `-D` of this run; the offered command has only those that name no
            Qt, so where another one is left out, the preset names its Qt again.
    """
    left = values_of(defines_without_qt(defines, chosen.project))
    nobody = Choice((), None)
    named = choice_with_preset(nobody, chosen.preset, left, chosen.project)
    return named.is_direct


def _others(qt: Qt) -> list[Qt]:
    """Return the Qts in `~/Qt` beside this one, the newest first."""
    return [other for other in installed_qts(Path.home()) if not other.is_same(qt)]

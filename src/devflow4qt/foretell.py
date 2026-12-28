"""What a dry run says in the place of a result, and what it cannot know."""

from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Final

from devflow4qt.output import Output
from devflow4qt.presets import read_files
from devflow4qt.process import Command
from devflow4qt.qt import Named

UNKNOWN_FOLDER: Final = "FOLDER"


def foretell(
    what: str, qt: Named | None, named: Sequence[Named], task: str, output: Output
) -> str:
    """Say what only a real run can find out about the Qt and the commands.

    Args:
        what: What is built, for messages.
        qt: The Qt that CMake has to take; None when that is open.
        named: The names of a Qt that count then; CMake can also take none of them.
        task: What a real run would do after configuring, as `Steps.task` has it.
        output: Where the notices go.

    Returns:
        The last line of the dry run.
    """
    if qt is None and named:
        names = " or ".join(dict.fromkeys(map(str, named)))
        output.unknown(f"whether CMake takes {names} for {what}")
    elif qt is None:
        output.unknown(
            f"whether there is a Qt that fits, and which one CMake takes for {what}"
        )
    if output.verbose:
        output.unknown("the status and duration of each command")
    # The project can still do without this Qt, so nothing is said about the build.
    with_qt = f" with {qt.qt}" if qt else ""
    return (
        f"a real run would configure {what}{with_qt}{task}; "
        "this dry run has changed nothing"
    )


def tell_unknown_preset(name: str, commands: Sequence[Command], output: Output) -> None:
    """Say that the preset of a run cannot be known before CMake is installed.

    The commands are only told, not printed as those that can be pasted: without its
    folder, a preset can make its files beside the sources.

    Args:
        name: The name that the user has chosen.
        commands: The commands of a real run, with `UNKNOWN_FOLDER` as the folder.
        output: Where the notice goes.
    """
    output.unknown(
        f"whether the project has a preset {name!r} for this computer, and its folder "
        "and variables, because this dry run has no CMake to ask; with this folder in "
        "the place of "
        f"{UNKNOWN_FOLDER}, a real run then starts: "
        f"{' && '.join(command.text() for command in commands)}"
    )


def tell_unknown_own_preset(
    name: str, commands: Sequence[Command], output: Output
) -> None:
    """Say the same about a build of the command itself, whose folder is known.

    Args:
        name: The name of the build, and of a preset that would count for it.
        commands: The commands of a real run without such a preset.
        output: Where the notice goes.
    """
    output.unknown(
        f"whether the project has a preset {name!r} for this computer, and its "
        "variables, because this dry run has no CMake to ask; a real run then starts "
        "these commands, the first one with what the preset leaves open: "
        f"{' && '.join(command.text() for command in commands)}"
    )


def tell_unknown_program(output: Output) -> None:
    """Say that nobody knows yet whether the build program can be asked to print less."""
    output.unknown(
        "whether the command that builds ends with -- --quiet, which leaves out the "
        "progress of Ninja"
    )


def presets_in_files(
    name: str, builds: Collection[str], project: Path, output: Output
) -> list[str] | None:
    """Return the presets of a project for messages, before CMake is installed.

    Args:
        name: The name that the user has chosen.
        builds: The names of the builds of the tool.
        project: The folder of the project.
        output: Where a notice goes.

    Returns:
        Their names in quotes; None when one of them can have the chosen name, which only
        CMake can say.

    Raises:
        ToolError: A file with presets cannot be read or is no valid JSON.
    """
    names, has_includes = read_files(project)
    if name in names or (has_includes and name not in builds):
        return None
    if has_includes:
        output.unknown(
            f"whether an included file has a preset {name!r} for this computer, which "
            "would count instead of the build that the tool defines, because this "
            "dry run has no CMake to ask"
        )
        return []
    return [f'"{known}"' for known in names]

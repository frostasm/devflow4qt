"""The commands of the tool that a message offers, for the shell of the user."""

import argparse
import shlex
from pathlib import Path

from devflow4qt.build_choice import DEFAULT_BUILD, Build
from devflow4qt.defines import define_options
from devflow4qt.folder import is_disposable
from devflow4qt.output import COMMAND


def suggest(arguments: argparse.Namespace, **changes: object) -> str:
    """Return the command line of a run for a message, with some options changed.

    Paths stay as the user has written them, so the line fits the folder where the user
    is. `--dry-run` is left out: whoever pastes the line wants the build.

    Args:
        arguments: The options of the run.
        changes: New values of options by their names in `arguments`.
    """
    options = argparse.Namespace(**{**vars(arguments), **changes})
    words = [COMMAND, options.command]
    if options.project is not None:
        words += _option("--project", str(options.project))
    if options.preset != DEFAULT_BUILD:
        words += _option("--preset", options.preset)
    if options.qt_path is not None:
        words += _option("--qt-path", str(options.qt_path))
    words += define_options(options.defines)
    if options.jobs is not None:
        words += ["--jobs", str(options.jobs)]
    if options.verbose:
        words.append("--verbose")
    return shlex.join(words)


def _option(name: str, value: str) -> list[str]:
    """Return an option; as one word when its value looks like an option itself."""
    return [f"{name}={value}"] if value.startswith("-") else [name, value]


def remove_and(chosen: Build, command: str) -> str | None:
    """Return the line that removes a build folder and then runs a command.

    Args:
        chosen: What is built, and in which folder.
        command: What follows, for the folder where the user is.

    Returns:
        The line; None when the tool may not show one that removes this folder.
    """
    folder, project = chosen.folder, chosen.project
    if not is_disposable(folder, project):
        return None
    if Path.cwd().samefile(project):
        folder = chosen.place
    return f"rm -r {shlex.quote(str(folder))} && {command}"


def way_to_another_folder(chosen: Build) -> str:
    """Return what helps when a build folder must be neither used nor removed."""
    if chosen.preset:
        return f"give the preset {chosen.preset.name!r} another binaryDir"
    return "move that folder away"

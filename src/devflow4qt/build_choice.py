"""What a run builds: a preset of the project, or a build of the tool."""

import os
import shlex
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from devflow4qt.defines import values_of
from devflow4qt.folder import BUILDS
from devflow4qt.foretell import presets_in_files
from devflow4qt.output import Output, Status, ToolError, listed, shown
from devflow4qt.presets import Preset, ask_preset, list_presets
from devflow4qt.process import Value, Variable

DEFAULT_BUILD: Final = "dev"
# The build of the tool whose programs report their errors while they run.
_SANITIZED_BUILD: Final = "asan"
# The builds that the tool sets up itself, with their build types.
_BUILD_TYPES: Final = {
    DEFAULT_BUILD: "Debug",
    "release": "Release",
    _SANITIZED_BUILD: "Debug",
}

# It names the generator in the environment and in the cache.
GENERATOR: Final = "CMAKE_GENERATOR"
NINJA_GENERATOR: Final = "Ninja"
# With them a folder begins that CMake would take for an option or for a home folder.
_MISREAD: Final = ("-", "~")
# The variable of the environment with more folders where CMake looks for programs.
_PROGRAM_FOLDERS: Final = "CMAKE_PROGRAM_PATH"


@dataclass(frozen=True)
class Build:
    """What a run builds.

    Attributes:
        project: The folder of the project.
        place: The build folder as CMake gets it, from the folder of the project;
            absolute when it is outside of it, or when CMake would misread its name.
        build_type: The build type of a new folder; empty with a preset, which counts
            as it is.
        preset: The preset of the project; None for a build of the tool.
        variables: The variables that configuring gets besides those of the caller.
        tool_build: The name of the build of the tool; empty with a preset.
    """

    project: Path
    place: Path
    build_type: str = ""
    preset: Preset | None = None
    variables: Mapping[str, Value] = field(default_factory=dict)
    tool_build: str = ""

    @property
    def folder(self) -> Path:
        """The build folder as an absolute path."""
        return self.project / self.place

    @property
    def is_sanitized(self) -> bool:
        """Whether its programs have to report their errors while they run."""
        return self.tool_build == _SANITIZED_BUILD


def choose_build(
    name: str, project: Path, cmake: Path, ninja: Path, output: Output
) -> Build | None:
    """Return the preset of the project with this name, or else the build of the tool.

    Args:
        name: The name that the user has chosen.
        project: The folder of the project.
        cmake: The program CMake, which a dry run may not have installed.
        ninja: The Ninja of the tool.
        output: Where the notices go, and the message of CMake when it fails.

    Returns:
        The build; None when only CMake can say whether there is such a preset, and a
        dry run has not installed it.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: There is no such build, or the presets or this one are wrong.
    """
    variables = variables_for_presets(ninja)
    origin = "the default" if name == DEFAULT_BUILD else "named by --preset"
    is_there = cmake.exists()
    preset = None
    if is_there:
        preset = ask_preset(cmake, project, name, variables, output)
    if preset:
        if preset.untold:
            output.notice(
                "the printed commands of CMake and CTest that follow the one for "
                "configuring leave out "
                f"{', '.join(preset.untold)} of the preset {name!r}, because it is not "
                "certain which variables of the caller are in the values; set them "
                "yourself when you paste one"
            )
        place = preset.folder
        if place.is_relative_to(project):
            relative = place.relative_to(project)
            place = place if str(relative).startswith(_MISREAD) else relative
        output.detail(f"preset {name!r} in {shown(place)} ({origin})")
        return Build(project, place, preset=preset, variables=variables)
    lines = (
        list_presets(cmake, project, variables, output)
        if is_there
        else presets_in_files(name, _BUILD_TYPES, project, output)
    )
    if lines is None:
        return None
    presets = ", ".join(map(shown, lines))
    if name not in _BUILD_TYPES:
        choice = f"choose one of {', '.join(_BUILD_TYPES)}"
        if presets:
            choice += f", or a preset of the project: {presets}"
        raise ToolError(f"there is no build {name!r}; {choice}", Status.WRONG)
    if presets and name == DEFAULT_BUILD:
        output.notice(
            f"no preset of the project is named {name}, so this is the build {name} "
            f"that the tool defines, a {_BUILD_TYPES[name]} build; choose a preset with "
            f"--preset: {presets}"
        )
    place = Path(BUILDS, name)
    output.detail(
        f"no preset; the build {name} that the tool defines, in {place} ({origin})"
    )
    return Build(project, place, _BUILD_TYPES[name], tool_build=name)


def tell_values_for_one_run(
    chosen: Build, defines: Iterable[str], output: Output
) -> None:
    """Name the variables of this run that its preset sets to another value.

    Args:
        chosen: What is built.
        defines: The `-D` of this run.
        output: Where the notice goes.
    """
    if not chosen.preset:
        return
    of_preset = chosen.preset.values
    options = [
        shlex.quote(f"-D{name}")
        for name, value in values_of(defines).items()
        if of_preset.get(name, value) != value
    ]
    if not options:
        return
    count, them = ("counts", "it") if len(options) == 1 else ("count", "them")
    output.notice(
        f"{listed(options)} {count} for this run only, because the preset "
        f"{chosen.preset.name!r} sets {them} in every run"
    )


def variables_for_presets(ninja: Path) -> dict[str, Value]:
    """Return the variables that give a preset without a generator the Ninja of the tool.

    CMake gets the same ones in every run, because a preset can use them, such as for the
    name of its folder. They change nothing for a preset with a generator.
    """
    variables: dict[str, Value] = {}
    if not os.environ.get(GENERATOR):
        variables[GENERATOR] = (NINJA_GENERATOR,)
    if os.environ.get(_PROGRAM_FOLDERS):
        variables[_PROGRAM_FOLDERS] = (f"{ninja.parent}:", Variable(_PROGRAM_FOLDERS))
    else:
        variables[_PROGRAM_FOLDERS] = (str(ninja.parent),)
    return variables

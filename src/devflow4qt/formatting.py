"""The command `format`: format the source files of a project."""

import argparse
from pathlib import Path
from typing import Final

from devflow4qt.output import COMMAND, Output

SUMMARY: Final = "format the C, C++ and CMake files of the project"

# The help of the command, beside its options.
DESCRIPTION: Final = """\
Format the C, C++ and CMake files of a project, as its settings say.

clang-format formats C and C++, and gersemi formats CMake. The tool installs
with uv what a run needs of them. It needs neither Qt nor a compiler nor CMake.

Without a PATH these files below the folder of the project count, when git
tracks them or would add them:
  C and C++  .c .cc .cpp .cxx .C .h .hh .hpp .hxx .inl .ipp .tpp .ixx .cppm
  CMake      CMakeLists.txt .cmake
QML files do not count yet.

A file is formatted only when the settings of its formatter are in its folder
or in one above it, up to the root of the git work tree: .clang-format or
_clang-format for C and C++, and .gersemirc, which can be empty, for CMake.

Files of others that git tracks count too. To leave a folder out, put a
.clang-format with "DisableFormat: true" and a .gersemirc with
"disable_formatting: true" into it.

A file is written only when it changes, and is then replaced as a whole. Do not
edit files meanwhile: what an editor saves in the moment of the replacement is
lost.

Standard output has the path of each changed file, and nothing else. The exit
status is 0 also when files have changed. It is 1 when a file could not be
formatted; the others are formatted all the same. --dry-run is no check: it
ends with 0 also when files would change."""
EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} format
      format the files of the project
  {COMMAND} format CMakeLists.txt src
      format this file, and the files of the project below the folder src
  git diff -z --name-only --relative HEAD | xargs -0 {COMMAND} format --
      format the files that differ from the last commit, without new ones that
      git does not track yet
  {COMMAND} format --dry-run
      print the paths of the files that would change, and change nothing
"""


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments that only this command has."""
    parser.add_argument(
        "paths",
        metavar="PATH",
        nargs="*",
        help="a file to format, or a folder whose files of the project are formatted; "
        "one that begins with a dash stands behind --, and with -- and no PATH "
        "nothing is formatted (default: the files of the project)",
    )


def format_sources(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    """Format the files of the project, or those that the user has named.

    Args:
        arguments: The options, and in `paths` the named files and folders; None for the
            whole project.
        project: The folder of the project.
        output: Where the commands, the notices and the result go.

    Returns:
        The last line.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: A path or a setting is wrong, something is missing, or a file could not
            be formatted.
    """
    if arguments.paths is not None and not arguments.paths:
        return "no file is named, so there is nothing to format"
    raise NotImplementedError

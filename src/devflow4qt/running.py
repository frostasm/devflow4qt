"""The command `run`: build a project and start a program of it."""

import argparse
import shlex
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final, NoReturn, override

from devflow4qt import build
from devflow4qt.build import Ready, Steps, make
from devflow4qt.build_choice import Build
from devflow4qt.cmake import Executable, Model
from devflow4qt.names import MOST_LISTED, similar, some
from devflow4qt.output import COMMAND, Output, Status, ToolError, shown
from devflow4qt.process import Command, become
from devflow4qt.qt import real_path
from devflow4qt.suggest import Arguments, offered, suggest

SUMMARY: Final = "build the project and start a program of it"

# The help of the command, beside its options.
DESCRIPTION: Final = f"""\
Build a Qt 6 project as "build" does, and start a program of it.

It builds the default target and the program, also a program that is not part
of this target. When configuring or the build fails, no program starts. The
options for the build are those of "build", whose help says more about build
folders and the choice of a Qt.

A NAME is the name of a target in CMake that is a program, which can differ
from the name of its file. Without a NAME the only program of the project
starts, also when it is a test. With several programs the command configures
the build folder, names at most {MOST_LISTED} of them and ends with 2, without a build:
this is also the way to list them.

A program that an option of the project switches on needs this option once, as
in "run simulator -DWITH_SIMULATOR=ON"; the build folder keeps it.

The options before -- belong to this command. Everything after the first --
goes to the program unchanged, also what looks like an option.

The program starts in the current folder, as if you had typed its path there,
with your variables and your terminal. It does not get the environment of a
preset, which is for configuring and building: set such a variable in front of
the command. The same holds for QT_QPA_PLATFORM=offscreen on a computer
without a display, which only the tests of "test" get by themselves.

The command ends only when the program ends, and then with its status. All that
is printed before the program starts goes to standard error, so standard output
has only what the program prints.

In the build asan a finding names the file and the line. One of undefined
behavior is only a message, and the program can still end with 0. With
UBSAN_OPTIONS=halt_on_error=1 in front of the command, the program ends at its
first finding."""
EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} run
      build the project in build/dev and start its only program
  {COMMAND} run app -- --input 'my notes.txt'
      start the program app, and give it these two arguments
  {COMMAND} run >data.json
      save what the program prints in data.json, and nothing of the build
  QT_QPA_PLATFORM=offscreen {COMMAND} run
      start a program with windows on a computer without a display
  UBSAN_OPTIONS=halt_on_error=1 {COMMAND} run --preset asan
      stop at the first finding of undefined behavior
  {COMMAND} run --dry-run app
      print the commands, and change nothing
"""

# The target of all generators with one build type that is built when none is named.
_DEFAULT_TARGET: Final = "all"
_BEHIND_DASHES: Final = "arguments of the program stand after --"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments that only this command has, and those of `build`."""
    parser.add_argument(
        "names",
        metavar="NAME",
        nargs="?",
        default=(),
        help="the program to start, by the name of its target "
        "(default: the only program of the project)",
    )
    parser.add_argument(
        "behind",
        metavar="-- ARGUMENT",
        nargs="*",
        default=(),
        help="the arguments of the program, all that stands after the first -- "
        "(default: none)",
    )
    build.add_arguments(parser)


def run(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    """Build the project and become its program; a dry run only prints how.

    Args:
        arguments: The name, the options and the arguments of the program.
        project: The folder of the project.
        output: Where the commands and notices go.

    Returns:
        The last line of a dry run. A real run does not return.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: As for `build()`, or there is no such program, or the system refuses to
            start it.
    """
    # Read before a build step can remove it.
    here = Path.cwd()
    folder = None if here.samefile(project) else here
    return make(
        arguments, project, output, _Steps(Arguments.of(arguments), folder, output)
    )


class _Steps(Steps):
    """What `run` adds to a build: the question which program is meant, and its start."""

    task: str = " and, if it finds the program, build and start it"

    def __init__(self, given: Arguments, folder: Path | None, output: Output) -> None:
        """Take what the run has been given.

        Args:
            given: The arguments of the run.
            folder: The current folder; None when it is that of the project.
            output: Where the commands and notices go.
        """
        self._given = given
        self._folder = folder
        self._output = output
        self._program: Executable | None = None  # chosen after configuring

    @override
    def targets(self, chosen: Build, model: Model | None) -> Sequence[str]:
        if self._output.dry_run or model is None:
            self._program = _last_program(self._given, model)
        else:
            self._program = _chosen_program(self._given, chosen, model)
        if self._program is None:
            self._tell_unknown_start()
            return ()
        return (_DEFAULT_TARGET, self._program.name)

    @override
    def after_building(self, ready: Ready) -> str:
        if self._program is not None:
            self._tell_other_builds(self._program, ready)
            if not self._output.dry_run:
                self._become(self._program, ready)
            self._output.command(self._how_to_start(self._program, ready)[1])
        return ready.last

    @override
    def foretell(self, building: Command, build_type: str | None) -> Sequence[Command]:
        self._tell_unknown_start()
        return ()

    def _tell_unknown_start(self) -> None:
        """Say in a dry run that nobody can tell yet which program starts."""
        # A name that CMake has not confirmed must not get into a command: the line
        # with `--target install` would install the project.
        self._output.unknown(
            "which program starts, and the --target with its name in the command "
            "that builds"
        )

    def _tell_other_builds(self, program: Executable, ready: Ready) -> None:
        """Say that a file outside of the build folder can be that of another build.

        It depends on the generator, the linker and the version of CMake whether CMake
        sees this and links the program again.
        """
        chosen = ready.chosen
        # A folder in it can be a link to one that several builds have.
        if not real_path(program.path).is_relative_to(real_path(chosen.folder)):
            self._output.notice(
                f"the file of the program {program.name!r} is outside of "
                f"{shown(chosen.place)}, so another build can have written it; give each "
                "build a RUNTIME_OUTPUT_DIRECTORY of its own"
            )

    def _become(self, program: Executable, ready: Ready) -> NoReturn:
        """Say what was built, and let the process of the tool become the program."""
        self._output.last(ready.last)
        args, line = self._how_to_start(program, ready)
        become(args, line, self._output)

    def _how_to_start(
        self, program: Executable, ready: Ready
    ) -> tuple[Sequence[str], str]:
        """Return how the program starts, as arguments and as the line to print.

        With `--verbose` it also says why it is this program.
        """
        is_named = bool(self._given.names)
        reason = "named in the command" if is_named else "the only one of the project"
        self._output.detail(f"program {program.name!r} ({reason})")
        path = _typed(program.path, ready.chosen.project, self._folder)
        args = (path, *self._given.behind)
        return args, _line(args, self._folder)


def _meant(given: Arguments, programs: Sequence[Executable]) -> Executable | None:
    """Return the program with the given name, or the only one, if it can be built."""
    if given.names:
        programs = [program for program in programs if program.name in given.names]
    if len(programs) == 1 and _possible([programs[0].name]):
        return programs[0]
    return None


def _possible(names: Sequence[str]) -> list[str]:
    """Return the names that CMake takes for a target in `--target`, not for an option."""
    return [name for name in names if not name.startswith("-")]


def _last_program(given: Arguments, model: Model | None) -> Executable | None:
    """Return the program of a dry run, as far as the last configuring tells it.

    Args:
        given: The arguments of the run.
        model: What CMake has generated then; None when the folder does not say it.
    """
    # A -D of this run can switch programs on and off.
    if model is None or given.defines:
        return None
    return _meant(given, model.programs)


def _chosen_program(given: Arguments, chosen: Build, model: Model) -> Executable:
    """Return the program with the given name, or the only one.

    Args:
        given: The arguments of the run.
        chosen: What is built.
        model: What CMake has generated.

    Raises:
        ToolError: There is no such program, or without a name more than one, or CMake
            cannot build it by its name.
    """
    if program := _meant(given, model.programs):
        return program
    raise _no_such_program(given, chosen, model)


def _no_such_program(given: Arguments, chosen: Build, model: Model) -> ToolError:
    """Return the end of a run that has no program to start, with those that there are.

    Args:
        given: The arguments of the run.
        chosen: What is built.
        model: What CMake has generated.
    """
    # A user wants one that is installed rather than a test.
    programs = sorted(model.programs, key=lambda it: (not it.is_installed, it.name))
    names = [program.name for program in programs]
    # It is told because another build can have other programs.
    of_type = f"for the build type {shown(model.build_type)}"
    if not names:
        where = f"in {shown(chosen.place)}"
        if model.build_type:
            where = f"{of_type} {where}"
        text = (
            f"the project has no program {where}; "
            "an option of the project can switch programs on"
        )
        if given.names:  # the name can be an argument
            text += f"; {_BEHIND_DASHES}"
        return ToolError(text, Status.WRONG)
    if not _possible(names):
        return ToolError(
            f"CMake would take the name {names[0]!r} of a program for an option; "
            "rename its target",
            Status.WRONG,
        )
    if given.names:
        text, names = _wrong_name(given.names[0], names)
    else:
        text = f"the project has the programs {some(names)}; name one of them"
    if model.build_type:
        text = f"{of_type}, {text}"
    line = suggest(replace(given, names=_possible(names)[:1]))
    return ToolError(f"{text}{offered(line)}", Status.WRONG)


def _wrong_name(name: str, names: list[str]) -> tuple[str, list[str]]:
    """Say that no program has a name; return the text and the names that can be meant.

    Args:
        name: The name.
        names: Those of all programs, one or more.
    """
    alike = similar(name, _possible(names))
    there = f"the project has {some(names)}"
    if alike:
        there = f"similar: {', '.join(map(repr, alike))}"
    text = (
        f"no program has the name {name!r} ({there}), and {_BEHIND_DASHES}; "
        "start one by its name"
    )
    return text, alike or names


def _typed(program: Path, project: Path, folder: Path | None) -> str:
    """Return the path of a program as a user types it.

    Args:
        program: The path of its file, from the root.
        project: The folder of the project.
        folder: The current folder; None when it is that of the project.
    """
    if folder is not None or not program.is_relative_to(project):
        return str(program)
    path = str(program.relative_to(project))
    # A shell would look for it in PATH, or take it for the value of a variable.
    return f"./{path}" if "/" not in path or "=" in path else path


def _line(args: Sequence[str], folder: Path | None) -> str:
    """Return the line that starts a program from the folder of the project.

    Args:
        args: The program and its arguments.
        folder: Where it starts; None for the folder of the project.
    """
    line = shlex.join(args)
    return line if folder is None else f"(cd {shlex.quote(str(folder))} && {line})"

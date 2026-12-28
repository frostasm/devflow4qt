"""Command-line interface."""

import argparse
import contextlib
import difflib
import itertools
import platform
import sys
import textwrap
from collections.abc import Callable, Mapping, Sequence
from importlib.metadata import metadata, version
from pathlib import Path
from typing import Any, Final, NamedTuple, NoReturn, Self, cast, override

from devflow4qt import build, checking, formatting, hooking, running, testing
from devflow4qt.output import (
    COMMAND,
    LostOutputError,
    Output,
    PassingError,
    Status,
    Stopped,
    ToolError,
    allow_fallback,
    keep_output,
    open_streams,
    shown,
    write,
)
from devflow4qt.process import stop_by_signals, stop_if_asked
from devflow4qt.project import find_project, folder_argument
from devflow4qt.suggest import Arguments, suggest

DISTRIBUTION: Final = "devflow4qt"
# The system that the tool was tested on, as `platform` names it.
_TESTED_SYSTEM: Final = ("Linux", "x86_64")

# The statuses mean the same in every command (adr-0002).
_STATUSES: Final = """\
exit status:
  0  done
  1  it failed, or it was stopped
  2  wrong arguments or settings
  3  something is missing, such as uv, a compiler or a Qt that fits; the
     output says how to get it
"""
# Said below them by a command that starts a program of the project.
_STATUS_OF_PROGRAM: Final = """\
  after the start of the program, the status is that of the program
"""
_ABOUT: Final = """\
It installs CMake, Ninja, clang-format, gersemi and clang-tidy when it needs
them, with uv into ~/.local/share/devflow4qt, or below XDG_DATA_HOME, and
prints the commands that install, build and test. It builds in the folder
build/ of a project. Only check and hook empty build folders, their own ones
in build/check and build/pre-push. The tool never removes a build folder:
delete one that you do not need any more."""
_EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} build
      configure the project and build it, as a Debug build in build/dev
  {COMMAND} test
      build the project there and run all its tests
  {COMMAND} run
      build the project there and start its program
  {COMMAND} format
      format its C, C++ and CMake files
  {COMMAND} check
      run all checks that the project switches on, in new builds
  {COMMAND} hook pre-push
      look with clang-tidy only at new lines; its help says how git starts
      this in every push, and format in every commit
  {COMMAND} build --help
      every option of build
"""

# What decides about the number of jobs without `--jobs`.
_JOBS: Final = "as CMake and CTest decide"
_JOBS_OF_CLANG_TIDY: Final = (
    f"{_JOBS}, and for clang-tidy the value of CMAKE_BUILD_PARALLEL_LEVEL or the number "
    "of processors"
)

# The short option of argparse for the help.
_HELP: Final = "-h"
_DRY_RUN: Final = "--dry-run"
# A word that looks like an option and is none.
_NO_OPTION: Final = "--?"

# A command gets its arguments, its project and the output; it returns the last line.
type Handler = Callable[[argparse.Namespace, Path, Output], str]
COMMANDS: Mapping[str, Handler] = {
    "build": build.build,
    "test": testing.test,
    "run": running.run,
    "check": checking.check,
    "format": formatting.format_sources,
    "hook": hooking.hook,
}


class Own(NamedTuple):
    """What the parser of a command has besides what all of them share."""

    summary: str  # its line in the help of the tool
    add_arguments: Callable[[argparse.ArgumentParser], None]
    description: str
    examples: str
    has_names: bool = False  # whether it takes any words, such as names of tests
    # Whether one of these words can begin with a dash, and then stands behind `--`.
    has_dashes: bool = True
    # Whether it takes one NAME, and gives what stands behind `--` to a program.
    starts_program: bool = False
    # Whether it takes any paths. An empty list behind `--` differs from none at all.
    has_paths: bool = False
    # What decides without `--jobs`; None for a command that does not take it.
    jobs: str | None = _JOBS
    # Whether standard output is its result, so that no line of the tool may get there.
    has_result: bool = False


OWN: Mapping[str, Own] = {
    "build": Own(build.SUMMARY, build.add_arguments, build.DESCRIPTION, build.EXAMPLES),
    "test": Own(
        testing.SUMMARY,
        testing.add_arguments,
        testing.DESCRIPTION,
        testing.EXAMPLES,
        has_names=True,
    ),
    "run": Own(
        running.SUMMARY,
        running.add_arguments,
        running.DESCRIPTION,
        running.EXAMPLES,
        starts_program=True,
    ),
    "check": Own(
        checking.SUMMARY,
        checking.add_arguments,
        checking.DESCRIPTION,
        checking.EXAMPLES,
        has_names=True,
        has_dashes=False,
        jobs=_JOBS_OF_CLANG_TIDY,
    ),
    "format": Own(
        formatting.SUMMARY,
        formatting.add_arguments,
        formatting.DESCRIPTION,
        formatting.EXAMPLES,
        has_paths=True,
        jobs=None,
        has_result=True,
    ),
    "hook": Own(
        hooking.SUMMARY,
        hooking.add_arguments,
        hooking.DESCRIPTION,
        hooking.EXAMPLES,
        jobs=_JOBS_OF_CLANG_TIDY,
    ),
}


class _Word(str):
    """A word of the command line that knows its place.

    argparse hands on the words that belong to no option as they are, but it does not say
    where they stood, and the same word can stand in several places.
    """

    __slots__ = ("place",)
    place: int

    def __new__(cls, text: str, place: int) -> Self:
        word = super().__new__(cls, text)
        word.place = place
        return word


class Parser(argparse.ArgumentParser):
    """A parser of the tool: no shortened options, and errors as the tool says them."""

    def __init__(self, **options: Any) -> None:  # noqa: ANN401 - passed on as it is
        """Take the options of `argparse.ArgumentParser`."""
        super().__init__(
            allow_abbrev=False,
            formatter_class=argparse.RawDescriptionHelpFormatter,
            **options,
        )
        self.commands: dict[str, Parser] = {}
        self.has_names = False
        self.has_dashes = True
        self.starts_program = False
        self.has_paths = False
        self.has_result = False

    @override
    def error(self, message: str) -> NoReturn:
        """Print the usage and the last line, and end with the status for arguments."""
        self.print_usage(sys.stderr)
        Output().last(f"{message}; see {self.prog} --help")
        self.exit(Status.WRONG)

    @override
    def _print_message(self, message: str, file: Any = None) -> None:
        """Write the help, the version or the usage; argparse hides a failure of it."""
        write(file or sys.stderr, message)

    @override
    def _parse_optional(self, arg_string: str) -> Any:
        """Know `-h` only alone: argparse prints the help also for `-host`."""
        is_longer = arg_string.startswith(_HELP) and arg_string != _HELP
        return super()._parse_optional(_NO_OPTION if is_longer else arg_string)

    def refuse_early_option(self, arguments: Sequence[str]) -> None:
        """End when something stands before the command that is no option of the tool."""
        early = list(itertools.takewhile(lambda text: text.startswith("-"), arguments))
        name = next((text for text in arguments if text in self.commands), None)
        # The help and the version win over whatever follows them.
        if name is None or any(self._knows(argument) for argument in early):
            return
        command = self.commands[name]
        for argument in early:
            if option := command._similar_option(argument):
                value = command._option_string_actions[option].metavar or ""
                example = f"{command.prog} {option} {value}".rstrip()
                command.error(f"{argument} belongs after the command, as in {example}")
        if early:
            self.error(
                f"{shown(early[0])} in front of {name} is no option of {COMMAND}"
            )

    def refuse(self, unknown: Sequence[str], given: argparse.Namespace) -> NoReturn:
        """End because of arguments that the parser does not know.

        Args:
            unknown: These arguments.
            given: The run as it is meant when they are for the program that it starts.
        """
        similar = list(filter(None, map(self._similar_option, unknown)))
        hints = [f"did you mean {similar[0]}?"] if similar else []
        if self.starts_program:
            # The run is corrected, so whoever wanted to change nothing still does.
            dry_run = given.dry_run or _DRY_RUN in similar
            line = suggest(Arguments.of(given), dry_run=dry_run)
            example = f", as in {line}" if line.isprintable() else ""
            hints.append(f"arguments of the program stand after --{example}")
        elif (self.has_names or self.has_paths) and self.has_dashes and not similar:
            word = "NAME" if self.has_names else "PATH"
            hints.append(f"a {word} that begins with a dash stands behind --")
        hint = f" ({' '.join(hints)})" if hints else ""
        self.error(f"unrecognized arguments: {shown(' '.join(unknown))}{hint}")

    def _knows(self, option: str) -> bool:
        return option in self._option_string_actions

    def _similar_option(self, argument: str) -> str | None:
        """Return the option that an argument is, begins or resembles."""
        wanted = argument.partition("=")[0].lstrip("-")
        if not argument.startswith("-") or not wanted:
            return None
        if self._knows(short := argument[:2]):  # as `-j`, also in `-j2`
            return short
        # Without the dashes, which would make every two short options look alike.
        options = {
            option.removeprefix("--"): option
            for option in self._option_string_actions
            if option.startswith("--")
        }
        names = [name for name in options if name.startswith(wanted)]
        names = names or difflib.get_close_matches(wanted, options, n=1)
        return options[names[0]] if names else None


def _job_count(text: str) -> int:
    if text.isdecimal() and int(text) >= 1:
        return int(text)
    raise argparse.ArgumentTypeError(f"N has to be a number of 1 or more, not {text!r}")


def add_common(
    parser: argparse.ArgumentParser,
    *,
    jobs: str | None = _JOBS,
    has_result: bool = False,
) -> None:
    """Add the options that the commands share.

    Args:
        parser: That of a command.
        jobs: As in `Own`.
        has_result: As in `Own`.
    """
    parser.add_argument(
        "--project",
        metavar="FOLDER",
        type=folder_argument,
        help="folder of the project (default: searched from the current folder up, "
        "not below it)",
    )
    if jobs:
        parser.add_argument(
            "-j",
            "--jobs",
            metavar="N",
            type=_job_count,
            help="run at most N jobs at the same time, N of 1 or more "
            f"(default: {jobs})",
        )
    printed = "commands of a real run"
    if has_result:
        printed = "paths of the files that a real run would replace"
    parser.add_argument(
        _DRY_RUN,
        action="store_true",
        help=f"print the {printed} to standard output, and change nothing "
        "(default: off)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="show all that the programs print, also into a pipe or a file, and where "
        "each choice comes from, with the status and duration of each command "
        "(default: off)",
    )


def build_parser() -> Parser:
    """Return the argument parser of the tool, with one for each command.

    The description begins with the project summary from `description` in
    `pyproject.toml`.
    """
    summary = textwrap.fill(metadata(DISTRIBUTION).get("Summary", ""), width=79)
    parser = Parser(
        prog=COMMAND,
        description=f"{summary}\n\n{_ABOUT}",
        epilog=f"{_STATUSES}\n{_EXAMPLES}",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version(DISTRIBUTION)}"
    )
    # `parser` is the one that has the help for what the user has typed.
    parser.set_defaults(command=None, parser=parser)
    commands = parser.add_subparsers(
        dest="command", metavar="COMMAND", help="what to do (default: print this help)"
    )
    for name in COMMANDS:
        own = OWN.get(name)
        statuses = _STATUSES
        if own and own.starts_program:
            statuses += _STATUS_OF_PROGRAM
        chosen = commands.add_parser(
            name,
            help=own.summary if own else None,
            description=own.description if own else None,
            epilog=f"{statuses}\n{own.examples}" if own else None,
        )
        if own:
            own.add_arguments(chosen)
            chosen.has_names = own.has_names
            chosen.has_dashes = own.has_dashes
            chosen.starts_program = own.starts_program
            chosen.has_paths = own.has_paths
            chosen.has_result = own.has_result
            add_common(chosen, jobs=own.jobs, has_result=own.has_result)
        else:
            add_common(chosen)
        chosen.set_defaults(parser=chosen)
        parser.commands[name] = chosen
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the tool; without a command it prints the help.

    Args:
        argv: Arguments without the program name; `None` reads `sys.argv`.

    Returns:
        The exit status. Wrong arguments, `--help` and `--version` raise `SystemExit`.
    """
    open_streams()
    try:
        with stop_by_signals():
            return _run(sys.argv[1:] if argv is None else argv)
    except Stopped as stopped:
        last = f"stopped by {stopped.signal.name}{stopped.text}"
    except ToolError as error:  # the output cannot be written
        last = str(error)
    with contextlib.suppress(Stopped, ToolError):  # it can be told nowhere
        Output().last(last)
    return Status.FAILED


def _run(argv: Sequence[str]) -> Status:
    parser = build_parser()
    # Before the first line: a mistake in the arguments is one of them.
    named = next(
        (parser.commands[word] for word in argv if word in parser.commands), None
    )
    allow_fallback(
        allowed=named is None or not (named.starts_program or named.has_result)
    )
    parser.refuse_early_option(argv)
    argv, behind = _divided(argv, parser)
    arguments, unknown = parser.parse_known_args(
        [_Word(text, place) for place, text in enumerate(argv)]
    )
    if arguments.parser.has_names:
        # argparse knows only the first group of names, and calls the others unknown.
        words = [*arguments.names, *unknown]
        unknown = [word for word in words if word.startswith("-")]
        arguments.names = [*words, *(behind or ())]
    elif arguments.parser.has_paths:
        words = [*arguments.paths, *unknown]
        unknown = [word for word in words if word.startswith("-")]
        # `--` with nothing behind it is an empty list, as `xargs` can give it.
        has_list = bool(words) or behind is not None
        arguments.paths = [*words, *(behind or ())] if has_list else None
    elif arguments.parser.starts_program:
        arguments.names, unknown = _name_and_rest(arguments, unknown)
        arguments.behind = [*unknown, *(behind or ())]
    if unknown:
        arguments.parser.refuse(unknown, arguments)
    if arguments.command is None:
        parser.print_help()
        return Status.DONE
    output = Output(
        verbose=arguments.verbose,
        dry_run=arguments.dry_run,
        starts_program=arguments.parser.starts_program,
    )
    try:
        is_for_program = output.starts_program and not output.dry_run
        if is_for_program or arguments.parser.has_result:
            keep_output()
        last = _start(COMMANDS[arguments.command], arguments, output)
        status = Status.DONE
    except ToolError as error:
        last, status = str(error), error.status
        # What ends a real run too is an answer of a dry run, and no failure of its own.
        is_own = status is Status.WRONG or isinstance(error, LostOutputError)
        if output.dry_run and not is_own:
            what = "a real run would fail"
            if isinstance(error, PassingError):
                what = "this dry run could not find out what a real run does"
            last, status = f"{what}: {error}", Status.DONE
    stop_if_asked()  # what the user has asked for wins over both
    output.last(last)
    return status


def _divided(
    argv: Sequence[str], parser: Parser
) -> tuple[Sequence[str], Sequence[str] | None]:
    """Take what stands behind the first `--` away from argparse.

    It treats `--` differently in different places and versions of Python.

    Args:
        argv: The arguments of the tool.
        parser: The parser of the tool.

    Returns:
        What argparse gets, and the names, the paths or the arguments of a program;
        all arguments and None without `--`, and for a command that has none of these.
    """
    command = parser.commands.get(argv[0]) if argv else None
    is_divided = command and (
        command.has_names or command.starts_program or command.has_paths
    )
    if not is_divided or "--" not in argv:
        return argv, None
    place = argv.index("--")
    return argv[:place], argv[place + 1 :]


def _name_and_rest(
    arguments: argparse.Namespace, unknown: Sequence[str]
) -> tuple[list[str], list[str]]:
    """Tell the name of a program from what may not stand before `--`.

    argparse takes the first word that belongs to no option for the name. Behind an option
    that it does not know, as in `run --file notes.txt`, it can be the value of this one.

    Args:
        arguments: What argparse has understood of a line of `_Word`.
        unknown: What it does not know.

    Returns:
        The name, or nothing without one, and all other words in the order of the user.
    """
    names = [] if arguments.names == () else [arguments.names]
    words = sorted(
        [*names, *arguments.behind, *unknown],
        key=lambda word: cast("_Word", word).place,
    )
    count = 0 if not words or words[0].startswith("-") else 1
    return words[:count], words[count:]


def _start(command: Handler, arguments: argparse.Namespace, output: Output) -> str:
    """Find the project, name it when it is elsewhere, and run the command."""
    try:
        here = Path.cwd()
    except FileNotFoundError as error:
        raise ToolError(
            "the current folder is gone; change into the folder of the project",
            Status.WRONG,
        ) from error
    project = find_project(here, arguments.project)
    is_here = project.samefile(here)
    if output.verbose:
        origin = "the current folder" if is_here else "above the current folder"
        if arguments.project is not None:
            origin = "named by --project"
        output.detail(f"project {shown(project)} ({origin})")
    elif not is_here:
        output.notice(f"project: {shown(project)}")
    _name_untested_system(output)
    return command(arguments, project, output)


def _name_untested_system(output: Output) -> None:
    system, machine = platform.system(), platform.machine()
    if (system, machine) != _TESTED_SYSTEM:
        output.notice(
            f"the tool was not tested on {system} on {machine}, "
            f"only on {' on '.join(_TESTED_SYSTEM)}"
        )

"""Command-line interface."""

import argparse
import contextlib
import difflib
import sys
from collections.abc import Callable, Mapping, Sequence
from importlib.metadata import metadata, version
from pathlib import Path
from typing import Any, Final, NoReturn, override

from devflow4qt.output import COMMAND, Output, Status, Stopped, ToolError, flush

DISTRIBUTION: Final = "devflow4qt"

# A command gets its arguments, its project and the output; it returns the last line.
type Handler = Callable[[argparse.Namespace, Path, Output], str]
COMMANDS: Mapping[str, Handler] = {}


def find_project(start: Path, named: Path | None) -> Path:
    """Return the folder of the project of a command; `project.py` will do it."""
    raise NotImplementedError


class Parser(argparse.ArgumentParser):
    """A parser of the tool: no shortened options, and errors as the tool says them."""

    def __init__(self, **options: Any) -> None:  # noqa: ANN401 - passed on as it is
        """Take the options of `argparse.ArgumentParser`."""
        super().__init__(allow_abbrev=False, **options)

    @override
    def error(self, message: str) -> NoReturn:
        """Print the usage and the last line, and end with the status for arguments."""
        self.print_usage(sys.stderr)
        Output().last(f"{message}; see {self.prog} --help")
        self.exit(Status.WRONG)

    @override
    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        """End the run, also after the help and the version."""
        flush()  # argparse hides a write that fails
        super().exit(status, message)

    def refuse(self, unknown: Sequence[str]) -> NoReturn:
        """End because of arguments that the parser does not know."""
        similar = next(filter(None, map(self._similar_option, unknown)), None)
        hint = f" (did you mean {similar}?)" if similar else ""
        self.error(f"unrecognized arguments: {' '.join(unknown)}{hint}")

    def _similar_option(self, argument: str) -> str | None:
        """Return the long option that an unknown one begins or resembles."""
        wanted = argument.partition("=")[0].lstrip("-")
        if not argument.startswith("-") or not wanted:
            return None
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


def add_common(parser: argparse.ArgumentParser) -> None:
    """Add the options that the commands share."""
    parser.add_argument(
        "--project",
        metavar="FOLDER",
        type=Path,
        help="folder of the project (default: searched from the current folder up)",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        metavar="N",
        type=_job_count,
        help="run at most N jobs at the same time, N of 1 or more "
        "(default: as CMake and CTest decide)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the commands and change nothing (default: off)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="print details and where each choice comes from (default: off)",
    )


def build_parser() -> Parser:
    """Return the argument parser of the tool, with one for each command.

    The description is the project summary from `description` in `pyproject.toml`.
    """
    parser = Parser(
        prog=COMMAND, description=metadata(DISTRIBUTION).get("Summary") or None
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version(DISTRIBUTION)}"
    )
    # `parser` is the one that has the help for what the user has typed.
    parser.set_defaults(command=None, parser=parser)
    if COMMANDS:
        commands = parser.add_subparsers(dest="command", metavar="COMMAND")
        for name in COMMANDS:
            chosen = commands.add_parser(name)
            add_common(chosen)
            chosen.set_defaults(parser=chosen)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the tool; without a command it prints the help.

    Args:
        argv: Arguments without the program name; `None` reads `sys.argv`.

    Returns:
        The exit status. Wrong arguments, `--help` and `--version` raise `SystemExit`.
    """
    try:
        return _run(argv)
    except Stopped as stopped:
        with contextlib.suppress(Stopped):  # the terminal can be gone too
            Output().last(f"stopped by {stopped.signal.name}")
        return Status.FAILED


def _run(argv: Sequence[str] | None) -> Status:
    parser = build_parser()
    arguments, unknown = parser.parse_known_args(argv)
    if unknown:
        arguments.parser.refuse(unknown)
    if arguments.command is None:
        parser.print_help()
        flush()
        return Status.DONE
    output = Output(verbose=arguments.verbose, dry_run=arguments.dry_run)
    try:
        output.last(_start(COMMANDS[arguments.command], arguments, output))
    except ToolError as error:
        output.last(str(error))
        return error.status
    return Status.DONE


def _start(command: Handler, arguments: argparse.Namespace, output: Output) -> str:
    """Find the project, name it when it is elsewhere, and run the command."""
    here = Path.cwd()
    project = find_project(here, arguments.project)
    if not project.samefile(here):
        output.notice(f"project: {project}")
    return command(arguments, project, output)

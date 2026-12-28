"""The command `format`: format the source files of a project."""

import argparse
import os
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import ExitStack
from itertools import chain
from pathlib import Path
from typing import Final, NamedTuple, Self

from devflow4qt.clang_format import ClangFormat
from devflow4qt.formatters import Change, Formatter, Refusal, Result
from devflow4qt.gersemi import Gersemi
from devflow4qt.names import MOST_LISTED, some
from devflow4qt.output import COMMAND, Output, PassingError, ToolError, shown
from devflow4qt.process import stop_if_asked
from devflow4qt.programs import CLANG_FORMAT, GERSEMI, Program, find_programs
from devflow4qt.replacing import replace, why_not
from devflow4qt.sources import (
    Group,
    Language,
    Selection,
    select,
    settings_around,
)
from devflow4qt.temporary import private_folder

SUMMARY: Final = "format the C, C++ and CMake files of the project"

# The help of the command, beside its options.
DESCRIPTION: Final = """\
Format the C, C++ and CMake files of a project, as its settings say.

clang-format formats C and C++, and gersemi formats CMake. The tool installs
them with uv when a run needs them. A project can choose another version: name
it in the group dev of its pyproject.toml, such as "clang-format==18.1.8", and
run uv lock. It needs git, unless you name only files. It needs no Qt, no
compiler and no CMake.

Without a PATH the whole project counts, also when you are in a folder below
it; the PATH . is only the current folder. Of a folder these files count, when
git tracks them or would add them:
  C and C++  .c .cc .cpp .cxx .C .h .hh .hpp .hxx .inl .ipp .tpp .ixx .cppm
  CMake      CMakeLists.txt .cmake
QML files do not count yet.

A formatter takes a file only when its settings are in the folder of the file
or above it, up to the root of the git work tree: .clang-format or
_clang-format for C and C++, such as one with the line BasedOnStyle: LLVM, and
.gersemirc, which can be empty, for CMake. For the CMake functions of the
project .gersemirc can name the files that define them, such as
definitions: [cmake/functions.cmake]

Files of others count too, when git tracks them. To leave a folder out, put a
.clang-format with "DisableFormat: true" and a .gersemirc with
"disable_formatting: true" into it. To leave out single C and C++ files,
name them in a .clang-format-ignore beside your .clang-format; clang-format
knows it from version 18 on.

Only files that change are written, each as a whole. Do not edit files
meanwhile: a save in the moment of the replacement is lost.

Standard output has only the paths of the changed files, and standard error
has the rest. The exit status is 0 also when files have changed, and 1 when a
file could not be formatted; the others still are. format does not check the
code, and --dry-run is no check: it ends with 0 also when files would change
or cannot be formatted."""
EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} format
      format the files of the project
  {COMMAND} format CMakeLists.txt src
      format this file, and the files of the project below the folder src
  {{ git diff -z --name-only --relative --diff-filter=d HEAD; \\
    git ls-files -zo --exclude-standard; }} | xargs -0 {COMMAND} format --
      format the files that differ from the last commit, also new ones that git
      does not ignore; when format fails, xargs ends with 123
  {COMMAND} format --dry-run
      print the paths of the files that would change, and change nothing; this
      needs the formatters, which the first real run on a computer installs
"""

_FORMATTERS: Final = {
    Language.C: CLANG_FORMAT,
    Language.CXX: CLANG_FORMAT,
    Language.CMAKE: GERSEMI,
}
# What each formatter is for, in the order of a run.
_KINDS: Final = {CLANG_FORMAT: "C and C++", GERSEMI: "CMake"}
_NOTHING_CHANGED: Final = "this dry run has changed nothing"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments that only this command has."""
    parser.add_argument(
        "paths",
        metavar="PATH",
        nargs="*",
        help="a file to format, also one that git ignores or that a build has made, or "
        "a folder whose files of the project are formatted; "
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
    with Formatting(project, arguments.paths, output) as formatting:
        formatting.find_programs()
        formatting.check()
        formatted = formatting.format()
    replaced, stayed = _replace_all(formatted.changes, output)
    formatting.tell_left_out()
    formatting.tell_numbers(replaced)
    if last := _outcome(formatted, replaced, stayed, formatting.unknown, output):
        return last
    what = "what was named is left out"
    if arguments.paths is None:
        what = "the settings leave out every file of the project"
    return f"there is nothing to format; {what}"


class Formatted(NamedTuple):
    """What formatting the files of a run would change.

    Attributes:
        looked_at: The number of files, also those that stay as they are and those that
            cannot be formatted, but not those that are left out.
        changes: The files that would change.
        refusals: The files that cannot be formatted.
        versions: The formatters that have looked, such as "clang-format 23.1.8".
    """

    looked_at: int
    changes: tuple[Change, ...]
    refusals: tuple[Refusal, ...]
    versions: tuple[str, ...]


class Formatting:
    """The files of a run, their formatters, and what formatting them would change.

    A run calls `find_programs()`, `check()` and `format()` in this order, and can do other
    things in between. As a context it removes the temporary folder of the formatters at
    the end.

    Attributes:
        unknown: What only a real run can find out, as the end of a sentence about a dry
            run; empty when nothing is open. Known after `find_programs()`.
    """

    def __init__(
        self, project: Path, paths: Sequence[str] | None, output: Output
    ) -> None:
        """Choose the files, and read all settings that can count for them.

        Args:
            project: The folder of the project.
            paths: The files and folders that the user has named; None for the whole
                project. An empty list never comes here.
            output: Where the commands and the notices go.

        Raises:
            Stopped: A signal has asked the tool to stop.
            NoRepositoryError: The files of a folder count, and it is in no repository.
            NoSettingsError: No file of the whole project counts or has settings.
            ToolError: A path is wrong, or git gives no list.
        """
        self._project = project
        self._output = output
        self._selection = select(project, paths, output)
        self._settings = settings_around(self._selection.groups)
        self._groups = _by_formatter(self._selection.groups)
        self._temporary = ExitStack()
        self._programs: list[Program] = []
        self._formatters: list[Formatter] = []
        self._checked: list[Selection] = []
        self._results: list[Result] = []
        self.unknown = ""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._temporary.close()

    @property
    def has_files(self) -> bool:
        """Whether the settings leave a file to format, as far as `check()` could see.

        Without a formatter, in a dry run, nobody can tell that they leave all out. Only
        formatting can show that a formatter gives nothing for any of them.
        """
        return bool(self.unknown) or any(checked.groups for checked in self._checked)

    def find_programs(self) -> None:
        """Find the formatters of the files, and install those that are not there.

        A dry run installs none, and says what it cannot know without one.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: A formatter cannot be found or installed.
        """
        # Without a file that counts, not even the settings for their versions are read.
        needed = (
            find_programs(tuple(self._groups), self._project, self._output)
            if self._groups
            else {}
        )
        self._programs = [
            program for program in needed.values() if _is_there(program, self._output)
        ]
        self.unknown = _unknown_kinds(self._programs, needed)

    def check(self) -> None:
        """Let the formatters look at all settings, before any file is formatted.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: With `Status.WRONG` for settings that a formatter does not accept;
                or there is no place for a temporary folder.
        """
        work = self._temporary.enter_context(private_folder())
        self._formatters = [
            _formatter(program, work, self._output) for program in self._programs
        ]
        self._checked = [
            formatter.check(self._groups[program.name])
            for program, formatter in zip(self._programs, self._formatters, strict=True)
        ]

    def format(self) -> Formatted:
        """Format the files, change nothing in the project, and say what cannot be done.

        Raises:
            Stopped: A signal has asked the tool to stop.
            PassingError: The settings have changed since the files were chosen.
            ToolError: A formatter cannot be started, or its temporary files cannot be
                written.
        """
        self._results = [
            formatter.format(selection.groups)
            for formatter, selection in zip(
                self._formatters, self._checked, strict=True
            )
        ]
        _check_settings(self._settings, settings_around(self._selection.groups))
        _tell_refusals(self._results, self._output)
        return Formatted(
            sum(result.looked_at for result in self._results),
            tuple(chain.from_iterable(result.changes for result in self._results)),
            tuple(chain.from_iterable(result.refusals for result in self._results)),
            tuple(f"{program.name} {program.version}" for program in self._programs),
        )

    def tell_left_out(self) -> None:
        """Say what is left out and why, and pass on the notices of the formatters."""
        _tell_left_out((self._selection, *self._checked, *self._results), self._output)
        for result in self._results:
            for notice in result.notices:
                self._output.notice(notice)

    def tell_numbers(self, replaced: Collection[Path]) -> None:
        """Say for each formatter how many files it has looked at and changes.

        Args:
            replaced: The files that have changed, or that a real run would change.
        """
        changed = "would change" if self._output.dry_run else "changed"
        for program, result in zip(self._programs, self._results, strict=True):
            count = sum(change.original.path in replaced for change in result.changes)
            self._output.last(
                f"{program.name} {program.version}: {_files(result.looked_at)}, "
                f"{count} {changed}"
            )


def _by_formatter(groups: Iterable[Group]) -> dict[str, list[Group]]:
    """Return the groups of each formatter that has some, in the order of a run."""
    found: dict[str, list[Group]] = {name: [] for name in _KINDS}
    for group in groups:
        found[_FORMATTERS[group.language]].append(group)
    return {name: own for name, own in found.items() if own}


def _is_there(program: Program, output: Output) -> bool:
    """Whether a formatter can be asked; a dry run says what it cannot know without it."""
    if not output.dry_run or (program.version and program.path.exists()):
        return True
    reason = (
        "it is not installed yet" if program.version else "its version is not known"
    )
    output.unknown(
        f"which {_KINDS[program.name]} files {program.name} would change, because "
        f"{reason}"
    )
    return False


def _unknown_kinds(asked: Collection[Program], needed: Mapping[str, Program]) -> str:
    """Return what the last line of a dry run says about formatters that are not there."""
    missing = [_KINDS[name] for name, program in needed.items() if program not in asked]
    if not missing:
        return ""
    kind = f"{missing[0]} " if asked else ""  # one of two, or all of them
    return f"only a real run can find out which {kind}files it would format"


def _formatter(program: Program, work: Path, output: Output) -> Formatter:
    if program.name == GERSEMI:
        return Gersemi(program, work, output)
    return ClangFormat(program, output)


def _check_settings(
    before: Mapping[Path, bytes | str], now: Mapping[Path, bytes | str]
) -> None:
    """End a run whose settings have changed, such as by a switch of the branch.

    Some files would have the old form otherwise, or one that they should not have.
    """
    changed = [path for path, content in before.items() if now[path] != content]
    if changed:
        raise PassingError(
            f"{shown(min(changed))} has changed meanwhile; run the command again"
        )


def _tell_refusals(results: Iterable[Result], output: Output) -> None:
    """Say why files cannot be formatted, such as one that cannot be read."""
    refusals = [refusal for result in results for refusal in result.refusals]
    for path, message, line in sorted(refusals, key=lambda one: os.fsencode(one.path)):
        if line:
            output.failure(line, message)
        else:
            output.notice(f"{_shown(path)} cannot be formatted: {message}")


def _replace_all(
    changes: Iterable[Change], output: Output
) -> tuple[set[Path], set[Path]]:
    """Replace the files that change, and print the path of each; a dry run only looks.

    Returns:
        The files that a real run replaces, and those that stay as they are.
    """
    replaced, stayed = set(), set()
    for original, content in sorted(
        changes, key=lambda change: os.fsencode(change.original.path)
    ):
        stop_if_asked()
        path = original.path
        reason = why_not(original) if output.dry_run else replace(original, content)
        if reason is None:
            replaced.add(path)
            output.result(_shown(path))
        else:
            stayed.add(path)
            output.notice(f"{_shown(path)} stays as it is: {reason}")
    return replaced, stayed


def _tell_left_out(parts: Iterable[Selection | Result], output: Output) -> None:
    """Say what is left out, with one notice for each reason."""
    found = defaultdict[str, list[Path]](list)
    for left in chain.from_iterable(part.left_out for part in parts):
        found[left.reason].extend(left.paths)
    for reason, paths in found.items():
        few = len(paths) <= MOST_LISTED
        what = ", ".join(_names(paths)) if few else _files(len(paths))
        output.notice(f"left out: {what}: {reason}")


def _outcome(
    formatted: Formatted,
    replaced: Collection[Path],
    stayed: Collection[Path],
    unknown: str,
    output: Output,
) -> str:
    """Return the last line of a run; empty when there was no file to format.

    Args:
        formatted: What the formatters have found out.
        replaced: The files that have changed, or would.
        stayed: Those that could not be replaced.
        unknown: What only a real run can find out; empty when nothing is open.
        output: Whether it is a dry run.

    Raises:
        ToolError: Files cannot be formatted.
    """
    refused = {refusal.path for refusal in formatted.refusals}
    total = formatted.looked_at
    count = f"{len(replaced)} of {_files(total)}"
    changes_nothing = "; ".join(filter(None, (unknown, _NOTHING_CHANGED)))
    if failed := refused.union(stayed):
        names = some(_names(failed), str)
        if not output.dry_run:
            raise ToolError(f"cannot format {names}; see above; formatted {count}")
        return (
            f"a real run would fail, because it cannot format {names}; it would format "
            f"{count}; {changes_nothing}"
        )
    if replaced and output.dry_run:
        return f"a real run would format {count}; {changes_nothing}"
    if replaced:
        rest = total - len(replaced)
        others = f"; {rest} {'was' if rest == 1 else 'were'} formatted already"
        return f"formatted {count}{others if rest else ''}"
    done = f"{_files(total)} {'is' if total == 1 else 'are'} formatted already"
    if unknown:
        return f"{done}; {changes_nothing}" if total else changes_nothing
    return done if total else ""


def _files(count: int) -> str:
    return f"{count} file{'' if count == 1 else 's'}"


def _names(paths: Iterable[Path]) -> list[str]:
    return [_shown(path) for path in sorted(paths, key=os.fsencode)]


def _shown(path: Path) -> str:
    """Return a path as it is reached from the current folder."""
    return shown(os.path.relpath(path))

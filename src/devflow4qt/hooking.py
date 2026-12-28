"""The command `hook`: what a project starts from the hooks of git."""

import argparse
from collections.abc import Callable, Collection, Iterable, Mapping
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt import check_builds
from devflow4qt.changed_lines import Lines, added_lines
from devflow4qt.check_builds import ignore_hiding_variables
from devflow4qt.clang_tidy import ClangTidy
from devflow4qt.looking import SettingsFiles, named
from devflow4qt.output import COMMAND, Output, ToolError, shown
from devflow4qt.programs import CLANG_TIDY, find_programs
from devflow4qt.pushed import Push, find_push
from devflow4qt.sources import (
    Git,
    Kind,
    NoRepositoryError,
    NoSettingsError,
    git_of,
    select_for,
)
from devflow4qt.suggest import Arguments
from devflow4qt.temporary import private_folder
from devflow4qt.work_tree import check_settings_known, check_work_tree, unknown_files

PRE_PUSH: Final = "pre-push"  # the only hook so far

SUMMARY: Final = "look at the lines of a push with clang-tidy, as a hook of git"

# The help of the command, beside its options.
DESCRIPTION: Final = """\
Look with clang-tidy at the lines of C and C++ that a push brings, and refuse
the push when there is an error in them.

prek and pre-commit start the hook pre-push during "git push". You can start
it by hand too, at any time: then it looks at the files on the disk, also at
what is not committed yet, and refuses nothing. The exit status is 1 when
there is an error.

A line counts when it is new against the newest commits that the remotes have,
as this clone knows them. A .clang-tidy in the folder of a source or above it,
up to the root of the git work tree, switches the hook on, and its
WarningsAsErrors says what is an error; without it every finding is one. When
no line of C or C++ is new, or no check is switched on, nothing is configured,
and the push is not refused.

In a push the files on the disk have to be those of the pushed commit, or the
push is refused: switch to the branch, and put other changes away before.

The project is configured in build/pre-push, and only what the sources need
before they are compiled is built there, such as generated headers. The tool
changes nothing else in the project, and nothing in the repository."""
EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} hook {PRE_PUSH}
      look at the new lines of the files on the disk, such as before a commit
  {COMMAND} hook {PRE_PUSH} --dry-run
      name the files with new lines, and change nothing
"""


class _Changed(NamedTuple):
    """What the look needs to know of the project.

    Task 2.5: `Changed` of `hook_look.py` takes its place.

    Attributes:
        lines: The lines that count, for each changed file.
        settings: The settings files, with their clang-tidy.
        sources: All sources of the project that have settings, each with its file.
    """

    lines: Mapping[Path, Lines]
    settings: SettingsFiles
    sources: Mapping[Path, Path]


class _Looked(NamedTuple):
    """What has come out of the build and the look.

    Attributes:
        used: The sources of the build, and all files that those looked at include.
        last_line: Returns the last line of the run; raises `ToolError` when the push is
            refused.
    """

    used: Collection[Path]
    last_line: Callable[[], str]


class _NothingError(Exception):
    """There is nothing to look at. The text says why, for the last line."""


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments that only this command has."""
    parser.add_argument(
        "names",  # as `Arguments` has them, so that an offered command names the hook
        metavar="HOOK",
        nargs=1,
        choices=(PRE_PUSH,),
        help=f"the hook to start: {PRE_PUSH} (default: none, it has to be named)",
    )
    check_builds.add_arguments(parser)


def hook(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    """Look at the lines of a push, or at those that are new on the disk.

    Args:
        arguments: The options of the command.
        project: The folder of the project.
        output: Where the commands, the notices and the findings go.

    Returns:
        The last line, when the push is not refused.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: The push is refused: there is an error in its lines, the files on the
            disk are not those of its commit, or the hook cannot look at it.
    """
    given = Arguments.of(arguments)
    # Task 2.5: with `LOCAL_TO_GIT` of `folder.py` as the second argument.
    ignore_hiding_variables(output)
    try:
        git = git_of(project, output)
    except NoRepositoryError as error:
        raise ToolError(f"{error}; git init makes it one", error.status) from error
    push = find_push(git)
    try:
        return _run(git, push, given, output)
    except _NothingError as nothing:
        last = f"nothing was looked at{nothing}"
    if push.commit is not None:
        last += f"; prek and pre-commit have named only {shown(push.name)}"
    return last


def _run(git: Git, push: Push, given: Arguments, output: Output) -> str:
    """Do all that follows after the push is known, and return the last line.

    Raises:
        _NothingError: There is nothing to look at.
    """
    lines = _new_lines(git, push, output)
    if output.dry_run:
        for path in lines:
            output.last(f"{named([path])} has new or changed lines")
    is_push = push.commit is not None
    if is_push:
        check_work_tree(git, push, lines)
        check_settings_known(unknown_files(git, git.project), git.project)
    changed = _with_settings(lines, git.project, output)
    looked = _look(changed, push, git.project, given, output)
    if is_push and not output.dry_run:
        check_work_tree(git, push, lines, at_end=True)
        _check_used_known(unknown_files(git, git.project).intersection(looked.used))
    return looked.last_line()


def _new_lines(git: Git, push: Push, output: Output) -> Mapping[Path, Lines]:
    """Return the lines that count.

    Raises:
        _NothingError: There is none.
    """
    if push.is_shallow_end:
        output.notice(
            "all lines of C and C++ count, because this shallow clone has no commit of a "
            "remote to compare with; git fetch --unshallow gets what is missing"
        )
    with private_folder() as folder:
        lines = added_lines(git, push, git.project, folder / "index")
    if not lines:
        place = ""
        if git.project != git.root:
            place = f" in {shown(git.project.relative_to(git.root))}"
        raise _NothingError(
            f": {shown(push.name)} has no new or changed line of C or C++{place}"
        )
    return lines


def _with_settings(
    lines: Mapping[Path, Lines], project: Path, output: Output
) -> _Changed:
    """Find the settings of the sources, and clang-tidy, which says what they mean.

    Raises:
        _NothingError: No check is switched on for what has changed.
        ToolError: With `Status.WRONG` for settings that clang-tidy does not accept; or
            it cannot be found, installed or started.
    """
    try:
        selection = select_for(project, Kind.CLANG_TIDY, output)
    except NoSettingsError as error:
        raise _NothingError(f": {error}") from error
    sources = {
        file: group.settings for group in selection.groups for file in group.files
    }
    others = {path for left_out in selection.left_out for path in left_out.paths}
    # What is no source is a header, or a module: any source can be the one for it.
    has_header = not lines.keys() <= sources.keys() | others
    asked = {
        settings
        for source, settings in sources.items()
        if has_header or source in lines
    }
    who = "source of the project" if has_header else "changed source"
    nothing = _NothingError(
        f" in {named(lines)}: no {who} has a .clang-tidy in its folder or above it that "
        "switches a check on; the line Checks: 'bugprone-*' does that"
    )
    if not asked:
        raise nothing
    program = find_programs((CLANG_TIDY,), project, output)[CLANG_TIDY]
    settings = SettingsFiles(ClangTidy(program, project, output), output)
    changed = _Changed(lines, settings, sources)
    if output.dry_run and not program.path.exists():
        output.unknown(
            f"whether {CLANG_TIDY} accepts the settings, because it is not installed yet"
        )
        return changed
    # All are read now, so that a mistake in one is known before anything is configured.
    has_checks = [settings[path].has_checks for path in sorted(asked)]
    if not any(has_checks):
        raise nothing
    return changed


def _look(
    changed: _Changed, push: Push, project: Path, given: Arguments, output: Output
) -> _Looked:
    """Configure the project, make what the sources need, and look at the lines."""
    raise NotImplementedError("task 2.5: join HookBuild, look_at_changes() and about()")


def _check_used_known(paths: Iterable[Path]) -> None:
    """Refuse a push that would come without some files that were used."""
    if path := min(paths, default=None):
        raise ToolError(
            f"{named([path])} is new, and git neither knows nor ignores it, so the push "
            "would come without this file, which was used here; add it to git and commit "
            "it, or let git ignore it"
        )

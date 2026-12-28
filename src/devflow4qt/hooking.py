"""The command `hook`: what a project starts from the hooks of git."""

import argparse
import os
from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt import check_builds
from devflow4qt.analyzing import JOBS, how_many_at_once
from devflow4qt.at_once import processors
from devflow4qt.changed_lines import Lines, added_lines
from devflow4qt.check_builds import ignore_hiding_variables
from devflow4qt.clang_tidy import ClangTidy
from devflow4qt.folder import LOCAL_TO_GIT
from devflow4qt.hook_build import HookBuild, Made
from devflow4qt.hook_look import Changed, Result, about, look_at_changes, whose
from devflow4qt.looking import SettingsFiles, all_named, named
from devflow4qt.names import counted
from devflow4qt.output import (
    COMMAND,
    Once,
    Output,
    ToolError,
    shown,
)
from devflow4qt.programs import CLANG_TIDY, find_programs
from devflow4qt.pushed import Push, find_push
from devflow4qt.sources import (
    HEADERS,
    IS_MODULE,
    MODULES,
    Git,
    Kind,
    NoRepositoryError,
    NoSettingsError,
    git_of,
    select_for,
)
from devflow4qt.suggest import Arguments
from devflow4qt.temporary import private_folder
from devflow4qt.work_tree import (
    check_settings_known,
    check_work_tree,
    unknown_files,
    unknown_paths,
)

PRE_PUSH: Final = "pre-push"  # the only hook so far

SUMMARY: Final = "look at new lines with clang-tidy, by hand or in each git push"

# The help of the command, beside its options.
DESCRIPTION: Final = """\
Look with clang-tidy at the lines of C and C++ that a push brings, and refuse
the push when there is an error in them. git starts this through prek or
pre-commit, two programs that manage hooks; you can also start it by hand.

To switch it on for a project, write this into .pre-commit-config.yaml in the
root of the git repository. A second hook then formats the files of a commit.
clang-tidy looks at nothing without a .clang-tidy; one in the root with the
line Checks: 'bugprone-*' is enough.

  default_install_hook_types: [pre-commit, pre-push]
  default_language_version:
    python: python3.12
  repos:
    - repo: https://github.com/frostasm/devflow4qt
      rev: TAG-OR-COMMIT
      hooks:
        - id: devflow4qt-format
        - id: devflow4qt-pre-push

rev is the version of devflow4qt: its newest tag, or as long as there is none
the full hash of a commit, such as that of HEAD. This prints them:

  git ls-remote https://github.com/frostasm/devflow4qt

Commit this file, so that everybody gets it. Then install both hooks, once in
each clone:

  uv tool install prek
  prek install

"pre-commit install" does the same, but needs the Python that the file names,
3.12 or newer, on the computer; prek gets one by itself.

A push configures the project, so it needs a Qt: that of build/dev, or one that
CMake finds by itself. "devflow4qt build --qt-path FOLDER" chooses it for both,
once in each clone, such as ~/Qt/6.8.3/gcc_64 for FOLDER.

A project in a folder of the repository, here app, is named in both hooks. For
a second project add both once more, with its folder:

      hooks:
        - id: devflow4qt-format
          args: [--project, app, --]
        - id: devflow4qt-pre-push
          args: [--project, app]

"git commit" then formats the C, C++ and CMake files of the commit, as
"devflow4qt format" does. When a file has changed, the commit is refused: look
at the change, stage it with git add, and commit again.

"git push" then looks at the new lines. A line is new when the newest commits
of the remotes, as this clone knows them, do not have it; in the first push of
a project all lines are new. The push is refused, and the last line that
begins with "devflow4qt:" says why and what helps, when

  - clang-tidy finds an error in a new line, or one with a note there. Every
    finding is an error, unless WarningsAsErrors in .clang-tidy names those
    that are
  - clang cannot read a source that has to be looked at
  - the files on the disk are not those of the pushed commit, because another
    branch is checked out, or a change is not committed (prek and pre-commit
    put away what is not staged, but not in the first push to a remote)
  - a .clang-tidy, a source of the build, or a header that was included is new,
    and neither in git nor ignored by it
  - something is missing, such as a compiler or a Qt

The settings are .clang-format, .gersemirc and .clang-tidy, each in the folder
of a file or above it, up to the root of the repository. A file without them
is left out and refuses nothing, and so is one that the build does not use. A
header is looked at through one source that includes it.

By hand, "devflow4qt hook pre-push" looks at the new lines of the files on the
disk, also at those that are not committed yet. So after a refusal correct the
line, start this until it ends with 0, commit, and push again. Without
devflow4qt in your PATH use prek, which leaves out what is not staged:

  prek run --hook-stage pre-push devflow4qt-pre-push

During a commit and a push, prek and pre-commit can take changes that are not
staged out of your files until the hooks have ended. Do not edit files
meanwhile: what you save can be lost. The output comes only at the end.

The first push of a clone can take minutes, and so can one with many files. A
server can close the connection meanwhile. For ssh these lines in
~/.ssh/config keep it open:

  Host *
    ServerAliveInterval 30

The project is configured in build/pre-push, with the Qt of build/dev and the
preset strict-gcc of the project, if they are there. Only what the sources
need before they are compiled is built, such as generated headers, and it
stays for the next push. The hook can empty this folder in any run, and you
can delete it at any time when no hook is running. The tool changes nothing
else in the project, and nothing in the repository. -D and --qt-path count
only for one start.

To push without this one hook, name it in SKIP:

  SKIP=devflow4qt-pre-push git push

No later push looks at these lines, because the remote has them then.
"git push --no-verify" leaves out every hook for a push, also that of Git LFS,
without which the files of LFS are not sent. It is the way when this hook is
the only one: prek refuses the push when SKIP names every hook of the project.

The hook does not see

  - what is outside of the new lines, such as an old call of a function that
    has changed
  - more than one branch of a push: prek and pre-commit name only one, and the
    last line of the hook says which
  - lines that a remote has got without the hook
  - code of the repository outside of the folder of the project
  - headers that only clang includes, or only clang leaves out, by #ifdef
    __clang__: the compiler of the build says which source includes a header

"devflow4qt check clang-tidy" looks at all sources of the build. Let a CI run
it."""
EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} hook {PRE_PUSH}
      look at the new lines of the files on the disk, such as before a commit
  {COMMAND} hook {PRE_PUSH} --dry-run
      name the files with new lines, and change nothing
"""


class _Looked(NamedTuple):
    """What has come out of the build and the look.

    Attributes:
        used: The sources of the build, and all files that those looked at include.
        end: The last line of the run, or why the push is refused.
    """

    used: Collection[Path]
    end: str | ToolError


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
    output = Once(verbose=output.verbose, dry_run=output.dry_run)
    # Git sets some of them for its hooks. With them a project that fetches a library with
    # git would do that in the repository of the user.
    ignore_hiding_variables(output, LOCAL_TO_GIT)
    try:
        git = git_of(project, output)
    except NoRepositoryError as error:
        raise ToolError(f"{error}; git init makes it one", error.status) from error
    push = find_push(git)
    if push.commit is not None:
        # git starts a hook in the root, and the user can be in a folder from which
        # the project is not found again.
        given = replace(given, project=git.project)
    try:
        return _run(git, push, given, output)
    except _NothingError as nothing:
        last = f"nothing was looked at{nothing}"
    return last if push.commit is None else f"{last}; {whose(push)}"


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
    unknown: frozenset[Path] = frozenset()
    if is_push:
        check_work_tree(git, push, lines)
        paths = unknown_paths(git, git.project)
        check_settings_known(paths, git.project)
        unknown = unknown_files(paths)
    changed = _with_settings(lines, git.project, output)
    looked = _look(changed, push, git.project, given, output)
    if is_push and not output.dry_run:
        _check_after_the_look(git, push, lines, looked, unknown)
    if isinstance(looked.end, ToolError):
        raise looked.end
    return looked.end


def _check_after_the_look(
    git: Git,
    push: Push,
    lines: Iterable[Path],
    looked: _Looked,
    unknown_before: frozenset[Path],
) -> None:
    """Refuse a push when its result is not for the pushed commit any more.

    Args:
        git: The questions to git.
        push: A push.
        lines: The files with changed lines.
        looked: What has come out of the look.
        unknown_before: The files that git did not know before the look. One that was
            used can be gone by now, and the commit does not have it either.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: The files on the disk have changed, or git does not know settings that
            can have been read or a file that was used. Only for the last one the line
            about the findings still holds, and follows.
    """
    try:
        check_work_tree(git, push, lines, at_end=True)
        unknown = unknown_paths(git, git.project)
        check_settings_known(unknown, git.project)
    except ToolError as error:
        raise ToolError(f"{error}; {whose(push)}", error.status) from error
    either = unknown_before | unknown_files(unknown)
    _check_used_known(either.intersection(looked.used), looked.end)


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
) -> Changed:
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
    modules = [path for path in lines if path.suffix in MODULES]
    others = [path for path in lines if path.suffix not in MODULES]
    # All of them, because no other line names those that this one would leave out.
    if not others:
        raise _NothingError(f" in {all_named(modules)}: {IS_MODULE}")
    # Any source can be the one through which a header is looked at.
    has_header = any(path.suffix in HEADERS for path in others)
    asked = {
        settings
        for source, settings in sources.items()
        if has_header or source in lines
    }
    who = "source of the project" if has_header else "changed source"
    nothing = _NothingError(
        f" in {all_named(others)}: no {who} has a .clang-tidy in its folder or above it "
        "that switches a check on; the line Checks: 'bugprone-*' does that"
        + (f"; {IS_MODULE}: {all_named(modules)}" if modules else "")
    )
    if not asked:
        raise nothing
    program = find_programs((CLANG_TIDY,), project, output)[CLANG_TIDY]
    settings = SettingsFiles(ClangTidy(program, project, output), output)
    changed = Changed(lines, settings, sources)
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
    changed: Changed, push: Push, project: Path, given: Arguments, output: Output
) -> _Looked:
    """Configure the project, make what the sources need, and look at the lines.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: The build cannot be planned, or a dry run finds out that a real run
            would fail.
    """
    build = HookBuild(project, given, output)
    if not build.plan():
        files = counted(len(changed.lines), "file")
        have = "has" if len(changed.lines) == 1 else "have"
        end = (
            f"{files} {have} new or changed lines, and a real run would look at those "
            f"that the build uses; {whose(push)}"
        )
        return _Looked((), f"{end}; this dry run has changed nothing")
    jobs = how_many_at_once(given.jobs, os.environ.get(JOBS, ""), processors())

    def step(made: Made) -> tuple[Result, Made]:
        output.detail(f"{CLANG_TIDY} reads the sources as {made.described} does")
        return look_at_changes(changed, made, jobs, given, output), made

    used: Collection[Path] = ()
    try:
        result, made = build.run(step)
        used = result.used
        return _Looked(used, about(result, push, made, given))
    except ToolError as error:
        # The caller compares the work tree first: a change in it can be the reason.
        return _Looked(used, error)


def _check_used_known(paths: Iterable[Path], found: str | ToolError) -> None:
    """Refuse a push that would come without some files that were used.

    Args:
        paths: These files.
        found: What the look has said, which the message passes on.
    """
    if path := min(paths, default=None):
        raise ToolError(
            f"{named([path])} is new, and git neither knows nor ignores it, so the push "
            "would come without this file, which was used here; add it to git and commit "
            f"it, or let git ignore it; {found}"
        )

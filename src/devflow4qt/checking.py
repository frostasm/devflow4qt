"""The command `check`: run the checks of a project, and say what has passed."""

import argparse
import os
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import monotonic
from typing import Final, cast, override

from devflow4qt import check_builds, check_folders
from devflow4qt.analyzing import ClangTidyPart
from devflow4qt.check_builds import (
    AsanPart,
    BuildPart,
    Builds,
    TestPart,
    ignore_hiding_variables,
)
from devflow4qt.check_files import Files, changed, look
from devflow4qt.check_folders import Held
from devflow4qt.check_result import (
    Outcome,
    State,
    Step,
    finish,
    line_of,
    outcome_of,
)
from devflow4qt.check_step import LeftOutError, Part, choose_files
from devflow4qt.formatting import Formatting
from devflow4qt.names import counted, some
from devflow4qt.output import (
    COMMAND,
    LostOutputError,
    Output,
    Status,
    Stopped,
    ToolError,
    listed,
    shown,
)
from devflow4qt.process import stop_if_asked
from devflow4qt.sources import Kind
from devflow4qt.suggest import Arguments, offered, suggest

SUMMARY: Final = "run the checks of the project, and say what has passed"

# The help of the command, beside its options.
DESCRIPTION: Final = """\
Run the checks of a Qt 6 project in builds of their own, and say what has
passed. These are the steps, in the order in which they run:

  format      "devflow4qt format" would change no file. A .clang-format or a
              .gersemirc switches this step on.
  build       The project compiles for Release, with the warnings of the
              compiler as errors. The project says which warnings there are.
              This step always runs.
  test        The tests pass in this build. A test switches this step on, with
              enable_testing() or include(CTest) in the CMakeLists.txt of the
              project.
  asan        The tests pass in a second build, for Debug, which finds errors
              in memory, leaks and undefined behavior. A test switches this
              step on.
  clang-tidy  clang-tidy finds nothing in the C and C++ sources that build has
              compiled, and in the headers of the project. A .clang-tidy
              switches this step on. Every finding counts, unless its
              WarningsAsErrors names those that do.

A file with settings counts for its folder and those below it. format and
clang-tidy look only at files that git tracks or would add, so they need a git
repository.

A step that nothing switches on is left out: the last line names it, and the
exit status stays 0. With a STEP only the named steps run, and before test and
clang-tidy also build; a named step that would be left out is an error. So let
a CI name all steps that it expects, or nobody notices when one is lost.

A step that fails does not keep the others from running. Only after a build
that has failed or could not run, test, asan and clang-tidy do not run. The
exit status is 0 only when a step has passed, and none has failed or could not
run.

A run of all steps builds the project twice from nothing, also after one that
failed or was stopped, and that takes time. For a single change there are
shorter ways, which build only what has changed: the commands "build", "test"
and "format", and those that a failed check prints. They go on with the build,
run only the failed tests, or look at one source again.

The builds stay in build/check/strict-gcc and build/check/asan. No other
command uses them, also not "test" with --preset. The next run removes
everything in them, also your changes in the sources of a library that CMake
has fetched there. The tool changes nothing else in the project.

The builds use GCC, unless CC and CXX name another compiler. CXXFLAGS,
GTEST_FILTER and other variables of the caller that could hide an error do not
count. A preset of the project with the name strict-gcc or asan counts for this
build, but the folder stays the one above; a preset asan has to name its
sanitizers itself.

The warnings of a library of others are errors too when the project builds it.
To leave out one in third_party/json, write this into the CMakeLists.txt that
adds it. SYSTEM, from CMake 3.25 on, is for its headers in your sources. The
option -Wno-error is not enough.

  set(CMAKE_COMPILE_WARNING_AS_ERROR OFF)
  add_subdirectory(third_party/json SYSTEM)
  unset(CMAKE_COMPILE_WARNING_AS_ERROR)

format and clang-tidy leave out a folder with these files:

  third_party/.clang-format  with DisableFormat: true
  third_party/.gersemirc     with disable_formatting: true
  third_party/.clang-tidy    with Checks: '-*'"""
EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} check
      run every step that the project switches on
  {COMMAND} check format
      only see whether all files are formatted; this needs no compiler and no
      Qt
  {COMMAND} check format build test asan clang-tidy
      in a CI: run all steps, and fail when the project has lost one of them
  {COMMAND} check --dry-run
      name the steps, print their commands, and change nothing
"""

# These need the step `build`, so it runs before them.
_NEED_BUILD: Final = (Step.TEST, Step.CLANG_TIDY)
# After a build that has not passed these do not run: `asan` would repeat its errors.
_AFTER_BUILD: Final = (*_NEED_BUILD, Step.ASAN)
# What the lines of a dry run say in the place of the words of `State`. The last line
# names the steps in this order.
_WOULD: Final = {
    State.FAILED: "would fail",
    State.MISSING: "could not run",
    State.NOT_RUN: "would not run",
    State.PASSED: "would run",
    State.LEFT_OUT: "would be left out",
}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments that only this command has."""
    parser.add_argument(
        "names",
        metavar="STEP",
        nargs="*",
        default=(),
        help=f"a step to run: {listed([step.value for step in Step])} "
        "(default: all steps)",
    )
    check_builds.add_arguments(parser)


def check(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    """Run the steps of a check; a dry run only says which, and prints their commands.

    Args:
        arguments: The names of the steps, and the options of the command.
        project: The folder of the project.
        output: Where the commands, the notices and the lines about the steps go.

    Returns:
        The last line.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: An argument or a setting is wrong, a folder may not be emptied, or a
            step has failed or could not run.
    """
    given = Arguments.of(arguments)
    output = _Once(verbose=output.verbose, dry_run=output.dry_run)
    named = _named_steps(given.names)
    steps = _steps_of_run(named)
    with ExitStack() as ending:
        parts = [
            part
            for part in _parts(project, given, output, ending)
            if part.step in steps
        ]
        held = None
        if any(part.folders for part in parts):
            ignore_hiding_variables(output)
            held = ending.enter_context(_hold(project, output))
        # A dry run has no result that a change of the files could make wrong.
        before = None if output.dry_run else look(project)
        run = _Run(parts, named, output)
        run.prepare()
        if held is not None:
            run.empty_folders(held)
        run.carry_out(held)
    if output.dry_run:
        return _last_of_dry_run(run.outcomes)
    what_changed = _tell_changed(before, project, output)
    run.tell_all()
    return finish(run.outcomes, given, named=named, changed=what_changed)


@dataclass(frozen=True)
class _Once(Output):
    """The output of a run, which tells nothing twice.

    Several steps ask the same program, such as git, and get the same answer.
    """

    _told: set[str] = field(default_factory=set, init=False)

    @override
    def failure(self, line: str, text: str) -> None:
        """Show a question to a program that has failed, unless its message is known.

        The command line of the first question shows the same message. Without a message
        the line is all that there is to tell.
        """
        if self._is_new(text or line):
            super().failure(line, text)

    @override
    def notice(self, text: str) -> None:
        """Tell something that the user should know, unless it was told before."""
        if self._is_new(text):
            super().notice(text)

    def _is_new(self, text: str) -> bool:
        if text in self._told:
            return False
        self._told.add(text)
        return True


def _named_steps(names: Iterable[str]) -> set[Step]:
    """Return the steps that the user has named; none for a run of all."""
    known = {step.value: step for step in Step}
    if unknown := [name for name in names if name not in known]:
        raise ToolError(
            f"not the name of a step: {some(unknown)}; the steps are "
            f"{listed(list(known))}",
            Status.WRONG,
        )
    return {known[name] for name in names}


def _steps_of_run(named: Collection[Step]) -> set[Step]:
    """Return the steps that run: all, or the named ones with what they need."""
    steps = set(named or Step)
    if not steps.isdisjoint(_NEED_BUILD):
        steps.add(Step.BUILD)
    return steps


def _parts(
    project: Path, given: Arguments, output: Output, ending: ExitStack
) -> Sequence[Part]:
    """Return all steps in the order of a run; making them starts nothing.

    Args:
        project: The folder of the project.
        given: The arguments of the run.
        output: Where the steps write.
        ending: Gets what a step has to close or to remove at the end of the run.
    """
    builds = Builds(project, given, output)
    return (
        _Format(project, given, output, ending),
        BuildPart(given, builds, output),
        TestPart(given, builds, output),
        AsanPart(given, builds, output),
        ClangTidyPart(project, given.jobs, builds, output),
    )


def _hold(project: Path, output: Output) -> AbstractContextManager[Held]:
    """Return the folders of the builds, as `held()` of `check_folders.py` does."""
    return check_folders.held(project, output)


class _Run:
    """The steps of a run, one after the other, and what has become of them.

    Attributes:
        outcomes: Those of the steps that have ended, in their order.
    """

    def __init__(
        self, parts: Sequence[Part], named: Collection[Step], output: Output
    ) -> None:
        """Take the steps.

        Args:
            parts: The steps of the run in their order.
            named: Those that the user has named.
            output: Where the lines about the steps go.
        """
        self._parts = parts
        self._named = named
        self._output = output
        self._known: dict[Step, Outcome] = {}  # what is known before the first step
        self._count_told = 0  # of the outcomes whose lines stand somewhere above
        self.outcomes: list[Outcome] = []

    def prepare(self) -> None:
        """Let all steps choose what they look at, and then look for what is wrong.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: An argument or a setting is wrong, or a named step has nothing to
                look at. No step runs then.
        """
        for part in self._parts:
            self._ask(part.step, part.choose)
        for part in self._parts:
            if part.step not in self._known:
                self._ask(part.step, part.prepare)

    def _ask(self, step: Step, question: Callable[[], None]) -> None:
        """Ask a step something before the first one runs, and keep how it ends there."""
        try:
            question()
        except LeftOutError as left:
            if step in self._named:
                raise ToolError(
                    f"the named step {step.value} would be left out: {left}",
                    Status.WRONG,
                ) from left
            self._known[step] = Outcome(step, State.LEFT_OUT, left.line)
        except LostOutputError:
            raise
        except ToolError as error:
            if error.status is Status.WRONG:
                raise
            self._known[step] = outcome_of(step, error)

    def empty_folders(self, held: Held) -> None:
        """Empty the folders of the steps that can run, as far as that is known.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: One of them may not be emptied, or something cannot be removed.
        """
        blocked = _AFTER_BUILD if Step.BUILD in self._known else ()
        parts = [
            part
            for part in self._parts
            if part.step not in self._known and part.step not in blocked
        ]
        # Two steps can work in the same folder.
        names = dict.fromkeys(name for part in parts for name in part.folders)
        if names:
            held.look(list(names), [path for part in parts for path in part.needed()])
            held.empty()

    def carry_out(self, held: Held | None) -> None:
        """Run the steps that can run, and say about each what has become of it.

        The line about a step comes before the next one begins. Behind the last one that
        begins there is nothing more to wait for, so `tell_all()` tells its line and those
        of the steps that cannot run after it.

        Args:
            held: The folders; None when no step of the run has one.

        Raises:
            Stopped: A signal has asked the tool to stop. Its text names the step, and the
                lines of those before it stand above.
            LostOutputError: The output cannot be written.
        """
        for part in self._parts:
            try:
                outcome = self._outcome(part, held)
            except Stopped as stopped:
                self.tell_all()
                where = f" in the step {part.step.value}{stopped.text}"
                raise Stopped(stopped.signal, where) from stopped
            self.outcomes.append(outcome)
            if self._output.dry_run:
                self._tell_new()  # each line once, below the commands of its step

    def tell_all(self) -> None:
        """Print the lines of all steps that have ended, one below the other."""
        self._count_told = 0
        self._tell_new()

    def _tell_new(self) -> None:
        """Print the lines of the steps that have ended since the last time."""
        for outcome in self.outcomes[self._count_told :]:
            self._output.last(self._line(outcome))
        self._count_told = len(self.outcomes)

    def _line(self, outcome: Outcome) -> str:
        if not self._output.dry_run:
            return line_of(outcome)
        line = f"{outcome.step.value} {_WOULD[outcome.state]}"
        return f"{line}: {outcome.text}" if outcome.text else line

    def _outcome(self, part: Part, held: Held | None) -> Outcome:
        """Return what becomes of a step, and run it unless that is known already."""
        known = self._known.get(part.step)
        if known is not None and known.state is State.LEFT_OUT:
            return known
        if part.step in _AFTER_BUILD and (reason := self._what_the_build_lacks()):
            return Outcome(part.step, State.NOT_RUN, reason)
        if known is not None:
            return known
        if self._output.dry_run:
            return self._try(part, held)
        self._tell_new()
        self._output.last(f"{part.step.value} begins")
        start = monotonic()
        outcome = self._try(part, held)
        seconds = monotonic() - start
        if outcome.state in (State.PASSED, State.FAILED):
            return replace(outcome, seconds=seconds)
        return outcome

    def _what_the_build_lacks(self) -> str:
        """Return why nothing can run after the build; empty when it can."""
        build = next((one for one in self.outcomes if one.step is Step.BUILD), None)
        if build is None or build.state is State.PASSED:
            return ""
        dry_run = self._output.dry_run
        words = _WOULD[build.state] if dry_run else build.state.value
        return f"{build.step.value} {words}"

    def _try(self, part: Part, held: Held | None) -> Outcome:
        """Run a step, and return how it has ended."""
        try:
            # In a run without folders no step uses them.
            outcome = Outcome(part.step, State.PASSED, part.run(cast("Held", held)))
        except LeftOutError as left:
            if part.step in self._named:
                outcome = Outcome(
                    part.step,
                    State.FAILED,
                    str(left),
                    reason=left.reason,
                    needs_other_arguments=left.needs_other_arguments,
                )
            else:
                outcome = Outcome(part.step, State.LEFT_OUT, left.line)
        except LostOutputError:
            raise
        except ToolError as error:
            outcome = outcome_of(part.step, error)
        stop_if_asked()  # or the next step would be named as the one that was stopped
        return outcome


def _last_of_dry_run(outcomes: Sequence[Outcome]) -> str:
    """Return the last line of a dry run, which names every step."""
    names = {
        words: [each.step.value for each in outcomes if each.state is state]
        for state, words in _WOULD.items()
    }
    parts = [f"{listed(steps)} {words}" for words, steps in names.items() if steps]
    would_pass = names[_WOULD[State.PASSED]] and not any(
        each.state in (State.FAILED, State.MISSING) for each in outcomes
    )
    start = "" if would_pass else "a real run would fail: "
    return f"{start}{'; '.join(parts)}; this dry run has changed nothing"


def _tell_changed(before: Files | None, project: Path, output: Output) -> str:
    """Say which files have changed during the run.

    Args:
        before: The files at its begin; None when nobody knows them.
        project: The folder of the project.
        output: Where the notice goes.

    Returns:
        What `finish()` wants to know about it: the only file, or how many; empty when
        none has changed, or nobody knows.
    """
    if before is None:
        return ""
    paths = changed(before, look(project))
    if paths is None:
        output.notice(
            "nobody knows whether files have changed during the run, because git does "
            "not name them any more"
        )
        return ""
    if not paths:
        return ""
    names = [_from_here(path) for path in paths]
    output.notice(f"changed during the run: {some(names, str)}")
    return names[0] if len(names) == 1 else counted(len(names), "file")


def _from_here(path: Path) -> str:
    """Return a path for a message, as it is reached from the current folder."""
    return shown(os.path.relpath(path))


class _Format:
    """The step `format`: it says what `devflow4qt format` would change."""

    step = Step.FORMAT
    folders: Sequence[str] = ()
    _formatting: Formatting  # from `choose()` on

    def __init__(
        self, project: Path, given: Arguments, output: Output, ending: ExitStack
    ) -> None:
        self._project = project
        self._given = given
        self._output = output
        self._ending = ending

    def choose(self) -> None:
        """Choose the files of the project, as `format` does."""
        selection = choose_files(self._project, Kind.FORMAT, self._output)
        self._formatting = self._ending.enter_context(
            Formatting(self._project, selection, self._output)
        )

    def prepare(self) -> None:
        """Find the formatters, and let them look at the settings."""
        self._formatting.find_programs()
        self._formatting.check()
        if not self._formatting.has_files:
            self._formatting.tell_left_out()
            raise _all_left_out()

    def needed(self) -> Iterable[Path]:
        """Return nothing: what git names is refused in such a folder anyway."""
        return ()

    def run(self, held: Held) -> str:
        """Format the files, and write nothing."""
        if self._output.dry_run:
            self._formatting.tell_left_out()
            self._output.unknown("whether the files are formatted")
            return ""
        formatted = self._formatting.format()
        self._formatting.tell_left_out()
        if not formatted.looked_at:
            raise _all_left_out()
        refused = [refusal.path for refusal in formatted.refusals]
        unformatted = [change.original.path for change in formatted.changes]
        if refused or unformatted:
            raise self._what_is_wrong(refused, unformatted)
        files = counted(formatted.looked_at, "file")
        return f"{files}, {listed(formatted.versions)}"

    def _what_is_wrong(
        self, refused: Collection[Path], unformatted: Collection[Path]
    ) -> ToolError:
        """Return the error that says which files are not formatted, and what helps.

        Args:
            refused: Those that cannot be formatted. Why, stands above.
            unformatted: Those that `format` would change.
        """
        paths = [
            *sorted(refused, key=os.fsencode),
            *sorted(unformatted, key=os.fsencode),
        ]
        names = some([_from_here(path) for path in paths], str)
        short = names if len(paths) == 1 else counted(len(paths), "file")
        them = "it" if len(paths) == 1 else "them"
        given = Arguments(
            "format", project=self._given.project, verbose=self._given.verbose
        )
        line = offered(suggest(given))
        with_line = f" with{line}" if line else ""
        if not unformatted:
            cannot = "cannot be formatted"
            return ToolError(
                f"{names} {cannot}; correct what is reported above, and format "
                f"{them}{with_line}",
                reason=f"{short} {cannot}",
            )
        if refused:
            return ToolError(
                f"{names} are not formatted; {len(refused)} of them cannot be, correct "
                f"what is reported above; format the others{with_line}",
                reason=f"{short} are not formatted, and {len(refused)} of them cannot be",
            )
        are_not = f"{'is' if len(paths) == 1 else 'are'} not formatted"
        return ToolError(
            f"{names} {are_not}; format {them}{with_line}", reason=f"{short} {are_not}"
        )


def _all_left_out() -> LeftOutError:
    return LeftOutError("the settings leave out every file of the project")

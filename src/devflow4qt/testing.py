"""The command `test`: build a project and run its tests."""

import argparse
import os
import re
import shlex
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Final, override

from devflow4qt import build, ctest
from devflow4qt.build import Ready, Steps, make
from devflow4qt.build_choice import Build
from devflow4qt.cmake import is_not_found, read_cache
from devflow4qt.defines import name_and_value
from devflow4qt.names import MOST_LISTED, similar, some
from devflow4qt.output import (
    COMMAND,
    Output,
    Status,
    Stopped,
    ToolError,
    listed,
    shown,
)
from devflow4qt.presets import Preset
from devflow4qt.process import Command, Value, run
from devflow4qt.programs import Program
from devflow4qt.progress import Progress
from devflow4qt.suggest import Arguments, offered, suggest
from devflow4qt.testing_result import (
    TestRun,
    complete_names,
    last_line,
    read_results,
    result_of,
)
from devflow4qt.testing_variables import (
    HALT,
    UBSAN_OPTIONS,
    looks_for_undefined,
    platform_variables,
    sanitizer_options,
    tell_who_goes_on,
)

SUMMARY: Final = "build the project and run its tests"

# The help of the command, beside its options.
DESCRIPTION: Final = """\
Build a Qt 6 project as "build" does, and run its tests with CTest.

It configures the project and builds its default target first, in the folder
build/NAME of the project, or in the binaryDir of its preset NAME. When this
fails, no test runs. A test of a program outside of this target
(EXCLUDE_FROM_ALL), or of an installation, runs what is there, which can be
old. The options for the build are those of "build", whose help says more
about build folders and the choice of a Qt.

A NAME is the whole name of a test, as the project gives it to add_test() in
CMake, and a LABEL is a whole label of it: neither is an expression or a part
of a name. A run of all tests with --verbose shows the name of each, and their
labels at its end. With several names or several labels a test needs one of
them, with names and labels one of each. The fixtures of a chosen test run with
it. Without names and labels all tests run.

No test runs either when no test has a given name or label, when none has one
of the names and one of the labels, or when the project has no tests at all.
This never ends with 0. When CMake alone decides which tests there are, the
command says it before it builds.

The output of a test that fails is shown completely. Into a pipe or a file,
the lines of CTest about the start and the success of a test are left out;
--verbose shows them, and the output of every test. The last line says how
many tests have passed and failed, with the fixtures, and after a failure it
has the command that runs the failed tests again. Afterwards the build folder
has the output of all tests in Testing/Temporary/LastTest.log, and beside it
devflow4qt.xml, a report in the format of JUnit with a result for each test.

When a target is compiled with the sanitizer for undefined behavior, as in the
build asan, a test fails at its first finding: the tests get halt_on_error=1 in
UBSAN_OPTIONS. Options that you or the preset have in this variable win, so
with UBSAN_OPTIONS=halt_on_error=0 in front of the command the tests go on, and
a finding is only a message in LastTest.log. When tests have passed that change
the variable themselves in this way, a notice names the first one.

When DISPLAY, WAYLAND_DISPLAY and QT_QPA_PLATFORM have no value, the build and
the tests get QT_QPA_PLATFORM=offscreen, so most tests with windows need no
display.

The exit status is 0 only when a chosen test has passed and none has failed,
not even a fixture. It is 1 when configuring, the build or a test has failed,
and when only the build has shown that a test is not there; a wrong name, label
or setting that is found before the build ends with 2."""
EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} test
      build the project in build/dev and run all its tests
  {COMMAND} test io net
      build the project, and run only the tests io and net
  {COMMAND} test --label quick -j 4
      run the tests with the label quick, at most 4 at the same time
  {COMMAND} test --preset asan
      find errors in memory and undefined behavior while the tests run
  {COMMAND} test --verbose >test.log 2>&1
      save all that the build and the tests print in test.log
  {COMMAND} test --dry-run io
      print the commands for the test io, and change nothing
"""

# The first CMake whose CTest writes a report.
_OLDEST_CMAKE: Final = (3, 21)
# The report of a run in the build folder, where it stays for others, such as a CI.
_REPORT: Final = "Testing/Temporary/devflow4qt.xml"
# The variable with which `include(CTest)` and many projects switch tests on and off.
_BUILD_TESTING: Final = "BUILD_TESTING"
# What CMake takes for off, in any case of letters, beside NOTFOUND.
_OFF: Final = ("0", "OFF", "NO", "FALSE", "N", "IGNORE", "")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments that only this command has, and those of `build`."""
    parser.add_argument(
        "names",
        metavar="NAME",
        nargs="*",
        default=(),
        help="the whole name of a test to run; one that begins with a dash stands "
        "behind -- (default: all tests)",
    )
    parser.add_argument(
        "-L",
        "--label",
        dest="labels",
        metavar="LABEL",
        action="append",
        default=[],
        help="run only tests with exactly this label, one that begins with a dash "
        "as --label=-x; can be given several times (default: none)",
    )
    build.add_arguments(parser)


def test(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    """Build the project and run its tests; a dry run only prints how.

    Args:
        arguments: The names and options of the command.
        project: The folder of the project.
        output: Where the commands and notices go.

    Returns:
        The last line: how many tests have passed, and where.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: As for `build()`, or a test is not there or has failed.
    """
    given = Arguments.of(arguments)
    steps = TestSteps(given, output, names=given.names, labels=given.labels)
    return make(arguments, project, output, steps)


class NoTestError(ToolError):
    """A build folder has no test at all.

    Attributes:
        reason: That it has none, without what helps.
    """

    def __init__(self, reason: str, helps: str, status: Status) -> None:
        super().__init__(f"{reason}; {helps}", status)
        self.reason = reason


class TestSteps(Steps):
    """The tests of a build: the question which there are, and their run.

    `test` adds them to its build, and `check` to its builds with tests.
    """

    task: str = ", build it and run its tests"

    def __init__(
        self,
        given: Arguments,
        output: Output,
        *,
        names: Sequence[str] = (),
        labels: Sequence[str] = (),
    ) -> None:
        """Take what the run has been given, and which tests it chooses.

        Args:
            given: The arguments of the run, which a command of a message repeats.
            output: Where the commands and notices go.
            names: The names of the chosen tests; without one, every name fits.
            labels: Their labels; without one, every test fits.

        Raises:
            ToolError: The names or labels are too many for CTest.
        """
        self._given = given
        self._names = names
        self._labels = labels
        self._choice = [
            word
            for option, words in (("-R", names), ("-L", labels))
            if words
            for word in (option, ctest.expression(words))
        ]
        self._output = output
        # The tests that were there before the build, and the files that say so.
        self._asked: tuple[ctest.TestFiles, list[ctest.Test]] | None = None
        # What was there before configuring; a dry run marks nothing.
        self._marking = ctest.Marking(frozenset(), 0)

    @override
    def check_cmake(self, cmake: Program) -> None:
        numbers = re.findall(r"\d+", cmake.version)[:2]
        if numbers and tuple(map(int, numbers)) < _OLDEST_CMAKE:
            oldest = ".".join(map(str, _OLDEST_CMAKE))
            raise ToolError(
                f"CMake {cmake.version}, the version of {cmake.origin}, is too old for "
                f"this command: only {oldest} and later write a result for each test; "
                "name a later one in the group dev of pyproject.toml and run uv lock",
                Status.WRONG,
            )
        self._output.detail("ctest beside this cmake, of the same version")

    @override
    def before_configuring(self, chosen: Build) -> None:
        self._marking = ctest.mark_test_files(chosen.folder)

    @override
    def variables(self, preset: Preset | None) -> Mapping[str, Value]:
        return platform_variables(preset)

    @override
    def before_building(self, ready: Ready) -> None:
        files = self._current_files(ready, Status.WRONG)
        if ctest.is_decided(files):
            self._asked = files, self._ask(ready, Status.WRONG)

    @override
    def after_building(self, ready: Ready) -> str:
        if self._output.dry_run:
            is_checked = self._looks_for_undefined(ready)
            self._tell_unknown(ready.build_type, is_checked=is_checked)
            run(self._command(ready), self._output)
            return ready.last
        tests = self.tests_after_building(ready)
        return last_line(ready, self.run_tests(ready, tests), tests)

    @override
    def foretell(self, building: Command, build_type: str | None) -> Sequence[Command]:
        self._tell_unknown(build_type, is_checked=None)
        # A placeholder, unless the command makes this build for itself.
        folder = building.args[building.args.index("--build") + 1]
        return (self._command_in(folder, building, build_type, self._choice),)

    def tests_after_building(
        self, ready: Ready, *, anew: bool = False
    ) -> list[ctest.Test]:
        """Return all tests of a folder that is built.

        CTest is not asked again when it was asked before the build, and the test files
        have stayed the same: a build step can also have configured the project again,
        with other folders.

        Args:
            ready: The build folder.
            anew: Whether to ask in any case, as for the commands of the tests, which
                CTest does not name as long as their programs are not built.

        Raises:
            Stopped: A signal has asked the tool to stop.
            NoTestError: There is no test.
            ToolError: CTest has failed, or a chosen test is not there.
        """
        files = self._current_files(ready, Status.FAILED)
        if not anew and self._asked and self._asked[0] == files:
            return self._asked[1]
        return self._ask(ready, Status.FAILED)

    def run_tests(self, ready: Ready, tests: Sequence[ctest.Test]) -> TestRun:
        """Run the chosen tests of a folder that is built.

        Args:
            ready: The build folder.
            tests: All its tests, as `tests_after_building()` returns them.

        Returns:
            How they have ended, also when some have failed.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: CTest itself has failed, or its report cannot be had.
        """
        running = self._command(ready)
        chosen = ctest.chosen(tests, self._names, self._labels)
        fixtures = [test for test in tests if test.is_fixture]
        status = _run_ctest(running, ready, [*chosen, *fixtures], self._output)
        entries = read_results(ready, status, ready.chosen.folder / _REPORT)
        if self._looks_for_undefined(ready):
            options = running.environment(os.environ)[UBSAN_OPTIONS]
            tell_who_goes_on(tests, entries, options, self._output)
        result = result_of(ready, status, entries, chosen, testing=running)
        names = complete_names(result.failed, tests)
        return result._replace(again=self._again(ready, names))

    def _tell_unknown(self, build_type: str | None, *, is_checked: bool | None) -> None:
        """Say in a dry run what is open about the tests and the command of CTest.

        Args:
            build_type: The build type; None when it is not known.
            is_checked: Whether a target has the sanitizer for undefined behavior; None
                when that is not known.
        """
        given = {"names": self._names, "labels": self._labels}
        kinds = [kind for kind, words in given.items() if words]
        tests = f"tests with the given {listed(kinds)}" if kinds else "any tests"
        self._output.unknown(
            f"whether there are {tests}, because a dry run does not ask CTest"
        )
        if build_type is None:
            self._output.unknown("the build type, which CTest gets with -C")
        if is_checked is None:
            self._output.unknown(
                "whether a target is compiled with the sanitizer for undefined "
                f"behavior; CTest then gets {HALT} in {UBSAN_OPTIONS}"
            )

    def _looks_for_undefined(self, ready: Ready) -> bool | None:
        return looks_for_undefined(ready, dry_run=self._output.dry_run)

    def _command(self, ready: Ready, choice: Sequence[str] | None = None) -> Command:
        """Return the command that runs tests of a build folder.

        Args:
            ready: The build folder.
            choice: The options of CTest that choose them; None for the chosen tests.
        """
        building, place = ready.building, str(ready.chosen.place)
        choice = self._choice if choice is None else choice
        command = self._command_in(place, building, ready.build_type, choice)
        if not self._looks_for_undefined(ready):
            return command
        changes = {**building.changes, **sanitizer_options(building)}
        return replace(command, changes=changes)

    def _command_in(
        self,
        folder: str,
        building: Command,
        build_type: str | None,
        choice: Sequence[str],
    ) -> Command:
        """Return the command that runs tests, with the variables of the build.

        Args:
            folder: The build folder as CTest gets it.
            building: The command that builds; CTest stands beside its CMake.
            build_type: The build type; CTest gets none when it is empty or not known.
            choice: The options of CTest that choose the tests.
        """
        given = self._given
        options = ["--test-dir", folder]
        if build_type:
            options += ["-C", build_type]
        options.append("-V" if given.verbose else "--output-on-failure")
        options += ["--output-junit", _REPORT]
        if given.jobs is not None:
            options += ["-j", str(given.jobs)]
        program = Path(building.args[0]).with_name("ctest")
        return replace(building, args=(str(program), *options, *choice))

    def _again(self, ready: Ready, names: Sequence[str]) -> Command | None:
        """Return the command of CTest that runs these tests alone.

        Returns:
            None without a name, and when the names are too many for CTest.
        """
        if names:
            with suppress(ToolError):
                choice = ["-R", ctest.expression(names), "--no-tests=error"]
                return self._command(ready, choice)
        return None

    def _current_files(self, ready: Ready, status: Status) -> ctest.TestFiles:
        """Return the test files of the folder, and refuse those of an earlier run.

        Args:
            ready: The configured folder.
            status: The exit status of a refusal.
        """
        files = ctest.test_files(ready.chosen.folder)
        old = ctest.old_files(files, self._marking)
        of_the_folder = next(iter(files), None)
        if of_the_folder is None or of_the_folder in old:
            raise _no_test(ready, status)
        if old:
            raise _old_tests(sorted(old), status)
        return files

    def _ask(self, ready: Ready, status: Status) -> list[ctest.Test]:
        """Ask CTest for all tests, and refuse names and labels that do not fit.

        Args:
            ready: The configured folder.
            status: The exit status of a refusal.
        """
        asking = ctest.question(self._command(ready))
        folder = ready.chosen.folder
        tests = ctest.list_tests(asking, folder, self._output, ready.lock)
        if not tests:
            raise _no_test(ready, status)
        problem = _what_does_not_fit(tests, self._names, self._labels, ready.build_type)
        if problem:
            raise ToolError(problem, status)
        return tests


def _run_ctest(
    running: Command, ready: Ready, tests: Sequence[ctest.Test], output: Output
) -> int:
    """Run the tests, without the report of an earlier run, and return the status.

    Args:
        running: The command of CTest.
        ready: The build folder.
        tests: Every test that can run: the chosen ones, and the fixtures, of which
            CTest adds those that they need.
        output: Where the command goes; when it is short, CTest's lines about the start
            and the success of a test are left out.

    Raises:
        Stopped: A signal has asked the tool to stop; with the tests that were running,
            when the lines that say so were left out.
        ToolError: The report cannot be removed, or as for `run()`.
    """
    report = ready.chosen.folder / _REPORT
    try:
        report.unlink(missing_ok=True)
    except OSError as error:
        raise ToolError(
            f"cannot remove {shown(report)}: {error.strerror}; "
            "remove it yourself, or allow writing in its folder"
        ) from error
    what = f"testing {shown(ready.chosen.place)} with CTest"
    progress = Progress({test.number: test.name for test in tests})
    lines = progress if output.short else None
    try:
        return run(running, output, lock=ready.lock, what=what, lines=lines)
    except Stopped as stopped:
        if not progress.running:
            raise
        text = f"; still running: {_shown_names(progress.running)}"
        raise Stopped(stopped.signal, text) from stopped


def _shown_names(names: Sequence[str]) -> str:
    """Return names of tests for the last line, not more than anybody reads."""
    said = ", ".join(map(shown, names[:MOST_LISTED]))
    more = len(names) - MOST_LISTED
    return f"{said} and {more} more" if more > 0 else said


def _no_test(ready: Ready, status: Status) -> NoTestError:
    """Return the end of a run in a project without tests."""
    chosen, given = ready.chosen, ready.given
    of_type = f" {_for_the(ready.build_type)}" if ready.build_type else ""
    helps = (
        "the CMakeLists.txt of the project folder has to call enable_testing(), and an "
        "option of the project can switch its tests off"
    )
    value = read_cache(chosen.folder).get(_BUILD_TESTING)
    if value is not None and _is_off(value):
        others = [
            define
            for define in given.defines
            if name_and_value(define)[0] != _BUILD_TESTING
        ]
        again = replace(given, defines=[*others, f"{_BUILD_TESTING}=ON"])
        helps += (
            f"; if it uses {_BUILD_TESTING}, which is off there, switch it on"
            f"{offered(suggest(again))}"
        )
    reason = f"there is no test{of_type} in {shown(chosen.place)}"
    return NoTestError(reason, helps, status)


def _for_the(build_type: str) -> str:
    """Name the build type, because a test can be registered for another one."""
    return f"for the build type {shown(build_type)}"


def _is_off(value: str) -> bool:
    """Whether CMake takes a value for off."""
    value = value.upper()
    return value in _OFF or is_not_found(value)


def _old_tests(files: Sequence[Path], status: Status) -> ToolError:
    """Return the end of a run in which CTest would also run tests of an earlier one.

    Testing need not be off there: below 4.0, CMake leaves a file that would stay the same
    alone, and one that nobody knew has no mark that would make it differ.

    Args:
        files: The test files that this configuring has not written.
        status: The exit status.
    """
    folders = shown(_typed(files[0].parent))
    if more := len(files) - 1:
        folders += f" and {more} more"
    line = shlex.join(["rm", *(str(_typed(file)) for file in files)])
    return ToolError(
        f"CMake has left the tests of an earlier run registered in {folders}, as it "
        "does where testing is switched off, and CTest would run them; run the command "
        f"again after removing the old lists{offered(line)}",
        status,
    )


def _typed(path: Path) -> Path:
    """Return a path as the user can type it in the current folder."""
    here = Path.cwd()
    if not path.is_relative_to(here):
        return path
    relative = path.relative_to(here)
    # A program would take it for an option.
    return path if str(relative).startswith("-") else relative


def _what_does_not_fit(
    tests: Sequence[ctest.Test],
    names: Sequence[str],
    labels: Sequence[str],
    build_type: str | None,
) -> str:
    """Say which names and labels no test has, or that they do not fit together.

    Args:
        tests: All tests.
        names: The chosen names.
        labels: The chosen labels.
        build_type: The build type for which CTest has listed them.

    Returns:
        The text; empty when there is a chosen test.
    """
    unknown_names, unknown_labels = ctest.missing(tests, names, labels)
    problems = []
    if unknown_names:
        problems.append(_unknown_names(unknown_names, tests))
    if unknown_labels:
        problems.append(_unknown_labels(unknown_labels, tests))
    if not problems and not ctest.chosen(tests, names, labels):
        problems.append(_names_without_labels(names, labels))
    text = "; ".join(problems)
    return f"{_for_the(build_type)}, {text}" if text and build_type else text


def _unknown_names(names: Sequence[str], tests: Sequence[ctest.Test]) -> str:
    known = list(dict.fromkeys(test.name for test in tests))
    # Looking through thousands of names for each of thousands would take minutes.
    alike = {name: similar(name, known) for name in names[:MOST_LISTED]}

    def with_similar(name: str) -> str:
        if not alike[name]:
            return repr(name)
        return f"{name!r} (similar: {', '.join(map(repr, alike[name]))})"

    said = some(names, with_similar)
    text = f"no test has the name{'s' if len(names) > 1 else ''} {said}"
    if all(alike.values()):
        return text
    return f"{text}; the project has {some(known)}"


def _unknown_labels(labels: Sequence[str], tests: Sequence[ctest.Test]) -> str:
    known = sorted({label for test in tests for label in test.labels})
    title = f"label{'s' if len(labels) > 1 else ''} {some(labels)}"
    if not known:
        return f"no test has the {title} or any other; leave out --label"
    return f"no test has the {title}; the project has {some(known)}"


def _names_without_labels(names: Sequence[str], labels: Sequence[str]) -> str:
    names, labels = (list(dict.fromkeys(words)) for words in (names, labels))
    do = "does" if len(names) == 1 else "do"
    the_label = "the label" if len(labels) == 1 else "one of the labels"
    return (
        f"{some(names)} {do} not have {the_label} {some(labels)}; "
        "leave out the names or --label"
    )

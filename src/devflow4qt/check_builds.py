"""The builds of `check`: their plans, their Qt, and the steps that use them.

The step `build` makes the build `strict-gcc`, and the step `test` runs the tests in it.
The step `asan` makes a build of its own with its tests. `Builds` keeps what they share.
"""

import argparse
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from functools import cached_property
from pathlib import Path
from typing import Final, override

from devflow4qt import ctest
from devflow4qt.build import Plan, Ready, Steps, carry_out, plan_new
from devflow4qt.build_choice import DEFAULT_BUILD, Build, OwnBuild, choose_build
from devflow4qt.check_folders import PLACE, Held
from devflow4qt.check_result import Step
from devflow4qt.check_step import LeftOutError
from devflow4qt.cmake import Model, read_cache
from devflow4qt.defines import DEFINE_FORM, define_argument
from devflow4qt.folder import Owner, find_owner
from devflow4qt.foretell import UNKNOWN_FOLDER
from devflow4qt.found import look_into
from devflow4qt.names import some
from devflow4qt.output import Output, Status, ToolError, listed, shown
from devflow4qt.presets import Preset
from devflow4qt.process import Command, Value, ignore_of_caller
from devflow4qt.programs import Program, find_programs
from devflow4qt.project import folder_argument
from devflow4qt.qt import Named, Qt, qt_at, qts_of_files
from devflow4qt.qt_choice import Choice
from devflow4qt.record import read_record
from devflow4qt.sanitizers import (
    targets_with_address_sanitizer,
    targets_with_werror,
    targets_without_address_sanitizer,
    targets_without_undefined_sanitizer,
    targets_without_werror,
)
from devflow4qt.suggest import (
    Arguments,
    needed_paths,
    offered,
    remove_and,
    suggest,
    way_to_another_folder,
    what_goes,
)
from devflow4qt.testing import NoTestError, TestSteps
from devflow4qt.testing_result import TestRun, about_lost_programs, told
from devflow4qt.testing_variables import UBSAN_OPTIONS

_CMAKE: Final = "cmake"
_NINJA: Final = "ninja"
_WARNINGS_ARE_ERRORS: Final = "CMAKE_COMPILE_WARNING_AS_ERROR"
# The first one that knows this variable, and an option that leaves it out.
_OLDEST_CMAKE: Final = (3, 24)
_EXPORTS_COMMANDS: Final = "CMAKE_EXPORT_COMPILE_COMMANDS"

# The name of the build that the step `build` makes, and of its folder.
STRICT: Final = "strict-gcc"
_STRICT: Final = OwnBuild(
    name=STRICT,
    place=PLACE / STRICT,
    build_type="Release",
    defaults={_WARNINGS_ARE_ERRORS: "ON"},
    fills_preset=True,
    is_sanitized=False,
    prefers_gcc=True,
)
_ASAN: Final = OwnBuild(
    name="asan",
    place=PLACE / "asan",
    build_type="Debug",
    defaults={},
    fills_preset=False,
    is_sanitized=True,
    prefers_gcc=True,
)

# The variables of the caller that could hide an error: those that a test reads, and
# with them all that do not count. GoogleTest takes TESTBRIDGE_TEST_ONLY for a filter when
# GTEST_FILTER is not set.
_READ_BY_TESTS: Final = (
    *("ASAN_OPTIONS", "LSAN_OPTIONS", UBSAN_OPTIONS, "GTEST_FILTER"),
    *("GTEST_REPEAT", "GTEST_TOTAL_SHARDS", "GTEST_SHARD_INDEX"),
    "TESTBRIDGE_TEST_ONLY",
)
HIDING: Final = ("CFLAGS", "CXXFLAGS", "LDFLAGS", *_READ_BY_TESTS)
# ccache could answer from its store for code that the compiler refuses.
_NO_CCACHE: Final = {"CCACHE_DISABLE": "1"}

_ADDRESS: Final = "-fsanitize=address"
_UNDEFINED: Final = "-fsanitize=undefined"
_BOTH: Final = "-fsanitize=address,undefined"
# What a user calls a compiler that has another name in CMake.
_COMPILERS: Final = {"GNU": "GCC"}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of `build` that count for all builds of a check."""
    parser.add_argument(
        "-D",
        dest="defines",
        metavar=DEFINE_FORM,
        action="append",
        type=define_argument,
        default=[],
        help="set a variable of CMake for the builds of this run; can be given several "
        "times (default: none)",
    )
    parser.add_argument(
        "--qt-path",
        metavar="FOLDER",
        type=folder_argument,
        help="folder of the Qt for the builds, such as ~/Qt/6.8.3/gcc_64 (default: the "
        "Qt that a preset or -D names, else that of the build dev, else the one that "
        "CMake finds)",
    )


def ignore_hiding_variables(output: Output, more: Collection[str] = ()) -> None:
    """Let no variable of the caller hide an error from a program of the run.

    Args:
        output: Where a notice names those that the caller has set.
        more: Others that do not count either, and that the notice does not name.
    """
    there = ignore_of_caller((*HIDING, *more), _NO_CCACHE)
    if names := [name for name in there if name not in more]:
        does, it = ("does", "it") if len(names) == 1 else ("do", "them")
        output.notice(
            f"{listed(names)} of the caller {does} not count here; a preset of the "
            f"project can set {it}"
        )


def check_cmake_version(cmake: Program, needed_by: str, can: str) -> None:
    """Refuse a CMake that cannot say itself whether warnings are errors.

    Args:
        cmake: The program; its version can be empty in a dry run.
        needed_by: What needs it, for the message.
        can: What only this version and later ones can do, such as "can leave it out".

    Raises:
        ToolError: It is too old.
    """
    numbers = tuple(map(int, re.findall(r"\d+", cmake.version)[:2]))
    if numbers and numbers < _OLDEST_CMAKE:
        oldest = ".".join(map(str, _OLDEST_CMAKE))
        raise ToolError(
            f"CMake {cmake.version}, the version of {cmake.origin}, is too old for "
            f"{needed_by}: only {oldest} and later {can}; name a later one in the group "
            "dev of pyproject.toml and run uv lock",
            Status.WRONG,
        )


class Builds:
    """The builds of a run: their plans, and what has become of them.

    Attributes:
        exports_commands: Whether the step `build` has to write down how it compiles each
            source. It counts for the plan that is made afterwards.
        has_tests: Whether the step `test` belongs to the run.
        strict: The build of the step `build` when this one has passed. In a dry run it is
            as it would be, and None when nobody knows how it is made.
        is_blocked: Whether one of the builds could not be planned.
    """

    def __init__(self, project: Path, given: Arguments, output: Output) -> None:
        """Take what the builds have in common.

        Args:
            project: The folder of the project.
            given: The arguments of the run.
            output: Where commands and notices go.
        """
        self._project = project
        self._given = given
        self._output = output
        self._plans: dict[Path, Plan | None] = {}  # by the places of the builds
        self.exports_commands = False
        self.has_tests = False
        self.strict: Ready | None = None
        self.is_blocked = False

    def plan(self, own: OwnBuild, steps: Steps) -> Plan | None:
        """Plan a build in an empty folder, and change nothing in the project.

        Args:
            own: Which build it is.
            steps: What its step adds.

        Returns:
            The plan, as `plan_new()` returns it.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: Something is wrong or missing.
        """
        try:
            plan = plan_new(
                self._given,
                own,
                self._project,
                self._output,
                steps,
                qt_of_dev=lambda: self._qt_of_dev,
                programs=self._programs,
            )
        except ToolError:
            self.is_blocked = True
            raise
        self._plans[own.place] = plan
        return plan

    def needed(self, own: OwnBuild) -> Iterable[Path]:
        """Yield what a build needs, and so may not be in a folder that is emptied."""
        if plan := self._plans[own.place]:
            yield from needed_paths(plan.chosen, plan.arguments)
            yield from (name.qt.cmake_folder for name in plan.choice.expected)
        else:  # a dry run that has no CMake for a preset, but knows the options
            yield from needed_paths(Build(self._project, own.place), self._given)

    def carry_out(self, own: OwnBuild, held: Held, steps: Steps) -> str:
        """Make a build as planned; a dry run only prints how.

        Args:
            own: Which build it is.
            held: The folders of the run, among them its empty one.
            steps: What its step adds.

        Returns:
            What the steps say about it, or only its place in a dry run that has no CMake
            to ask about a preset. All that is known was said with the plan then.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: Something is missing, or configuring, building or a step has
                failed.
        """
        plan = self._plans[own.place]
        if plan is None:
            return str(own.place)
        held.begin(own.name)
        return carry_out(plan, held.lock, self._output, steps)

    def describe(self, ready: Ready) -> str:
        """Return which build it is: its folder, build type, Qt and compilers.

        Args:
            ready: One of the builds; in a dry run only its folder is known.
        """
        text, plan, model = (
            ready.described,
            self._plans[ready.chosen.place],
            ready.model,
        )
        if model is None:
            return text
        # Only a Qt that nobody has named for this build is that of `dev`.
        if plan and plan.choice.is_optional and qts_of_files(model.files):
            text += f", the Qt of {plan.choice.expected[0].by}"
        return ", ".join(filter(None, (text, about_compilers(model))))

    @cached_property
    def _programs(self) -> Mapping[str, Program]:
        """CMake and Ninja, which are installed when they are not there."""
        return find_programs((_CMAKE, _NINJA), self._project, self._output)

    @cached_property
    def _qt_of_dev(self) -> Choice | None:
        """The Qt of the build `dev` of this project; None when it has none.

        Raises:
            ToolError: This Qt is not on the computer any more, or the folder of the build
                cannot be read.
        """
        cmake, ninja = self._programs[_CMAKE].path, self._programs[_NINJA].path
        # What `build` would say about its choice is not about this run.
        silent = _Silent(dry_run=self._output.dry_run)
        dev = choose_build(DEFAULT_BUILD, self._project, cmake, ninja, silent)
        if dev is None:
            self._output.unknown(
                f"whether the build {DEFAULT_BUILD} has a Qt, which this build would then "
                "get, because the project has presets, and this dry run has no CMake to "
                "ask for its folder"
            )
            return None
        cache, record = read_cache(dev.folder), read_record(dev.folder)
        if find_owner(dev.folder, self._project, cache, record) is not Owner.OURS:
            return None
        qt = look_into(self._given, dev, Choice((), None)).qt
        if qt is None:
            return None
        place = shown(dev.place)
        if not _is_there(qt):
            raise ToolError(
                f"{place} has {qt}, which is not there any more; put it back, "
                f"{self._way_to_another_qt(dev)}",
                Status.WRONG,
            )
        return Choice([Named(qt, place, direct=True)], None)

    def _way_to_another_qt(self, dev: Build) -> str:
        """Return what helps beside putting back the gone Qt of the build `dev`."""
        # An option of this command would help only once, and a push has none. The folder
        # keeps its Qt, so `build --qt-path` helps only when it is made anew.
        another = Arguments(
            "build", project=self._given.project, qt_path=Path(UNKNOWN_FOLDER)
        )
        for_this_run = ""
        if self._given.command != "build":  # the hook makes its builds as `build`
            for_this_run = "name another one for this run with --qt-path, "
        if line := remove_and(dev, another):
            return (
                f"{for_this_run}or build anew with another one in the place of {UNKNOWN_FOLDER}, "
                f"{what_goes(dev)}: {line}"
            )
        return (
            f"{for_this_run}or {way_to_another_folder(dev)} and choose another one for this "
            f"build{offered(suggest(another))}"
        )


class _Silent(Output):
    """An output for a question whose notices and details nobody wants."""

    @override
    def last(self, text: str) -> None:
        """Print nothing."""


def _is_there(qt: Qt) -> bool:
    now = qt_at(qt.cmake_folder)
    return now is not None and now.is_same(qt)


class BuildPart:
    """The step `build`: a Release build in which the warnings are errors."""

    step = Step.BUILD
    folders: Sequence[str] = (STRICT,)

    def __init__(self, given: Arguments, builds: Builds, output: Output) -> None:
        """Take what the run has.

        Args:
            given: The arguments of the run.
            builds: Its builds, which get the one of this step.
            output: Where commands and notices go.
        """
        self._builds = builds
        self._steps = _StrictSteps(given, builds, output)

    def choose(self) -> None:
        """Choose nothing: the whole project is built."""

    def prepare(self) -> None:
        """Plan the build."""
        own = _STRICT
        if self._builds.exports_commands:
            own = replace(own, defaults={**own.defaults, _EXPORTS_COMMANDS: "ON"})
        self._builds.plan(own, self._steps)

    def needed(self) -> Iterable[Path]:
        """Return what the build needs."""
        return self._builds.needed(_STRICT)

    def run(self, held: Held) -> str:
        """Build the project, and return which build it is."""
        return self._builds.carry_out(_STRICT, held, self._steps)


class _StrictSteps(Steps):
    """What the step `build` adds to its build."""

    def __init__(self, given: Arguments, builds: Builds, output: Output) -> None:
        self._builds = builds
        self._output = output
        self._tests = TestSteps(given, output)

    @override
    def check_cmake(self, cmake: Program) -> None:
        check_cmake_version(
            cmake,
            f"the step {Step.BUILD.value}",
            "can make the warnings of the compiler errors",
        )

    @override
    def variables(self, preset: Preset | None) -> Mapping[str, Value]:
        # The tests of this build get the variables of the command that builds.
        return self._tests.variables(preset)

    @override
    def building_failed(self, ready: Ready) -> None:
        _tell_how_to_go_on(ready.building, self._output)

    @override
    def after_building(self, ready: Ready) -> str:
        self._builds.strict = ready
        about = about_warnings(ready.model) if ready.model else ""
        return "; ".join(filter(None, (self._builds.describe(ready), about)))

    @override
    def foretell(self, building: Command, build_type: str | None) -> Sequence[Command]:
        if not self._builds.has_tests:
            return ()
        return self._tests.foretell(building, build_type)


class TestPart:
    """The step `test`: all tests, in the build of the step `build`."""

    step = Step.TEST
    folders: Sequence[str] = (STRICT,)

    def __init__(self, given: Arguments, builds: Builds, output: Output) -> None:
        """Take what the run has.

        Args:
            given: The arguments of the run.
            builds: Its builds; `strict` is there before `run()`.
            output: Where commands and notices go.
        """
        self._builds = builds
        self._output = output
        self._steps = TestSteps(given, output)

    def choose(self) -> None:
        """Choose all tests."""
        self._builds.has_tests = True

    def prepare(self) -> None:
        """Have nothing to look at: that is all done by the step `build`."""

    def needed(self) -> Iterable[Path]:
        """Return nothing but what the step `build` needs."""
        return ()

    def run(self, held: Held) -> str:
        """Run the tests, and return how many there were.

        Raises:
            Stopped: A signal has asked the tool to stop.
            LeftOutError: There is no test in this build.
            ToolError: A test or CTest has failed, or no test has passed.
        """
        ready = self._builds.strict
        if self._output.dry_run:
            if ready:
                self._steps.after_building(ready)
            return str(_STRICT.place)
        assert ready is not None  # noqa: S101 - this step runs only after `build`
        try:
            tests = self._steps.tests_after_building(ready)
        except NoTestError as error:
            # No other line says what a project without tests needs.
            raise LeftOutError(
                error.reason,
                str(error),
                line=str(error),
                needs_other_arguments=error.needs_other_arguments,
            ) from error
        run = self._steps.run_tests(ready, tests)
        return f"{_passed(run, ready, self._output)} in {shown(ready.chosen.place)}"


class AsanPart:
    """The step `asan`: all tests, in a build that finds errors in memory."""

    step = Step.ASAN
    folders: Sequence[str] = (_ASAN.name,)

    def __init__(self, given: Arguments, builds: Builds, output: Output) -> None:
        """Take what the run has.

        Args:
            given: The arguments of the run.
            builds: Its builds, which plan the one of this step.
            output: Where commands and notices go.
        """
        self._builds = builds
        self._steps = _AsanSteps(given, builds, output)

    def choose(self) -> None:
        """Choose all tests."""

    def prepare(self) -> None:
        """Plan the build, unless that of the step `build` could not be planned."""
        if not self._builds.is_blocked:  # otherwise this step does not run
            self._builds.plan(_ASAN, self._steps)

    def needed(self) -> Iterable[Path]:
        """Return what the build needs."""
        return self._builds.needed(_ASAN)

    def run(self, held: Held) -> str:
        """Build the project, run the tests, and return how many there were.

        Raises:
            Stopped: A signal has asked the tool to stop.
            LeftOutError: There is no test in this build.
            ToolError: Building, a test or CTest has failed, no test has passed, or the
                tests would not find errors in memory.
        """
        try:
            return self._builds.carry_out(_ASAN, held, self._steps)
        except NoTestError as error:
            # When this project has none at all, the line of the step `test` says more.
            raise LeftOutError(
                error.reason,
                str(error),
                needs_other_arguments=error.needs_other_arguments,
            ) from error


class _AsanSteps(TestSteps):
    """What the step `asan` adds to its build: the tests, and whether they say anything."""

    def __init__(self, given: Arguments, builds: Builds, output: Output) -> None:
        super().__init__(given, output)
        self._builds = builds

    @override
    def before_building(self, ready: Ready) -> None:
        super().before_building(ready)
        if ready.model and not targets_with_address_sanitizer(ready.model):
            raise _says_nothing(
                f"no target of {shown(ready.chosen.place)} is compiled with {_ADDRESS}",
                ready.chosen.preset,
            )

    @override
    def building_failed(self, ready: Ready) -> None:
        _tell_how_to_go_on(ready.building, self._output)

    @override
    def after_building(self, ready: Ready) -> str:
        if ready.model is None:  # a dry run
            super().after_building(ready)
            return ready.described
        # Only now all programs are there, and without them CTest names no commands.
        tests = self.tests_after_building(ready, anew=True)
        _check_programs(ready, ready.model, tests)
        passed = _passed(self.run_tests(ready, tests), ready, self._output)
        about = f"{passed} in {self._builds.describe(ready)}"
        return "; ".join(filter(None, (about, about_sanitizers(ready.model))))


def _check_programs(ready: Ready, model: Model, tests: Sequence[ctest.Test]) -> None:
    """Refuse a build in which no program of a test has the sanitizer for addresses.

    A program that has only object files of other targets says nothing about itself.
    """
    has_it = set(targets_with_address_sanitizer(model))
    compiled = has_it.union(targets_without_address_sanitizer(model))
    programs = ctest.programs_of(
        [test for test in tests if not test.is_disabled], model.programs
    )
    started = [
        name
        for name in dict.fromkeys(program.name for program in programs if program)
        if name in compiled
    ]
    if started and has_it.isdisjoint(started):
        raise _says_nothing(
            f"the tests of {shown(ready.chosen.place)} start {_first(started)}, and none "
            f"of these programs is compiled with {_ADDRESS}",
            ready.chosen.preset,
        )


def _says_nothing(reason: str, preset: Preset | None) -> ToolError:
    """Return the end of the step `asan` when its tests would find nothing.

    Args:
        reason: Why.
        preset: The preset of the build, which has to name its sanitizers itself.
    """
    flags = "CMAKE_C_FLAGS and CMAKE_CXX_FLAGS"
    helps = (
        f"let the preset {preset.name!r} set it, such as in {flags}"
        if preset
        else (
            f"when the project or -D sets {flags}, the flags of the tool are lost; "
            "add_compile_options() adds others and keeps them"
        )
    )
    return ToolError(f"{reason}, so no error in memory would be found; {helps}")


def _passed(run: TestRun, ready: Ready, output: Output) -> str:
    """Return how many tests have passed, or end the step.

    Args:
        run: How the tests have ended.
        ready: Their build.
        output: Where the command for the failed tests goes.

    Raises:
        ToolError: A test has failed, or none has passed.
    """
    said, place = told(run), shown(ready.chosen.place)
    if run.failed:
        if run.again:
            # The shell into which the line is pasted can have what this run had not.
            changes = {**dict.fromkeys(_READ_BY_TESTS), **run.again.changes}
            run = run._replace(again=replace(run.again, changes=changes))
        if line := run.again_line():
            does = "builds and runs the failed tests again"
            _offer_after_correction(does, line, run.building.folder, output)
        helps = about_lost_programs(run) or "correct what is reported above"
        raise ToolError(f"{said} in {place}: {some(run.failed)}; {helps}")
    if run.has_passed:
        return said
    helps = "--verbose shows why a test is skipped"
    if not run.skipped:
        helps = "remove the property DISABLED of a test to run it"
    raise ToolError(f"no test has passed in {place}: {said}; {helps}")


def _tell_how_to_go_on(building: Command, output: Output) -> None:
    """Print the command that builds the rest after an error of the compiler."""
    _offer_after_correction(
        "goes on building", building.text(), building.folder, output
    )


def _offer_after_correction(
    does: str, line: str, project: Path, output: Output
) -> None:
    """Print a command that goes on after a correction, in the folder of the project.

    Args:
        does: What the command does, behind "this".
        line: The command.
        project: The folder of the project, which is named when the user is elsewhere.
        output: Where both go.
    """
    where = "" if Path.cwd().samefile(project) else f", in the folder {shown(project)}"
    output.last(f"after you have corrected that, this {does}{where}:")
    output.command(line)


def about_compilers(model: Model) -> str:
    """Return which compilers a build has; empty when CMake does not say it."""
    names = dict.fromkeys(
        f"{_COMPILERS.get(compiler.name, compiler.name)} {compiler.version}".rstrip()
        for compiler in model.compilers or ()
    )
    return f"compiled by {listed(list(names))}" if names else ""


def about_warnings(model: Model) -> str:
    """Return in which targets of a build warnings are no errors; empty for none.

    A build without a target in C or C++ has no warnings at all, and this says so.
    """
    lack = "warnings are no errors"
    targets = targets_without_werror(model)
    if not targets_with_werror(model):
        return lack if targets else "no target in C or C++"
    return f"{lack} in {_first(targets)}" if targets else ""


def about_sanitizers(model: Model) -> str:
    """Return which targets lack a sanitizer of `asan`; empty for none."""
    address = targets_without_address_sanitizer(model)
    undefined = targets_without_undefined_sanitizer(model)
    lacking = {_ADDRESS: address, _UNDEFINED: undefined}
    if address == undefined:
        lacking = {_BOTH: address}
    return "; ".join(
        f"no {option} in {_first(targets)}"
        for option, targets in lacking.items()
        if targets
    )


def _first(names: Sequence[str]) -> str:
    """Return the first name and the number of the others."""
    more = f" and {len(names) - 1} more" if len(names) > 1 else ""
    return f"{shown(names[0])}{more}"

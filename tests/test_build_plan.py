"""The builds that a command makes for itself: a plan first, and the build after it.

The command of these tests has the options of `build` and calls itself `check`. It plans
all of its builds before it carries out the first one, behind one lock for all.
"""

import argparse
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final, override

import pytest

from devflow4qt import build, build_choice, cli, presets
from devflow4qt.build import (
    Plan,
    Ready,
    Steps,
    build_targets,
    carry_out,
    configure,
    plan_new,
)
from devflow4qt.build_choice import Build, OwnBuild
from devflow4qt.cmake import read_cache
from devflow4qt.cmake_commands import BuildProgram, go_on_options
from devflow4qt.folder import locked
from devflow4qt.found import Content, Found
from devflow4qt.missing import QtRequest
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.presets import Preset
from devflow4qt.process import Command, Value, ignore_of_caller, run
from devflow4qt.programs import Program, find_programs
from devflow4qt.qt import Named, qt_below
from devflow4qt.qt_choice import Choice
from devflow4qt.qt_ways import offer_qts
from devflow4qt.record import Record, read_record
from devflow4qt.suggest import Arguments
from tests.support import (
    ISOLATED,
    KIT,
    PREFIXES,
    STEP,
    Result,
    cmake_lines,
    end,
    fake_qt,
    notices,
    paste,
    snapshot,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

DRY: Final = "--dry-run"
VERBOSE: Final = "--verbose"
ONLY: Final = "only a real run can find out "
BUILD_TYPE: Final = "CMAKE_BUILD_TYPE"
AS_ERRORS: Final = "CMAKE_COMPILE_WARNING_AS_ERROR"
RUN_PATH: Final = "-DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON"
GCC: Final = "CC=gcc CXX=g++"
SEVERAL: Final = "Ninja Multi-Config"
MAKE: Final = "Unix Makefiles"
WITH_QT: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"

STRICT: Final = OwnBuild(
    name="strict-gcc",
    place=Path("build/check/strict-gcc"),
    build_type="Release",
    defaults={AS_ERRORS: "ON"},
    fills_preset=True,
    is_sanitized=False,
    prefers_gcc=True,
)
ASAN: Final = OwnBuild(
    name="asan",
    place=Path("build/check/asan"),
    build_type="Debug",
    defaults={},
    fills_preset=False,
    is_sanitized=True,
    prefers_gcc=True,
)
BUILT: Final = f"built {STRICT.place} (Release) without Qt 6"
# The notice between the plans and the first build.
PLANNED: Final = "all is planned"


def nobody() -> Choice | None:
    """Tell that the build `dev` has no Qt."""
    return None


def not_asked() -> Choice | None:
    pytest.fail("something names a Qt already")


def of_dev(qt: Path) -> Callable[[], Choice | None]:
    """Return what tells that the build `dev` has this Qt."""
    found = qt_below(qt)
    assert found is not None
    choice = Choice([Named(found, "build/dev", direct=True)], None)
    return lambda: choice


class Checking:
    """A project, and a command that makes builds of its own in it."""

    def __init__(
        self, tool: Tool, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.tool = tool
        self.project = project
        self.monkeypatch = monkeypatch
        self.builds: Sequence[OwnBuild] = (STRICT,)
        self.steps = Steps()
        self.qt_of_dev: Callable[[], Choice | None] = nobody
        self.ignored: Sequence[str] = ()  # of the variables of the caller
        self.is_only_planned = False
        self.plans: list[Plan | None] = []

    def run(self, *options: str, env: Mapping[str, str] = {}) -> Result:
        self.monkeypatch.setattr(cli, "COMMANDS", {"build": self._check})
        try:
            return self.tool("build", *options, cwd=self.project, env=env)
        finally:
            self.monkeypatch.setattr(cli, "COMMANDS", {"build": build.build})

    def folder(self, own: OwnBuild = STRICT) -> Path:
        return self.project / own.place

    def _check(
        self, arguments: argparse.Namespace, project: Path, output: Output
    ) -> str:
        given = replace(Arguments.of(arguments), command="check")
        ignore_of_caller(self.ignored)
        self.plans = [
            plan_new(given, own, project, output, self.steps, qt_of_dev=self.qt_of_dev)
            for own in self.builds
        ]
        output.notice(PLANNED)
        if self.is_only_planned:
            return PLANNED
        lines = []
        with locked(project / "build/check", output) as lock:
            for plan in filter(None, self.plans):
                if not output.dry_run:
                    plan.chosen.folder.mkdir()
                lines.append(carry_out(plan, lock, output, self.steps))
        return " and ".join(lines)


@pytest.fixture
def check(tool: Tool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Checking:
    project = write_project(tmp_path / "demo", STEP)
    return Checking(tool, project, monkeypatch)


def configure_line(
    programs: Mapping[str, Program], options: str, changes: str = f"env {GCC}"
) -> str:
    """Return the line that configures; {ninja} is the Ninja of the tool."""
    options = options.format(ninja=programs["ninja"].path)
    return f"{changes} {programs['cmake'].path} {options}"


def of_preset(programs: Mapping[str, Program], more: str = "") -> str:
    """Return the variables with which CMake gets a preset."""
    folder = programs["ninja"].path.parent
    return f"env CMAKE_GENERATOR=Ninja CMAKE_PROGRAM_PATH={folder} {more}".rstrip()


# A build without a preset.

NEW: Final = (
    f"-B {STRICT.place} -G Ninja -DCMAKE_MAKE_PROGRAM={{ninja}} -D{BUILD_TYPE}=Release "
    f"{RUN_PATH} -D{AS_ERRORS}=ON"
)


def test_a_build_of_a_command(check: Checking, programs: dict[str, Program]) -> None:
    result = check.run("-DA=1", "-j", "2", VERBOSE)
    assert end(result) == (0, f"devflow4qt: {BUILT}")
    folder = check.folder()
    assert cmake_lines(result.err) == [
        configure_line(programs, f"{NEW} -DA=1"),
        f"{programs['cmake'].path} --build {STRICT.place} -j 2 -- -k 20",
    ]
    assert (folder / "built").exists()
    detail = f"no preset; the build strict-gcc of this command, in {STRICT.place}"
    assert f"devflow4qt: detail: {detail}\n" in result.err
    record = read_record(folder)
    assert record == Record(check.project, accepted=True)
    assert record.folder == folder


def test_two_builds_of_a_command(check: Checking) -> None:
    check.builds = (STRICT, ASAN)
    result = check.run()
    assert end(result) == (
        0,
        f"devflow4qt: {BUILT} and built {ASAN.place} (Debug) without Qt 6",
    )
    # No command starts before all is planned, and nothing is said twice.
    before, after = result.err.split(PLANNED)
    assert cmake_lines(before) == []
    assert len(cmake_lines(after)) == 4
    assert notices(result.err) == [PLANNED]
    names = sorted(entry.name for entry in (check.project / "build/check").iterdir())
    assert names == ["asan", "strict-gcc"]


def test_what_the_steps_know(check: Checking, programs: dict[str, Program]) -> None:
    known: list[Ready] = []

    class Noting(Steps):
        @override
        def after_building(self, ready: Ready) -> str:
            known.append(ready)
            return f"the steps say: {ready.last}"

    check.steps = Noting()
    result = check.run()
    assert end(result) == (0, f"devflow4qt: the steps say: {BUILT}")
    (ready,) = known
    assert cmake_lines(result.err)[1:] == [ready.building.text()]
    assert ready.build_type == "Release"
    assert f"built {ready.described}" == BUILT
    assert ready.model is not None
    assert ready.model.generator == "Ninja"
    assert ready.cmake == programs["cmake"]
    assert ready.given.command == "check"


def test_every_program_gets_the_lock_of_the_command(check: Checking) -> None:
    held = []

    def watched_run(command: Command, output: Output, *, lock: int, what: str) -> int:
        held.append(Path(f"/proc/self/fd/{lock}").readlink())
        return run(command, output, lock=lock, what=what)

    check.monkeypatch.setattr(build, "run", watched_run)
    assert check.run().status == 0
    assert held == [check.project / "build/check"] * 2


# A dry run.


@pytest.mark.parametrize(
    "options", [(), ("-DA=1", "-j", "2"), (f"-D{BUILD_TYPE}=Debug",)]
)
def test_a_dry_run_prints_the_same(
    options: tuple[str, ...], check: Checking, tmp_path: Path
) -> None:
    check.builds = (STRICT, ASAN)
    before = snapshot(tmp_path)
    dry = check.run(*options, DRY)
    assert dry.status == 0, dry.err
    assert snapshot(tmp_path) == before
    result = check.run(*options)
    assert result.status == 0, result.err
    assert dry.out.splitlines() == cmake_lines(result.err)
    assert dry.last == "devflow4qt: " + " and ".join(
        f"a real run would configure {own.place} and then build it; "
        "this dry run has changed nothing"
        for own in check.builds
    )


def test_a_dry_run_does_not_know_the_generator_of_a_preset(check: Checking) -> None:
    write_presets(check.project, {"name": STRICT.name})
    dry = check.run(DRY, VERBOSE)
    assert dry.status == 0, dry.err
    assert dry.out.splitlines()[-1].endswith(f"--build {STRICT.place}")
    assert (
        f"{ONLY}whether the command that builds {STRICT.place} has -k 20 behind --, "
        "with which Ninja goes on after an error"
    ) in notices(dry.err)


def test_a_preset_before_cmake_is_installed(check: Checking, tmp_path: Path) -> None:
    """Only CMake can say whether there is one here, but its folder is known."""
    write_presets(check.project, {"name": STRICT.name})
    data = tmp_path / "data"
    foretold: list[Command] = []

    class Testing(Steps):
        @override
        def foretell(
            self, building: Command, build_type: str | None
        ) -> Sequence[Command]:
            foretold.append(building)
            return (Command(("ctest",), building.folder),)

    check.steps = Testing()
    dry = check.run("-DA=1", DRY, VERBOSE, env={"XDG_DATA_HOME": str(data)})
    assert dry.status == 0, dry.err
    assert check.plans == [None]
    cmake = f"{data}/devflow4qt/programs/cmake-4.4.5/cmake/data/bin/cmake"
    building = f"{cmake} --build {STRICT.place}"
    (said,) = (text for text in notices(dry.err) if "has a preset" in text)
    what, _, commands = said.partition(": ")
    assert what == (
        f"{ONLY}whether the project has a preset 'strict-gcc' for this computer, and "
        "its variables, because this dry run has no CMake to ask; a real run then "
        "starts these commands, the first one with what the preset leaves open"
    )
    configuring, *others = commands.split(" && ")
    assert configuring.endswith(f"{cmake} --preset strict-gcc -B {STRICT.place} -DA=1")
    assert others == [building, "ctest"]
    assert [command.text() for command in foretold] == [building]
    assert not (check.project / "build").exists()


def test_the_programs_of_several_plans(check: Checking, tmp_path: Path) -> None:
    """A command that has looked for them before hears nothing of them again."""

    def both(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        programs = find_programs(("cmake", "ninja"), project, output)
        for own in (STRICT, ASAN):
            plan = plan_new(
                Arguments.of(arguments),
                own,
                project,
                output,
                Steps(),
                qt_of_dev=nobody,
                programs=programs,
            )
            assert plan is not None
            carry_out(plan, None, output, Steps())
        return "done"

    check.monkeypatch.setattr(cli, "COMMANDS", {"build": both})
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    dry = check.tool("build", DRY, VERBOSE, cwd=check.project, env=env)
    assert dry.status == 0, dry.err
    assert len(cmake_lines(dry.out)) == 4
    assert dry.out.count("pip install") == 2
    assert dry.err.count("not installed yet") == 2


# The plan alone.


@pytest.mark.parametrize("options", [(), (DRY,)], ids=["run", "dry run"])
def test_a_plan_does_not_look_into_the_folder(
    options: tuple[str, ...], check: Checking
) -> None:
    """Whose folder it is, and whether it can be emptied, is not a question of a plan."""
    write_project(
        check.folder(),
        files={
            "notes.txt": "mine\n",
            "CMakeCache.txt": "CMAKE_HOME_DIRECTORY:INTERNAL=/another\n",
            "devflow4qt-info.txt": "project: /another\nstate: tried\ndefine: A=1\n",
        },
    )
    before = snapshot(check.project)
    check.is_only_planned = True
    result = check.run(*options)
    assert end(result) == (0, f"devflow4qt: {PLANNED}")
    assert (result.out, notices(result.err)) == ("", [PLANNED])
    assert snapshot(check.project) == before
    (plan,) = check.plans
    assert plan is not None
    assert plan.chosen.folder == check.folder()


def test_a_folder_of_the_command_that_is_a_link(
    check: Checking, tmp_path: Path
) -> None:
    (tmp_path / "mine").mkdir()
    check.folder().parent.mkdir(parents=True)
    check.folder().symlink_to(tmp_path / "mine")
    assert end(check.run()) == (
        2,
        f"devflow4qt: {check.folder()} is a link, but a build of this command needs a "
        "folder of its own there; remove the link",
    )
    assert list((tmp_path / "mine").iterdir()) == []


@pytest.mark.parametrize(
    ("options", "text", "says"),
    [
        (("--qt-path", "/none"), "{}", "--qt-path /none leads to no Qt 6"),
        ((), "{", "CMakePresets.json is no valid JSON"),
    ],
    ids=["an option", "presets"],
)
def test_a_wrong_setting(
    options: tuple[str, ...], text: str, says: str, check: Checking
) -> None:
    (check.project / "CMakePresets.json").write_text(text, encoding="utf-8")
    result = check.run(*options)
    assert (result.status, says in result.last) == (2, True), result.err
    assert PLANNED not in result.err


def test_a_cmake_that_is_refused(check: Checking) -> None:
    """Before anything is said about the build, as in `make()`."""

    class Refusing(Steps):
        @override
        def check_cmake(self, cmake: Program) -> None:
            raise ToolError(f"{cmake.version} is too old", Status.WRONG)

    check.steps = Refusing()
    (check.project / "CMakePresets.json").write_text("{", encoding="utf-8")
    assert end(check.run()) == (2, "devflow4qt: 4.4.5 is too old")


# A preset of the project.


@pytest.mark.parametrize(
    ("values", "options", "filled"),
    [
        ({}, [], [BUILD_TYPE, AS_ERRORS]),
        ({BUILD_TYPE: "Debug"}, [], [AS_ERRORS]),
        ({AS_ERRORS: False}, [], [BUILD_TYPE]),
        ({BUILD_TYPE: "", AS_ERRORS: ""}, [], []),
        # CMake takes this for a variable that the preset does not have.
        ({BUILD_TYPE: None, AS_ERRORS: None}, [], [BUILD_TYPE, AS_ERRORS]),
        ({}, [f"-D{BUILD_TYPE}=", f"-D{AS_ERRORS}:BOOL="], []),
        ({AS_ERRORS: True}, [f"-D{BUILD_TYPE}=Debug"], []),
        (None, [f"-D{BUILD_TYPE}="], [AS_ERRORS]),
        (None, [f"-D{AS_ERRORS}=OFF"], [BUILD_TYPE]),
    ],
)
def test_what_nobody_names_is_filled(
    values: dict[str, object] | None,
    options: list[str],
    filled: list[str],
    check: Checking,
) -> None:
    """An empty value counts as one; without `values` there is no preset."""
    if values is not None:
        preset = {"name": STRICT.name, "cacheVariables": values}
        write_presets(check.project, preset)
    result = check.run(*options)
    assert result.status == 0, result.err
    given = {f"-D{BUILD_TYPE}=Release": BUILD_TYPE, f"-D{AS_ERRORS}=ON": AS_ERRORS}
    words = cmake_lines(result.err)[0].split()
    assert [name for option, name in given.items() if option in words] == filled


def test_a_preset_for_a_build_of_a_command(
    check: Checking, programs: dict[str, Program]
) -> None:
    """Everything of it counts but its folder."""
    preset = {
        "name": STRICT.name,
        "binaryDir": "${sourceDir}/out/strict",
        "cacheVariables": {"OF_PRESET": "1"},
        "environment": {"KIND": "x"},
    }
    write_presets(check.project, preset)
    result = check.run(VERBOSE)
    assert end(result) == (0, f"devflow4qt: {BUILT}")
    options = (
        f"--preset strict-gcc -B {STRICT.place} -D{BUILD_TYPE}=Release {RUN_PATH} "
        f"-D{AS_ERRORS}=ON"
    )
    assert cmake_lines(result.err) == [
        configure_line(programs, options, of_preset(programs, GCC)),
        f"env KIND=x {programs['cmake'].path} --build {STRICT.place} -- -k 20",
    ]
    assert not (check.project / "out").exists()
    assert read_cache(check.folder())["OF_PRESET"] == "1"
    assert notices(result.err) == [PLANNED]
    assert f"detail: preset 'strict-gcc' in {STRICT.place}\n" in result.err


def test_a_preset_that_counts_as_it_is(
    check: Checking, programs: dict[str, Program]
) -> None:
    check.builds = (ASAN,)
    write_presets(check.project, {"name": "asan"})
    result = check.run()
    built = f"devflow4qt: built {ASAN.place} (no build type) without Qt 6"
    assert end(result) == (0, built)
    line = f"--preset asan -B {ASAN.place} {RUN_PATH} --log-level=NOTICE"
    assert cmake_lines(result.err) == [
        configure_line(programs, line, of_preset(programs)),
        f"{programs['cmake'].path} --build {ASAN.place} -- --quiet -k 20",
    ]


def test_presets_that_do_not_count(check: Checking) -> None:
    """Each build says it once, and asks CMake for a preset once."""
    asked = []

    def watched(
        cmake: Path,
        project: Path,
        name: str,
        changes: Mapping[str, Value],
        output: Output,
    ) -> Preset | None:
        asked.append(name)
        return presets.ask_preset(cmake, project, name, changes, output)

    check.monkeypatch.setattr(build_choice, "ask_preset", watched)
    write_presets(check.project, {"name": "one"}, {"name": "two"})
    check.builds = (STRICT, ASAN)
    result = check.run()
    assert result.status == 0, result.err
    assert asked == ["strict-gcc", "asan"]
    assert notices(result.err) == [
        *(
            f"no preset of the project is named {own.name}, so {own.place} is built "
            'without one, and the others do not count: "one", "two"; a preset of this name can have settings for it'
            for own in check.builds
        ),
        PLANNED,
    ]


def test_a_variable_that_the_preset_sets_too(check: Checking) -> None:
    preset = {"name": STRICT.name, "cacheVariables": {"A": "1"}}
    write_presets(check.project, preset)
    result = check.run("-DA=2")
    assert result.status == 0, result.err
    assert read_cache(check.folder())["A"] == "2"
    assert notices(result.err) == [
        "-DA counts for this run only, because the preset 'strict-gcc' sets it in "
        "every run",
        PLANNED,
    ]


# Several configurations.

ONE_ONLY: Final = (
    f"devflow4qt: {STRICT.place} has several configurations, which this command does "
    "not build; choose a generator with only one, such as Ninja"
)


@pytest.mark.parametrize("options", [(), (DRY,)], ids=["run", "dry run"])
def test_several_configurations_of_an_option(
    options: tuple[str, ...], check: Checking
) -> None:
    """They end the plan, before any folder is emptied."""
    result = check.run(f"-DCMAKE_GENERATOR={SEVERAL}", *options)
    assert end(result) == (2, ONE_ONLY)
    assert (result.out, cmake_lines(result.err)) == ("", [])
    assert not (check.project / "build").exists()


def test_several_configurations_of_a_preset(check: Checking) -> None:
    """Nobody knows its generator before CMake has run."""
    write_presets(check.project, {"name": STRICT.name, "generator": SEVERAL})
    result = check.run()
    assert end(result) == (2, ONE_ONLY)
    assert PLANNED in notices(result.err)
    assert len(cmake_lines(result.err)) == 1
    assert not (check.folder() / "built").exists()


# The compiler.


@pytest.mark.parametrize(
    ("env", "options", "preset"),
    [
        ({"CC": "mine"}, [], None),
        ({"CXX": "mine"}, [], None),
        ({}, ["-DCMAKE_CXX_COMPILER:FILEPATH=mine"], None),
        ({}, ["-DCMAKE_TOOLCHAIN_FILE=mine.cmake"], {}),
        ({"CC": "mine"}, [], {}),
        ({}, [], {"cacheVariables": {"CMAKE_C_COMPILER": "mine"}}),
        ({}, [], {"toolchainFile": "${sourceDir}/mine.cmake"}),
        ({}, [], {"environment": {"CXX": "mine"}}),
        ({}, [], {"environment": {"CMAKE_TOOLCHAIN_FILE": "mine.cmake"}}),
        ({"PATH": "/none"}, [], None),
    ],
)
def test_a_compiler_that_somebody_names(
    env: dict[str, str],
    options: list[str],
    preset: dict[str, object] | None,
    check: Checking,
) -> None:
    """Without a language CMake needs no compiler, so these are only names."""
    (check.project / "mine.cmake").touch()
    if preset is not None:
        write_presets(check.project, {"name": STRICT.name, **preset})
    result = check.run(*options, DRY, env=env)
    assert result.status == 0, result.err
    line = cmake_lines(result.out)[0]
    assert "CC=" not in line
    assert "CXX=" not in line


@pytest.mark.parametrize("env", [{}, {"CC": "", "CXX": ""}], ids=["none", "empty"])
@pytest.mark.parametrize("has_preset", [False, True])
def test_gcc_when_nobody_names_a_compiler(
    env: dict[str, str], *, has_preset: bool, check: Checking
) -> None:
    if has_preset:
        write_presets(check.project, {"name": STRICT.name})
    dry = check.run(DRY, env=env)
    assert f" {GCC} " in cmake_lines(dry.out)[0]


def test_a_build_that_leaves_the_compiler_to_cmake(check: Checking) -> None:
    check.builds = (replace(STRICT, prefers_gcc=False),)
    assert "CC=" not in cmake_lines(check.run(DRY).out)[0]


def test_the_sanitizers_of_a_build(check: Checking) -> None:
    """They are those of the build asan of the tool."""
    of_the_tool = check.tool("build", "--preset", "asan", DRY, cwd=check.project)
    check.builds = (ASAN,)
    line = cmake_lines(of_the_tool.out)[0].replace("build/asan", str(ASAN.place))
    assert cmake_lines(check.run(DRY).out)[0] == line


# After an error.


@pytest.mark.parametrize(
    ("generator", "failures", "options"),
    [
        ("Ninja", 20, ("-k", "20")),
        ("Ninja", 3, ("-k", "3")),
        (MAKE, 20, ()),
        ("", 20, ()),
    ],
)
def test_the_options_to_go_on(
    generator: str, failures: int, options: tuple[str, ...]
) -> None:
    assert go_on_options(BuildProgram(generator, "/bin/x"), failures) == options


FAILING: Final = """\
foreach(name IN ITEMS one two)
    add_custom_target(${name} ALL
        COMMAND ${CMAKE_COMMAND} -E echo "error of ${name}"
        COMMAND ${CMAKE_COMMAND} -E false)
endforeach()
add_custom_target(last ALL COMMAND ${CMAKE_COMMAND} -E touch built)
"""


def test_a_build_goes_on_after_an_error(check: Checking) -> None:
    write_project(check.project, FAILING)
    result = check.run("-j", "1")
    assert end(result) == (
        1,
        f"devflow4qt: building {STRICT.place} with CMake failed; correct what is "
        "reported above",
    )
    for name in ("one", "two"):
        assert f"error of {name}\n" in result.out
    assert (check.folder() / "built").exists()


def test_make_gets_no_option_of_ninja(check: Checking) -> None:
    write_presets(check.project, {"name": STRICT.name, "generator": MAKE})
    result = check.run()
    assert result.status == 0, result.err
    assert cmake_lines(result.err)[1].endswith(f"--build {STRICT.place}")


# The Qt.


@pytest.fixture
def qt(tmp_path: Path) -> Path:
    return fake_qt(tmp_path / "qt/6.8.3", "6.8.3")


@pytest.fixture
def other(tmp_path: Path) -> Path:
    """Another Qt, such as the one that CMake would take."""
    return fake_qt(tmp_path / "qt/6.4.2", "6.4.2")


def built_with(qt: Path, version: str) -> tuple[int, str]:
    """Return the end of a run in which CMake has taken this Qt."""
    text = f"built {STRICT.place} (Release) with Qt {version} in {qt}"
    return 0, f"devflow4qt: {text}"


def refuses(qt: Path, reason: str) -> str:
    """Return the beginning of the last line when the project does not take that of dev."""
    return (
        f"devflow4qt: the project did not accept Qt 6.8.3 in {qt} (named by "
        f"build/dev): {reason}; name one that it accepts with --qt-path"
    )


def test_the_qt_of_dev(check: Checking, qt: Path, other: Path) -> None:
    write_project(check.project, WITH_QT)
    check.qt_of_dev = of_dev(qt)
    result = check.run(VERBOSE, env={PREFIXES: str(other)})
    assert end(result) == built_with(qt, "6.8.3")
    assert f"detail: Qt 6.8.3 in {qt} (named by build/dev)\n" in result.err


def test_a_build_dev_without_a_qt(check: Checking, other: Path) -> None:
    write_project(check.project, WITH_QT)
    result = check.run(env={PREFIXES: str(other)})
    assert end(result) == built_with(other, "6.4.2")


@pytest.mark.parametrize("by", ["--qt-path", "-D", "a preset", "a prefix"])
def test_a_qt_that_somebody_names(by: str, check: Checking, qt: Path) -> None:
    write_project(check.project, WITH_QT)
    check.qt_of_dev = not_asked
    if by == "a preset":
        preset = {"name": STRICT.name, "cacheVariables": {"Qt6_ROOT": str(qt)}}
        write_presets(check.project, preset)
    options = {
        "--qt-path": ["--qt-path", str(qt)],
        "-D": [f"-DQt6_DIR={qt}/lib/cmake/Qt6"],
        "a prefix": [f"-D{PREFIXES}={qt}"],
    }
    assert end(check.run(*options.get(by, []))) == built_with(qt, "6.8.3")


def test_a_project_that_takes_no_qt(check: Checking, qt: Path) -> None:
    """An option can switch off the part that needs it, so that of dev is no demand."""
    check.qt_of_dev = of_dev(qt)
    result = check.run(VERBOSE)
    assert end(result) == (0, f"devflow4qt: {BUILT}")
    assert "detail: no Qt 6 (CMake has read none)\n" in result.err
    assert "named by build/dev" not in result.err


def test_a_project_that_takes_no_qt_of_an_option(check: Checking, qt: Path) -> None:
    result = check.run("--qt-path", str(qt))
    assert (result.status, "without Qt 6" in result.last) == (1, True)


def test_a_project_that_takes_another_qt(
    check: Checking, qt: Path, other: Path
) -> None:
    write_project(check.project, f'set(Qt6_ROOT "{other}")\n{WITH_QT}')
    check.qt_of_dev = of_dev(qt)
    result = check.run()
    assert result.status == 1
    reason = f"CMake has taken Qt 6.4.2 in {other} for {STRICT.place}"
    assert result.last.startswith(refuses(qt, reason))


def test_a_project_that_needs_a_newer_qt(check: Checking, qt: Path) -> None:
    body = f"{ISOLATED}find_package(Qt6 6.9 REQUIRED COMPONENTS Core)\n"
    write_project(check.project, body)
    check.qt_of_dev = of_dev(qt)
    reason = f"CMake has found no Qt 6.9 or newer for {STRICT.place}"
    assert end(check.run()) == (1, refuses(qt, reason))


def test_a_qt_in_the_home_folder_that_fits(
    check: Checking, home: Path, qt: Path
) -> None:
    """The line runs this command again, and builds with that Qt."""
    newest = fake_qt(home / f"Qt/6.10.1/{KIT}", "6.10.1")
    body = f"{ISOLATED}find_package(Qt6 6.9 REQUIRED COMPONENTS Core)\n"
    write_project(check.project, body)
    check.qt_of_dev = of_dev(qt)
    result = check.run("-DA=1")
    assert result.status == 1
    assert f"\ndevflow4qt check --qt-path {newest} -DA=1\n" in result.err


def test_a_preset_whose_qt_the_project_refuses(
    check: Checking, qt: Path, other: Path
) -> None:
    """The message names the preset, although the user has not chosen one."""
    write_project(check.project, f'set(Qt6_ROOT "{other}")\n{WITH_QT}')
    preset = {"name": STRICT.name, "cacheVariables": {"Qt6_DIR": f"{qt}/lib/cmake/Qt6"}}
    write_presets(check.project, preset)
    body = f'set(Qt6_DIR "{other}/lib/cmake/Qt6")\n{WITH_QT}'
    write_project(check.project, body)
    result = check.run()
    assert result.status == 1
    assert f"(named by the preset 'strict-gcc'): CMake has taken {'Qt 6.4.2'}" in (
        result.last
    )
    assert ": devflow4qt check -DCMAKE_POLICY_DEFAULT_CMP0074=NEW" in result.last
    assert "--preset" not in result.last


def test_a_way_to_another_qt_names_the_preset(tmp_path: Path, qt: Path) -> None:
    """The arguments of such a command have none."""
    of_qt = {"Qt6_ROOT": str(qt)}
    preset = Preset(STRICT.name, tmp_path / "out", of_qt, {}, {}, ())
    chosen = Build(tmp_path, STRICT.place, preset=preset, own=STRICT)
    record = Record(tmp_path, accepted=True, qt=qt_below(qt))
    found = Found(Content.ACCEPTED, {}, record)
    request = QtRequest("6.9")
    way = offer_qts(Arguments("check"), chosen, found, request, output=Output())
    assert way is not None
    assert way.startswith("name Qt 6.9 or newer in the preset 'strict-gcc' and ")


def test_a_dry_run_with_the_qt_of_dev(check: Checking, qt: Path) -> None:
    check.qt_of_dev = of_dev(qt)
    dry = check.run(DRY)
    assert dry.status == 0, dry.err
    assert (
        f"{ONLY}whether CMake takes Qt 6.8.3 in {qt} (named by build/dev) for "
        f"{STRICT.place}"
    ) in notices(dry.err)
    assert f" Qt6_ROOT={qt} QT_ROOT={qt} " in dry.out


def test_a_qt_of_dev_that_is_gone(check: Checking) -> None:
    def gone() -> Choice | None:
        raise ToolError("the Qt of build/dev is gone", Status.WRONG)

    check.qt_of_dev = gone
    result = check.run()
    assert end(result) == (2, "devflow4qt: the Qt of build/dev is gone")
    assert PLANNED not in result.err


# What `build` says about its folders, which these builds do not need.


def test_other_qts_in_the_home_folder(check: Checking, home: Path, other: Path) -> None:
    write_project(check.project, WITH_QT)
    newest = fake_qt(home / f"Qt/6.10.1/{KIT}", "6.10.1")
    env = {PREFIXES: str(other)}
    of_build = check.tool("build", cwd=check.project, env=env)
    assert str(newest) in notices(of_build.err)[0]
    result = check.run(env=env)
    assert end(result) == built_with(other, "6.4.2")
    assert notices(result.err) == [PLANNED]


def test_a_build_that_lacks_checks(check: Checking) -> None:
    write_project(
        check.project,
        "set(CMAKE_C_FLAGS -g)\nadd_library(part STATIC part.c)\n",
        languages="C",
        files={"part.c": "int part = 1;\n"},
    )
    of_build = check.tool("build", "--preset", "asan", cwd=check.project)
    assert "lacks checks" in notices(of_build.err)[0]
    check.builds = (ASAN,)
    result = check.run()
    assert result.status == 0, result.err
    assert notices(result.err) == [PLANNED]


def test_another_build_type(check: Checking) -> None:
    result = check.run(f"-D{BUILD_TYPE}=Debug")
    assert (result.status, "(Debug)" in result.last) == (0, True)
    assert notices(result.err) == [
        PLANNED,
        f"{STRICT.place} is a Debug build, but strict-gcc is a Release build; "
        f"-D{BUILD_TYPE}=Release sets it, unless the project sets its own",
    ]


# Variables of the caller that do not count.


def test_a_variable_that_a_preset_takes_over(check: Checking) -> None:
    """It is empty there, and the printed lines do the same in the shell of the user."""
    write_project(
        check.project,
        'file(WRITE "${CMAKE_BINARY_DIR}/configured" "<$ENV{CXXFLAGS}><$ENV{TAKEN}>")\n'
        "add_custom_target(step ALL COMMAND sh ${CMAKE_SOURCE_DIR}/step.sh)\n",
        files={"step.sh": 'echo "<$CXXFLAGS><$TAKEN>" > got\n'},
    )
    preset = {
        "name": STRICT.name,
        "environment": {"TAKEN": "x$penv{CXXFLAGS}", "CXXFLAGS": "$penv{CXXFLAGS} -g"},
    }
    write_presets(check.project, preset)
    check.ignored = ("CXXFLAGS",)
    env = {"CXXFLAGS": "-w"}
    result = check.run(env=env)
    assert result.status == 0, result.err
    files = [check.folder() / name for name in ("configured", "got")]

    def texts() -> list[str]:
        return [file.read_text(encoding="utf-8").strip() for file in files]

    assert texts() == ["< -g><x>"] * 2
    check.folder().rename(check.project / "build/first")
    paste(cmake_lines(result.err), check.project, env)
    assert texts() == ["< -g><x>"] * 2


# Settings that win over a preset and `-D`.

UNITY: Final = "CMAKE_UNITY_BUILD"
EXPORTS: Final = "CMAKE_EXPORT_COMPILE_COMMANDS"
FORCING: Final = replace(
    STRICT,
    defaults={},
    overrides={UNITY: "OFF", EXPORTS: "ON"},
    generator="Ninja",
    options=("--compile-no-warning-as-error",),
)
FORCED: Final = (
    f"-G Ninja -DCMAKE_MAKE_PROGRAM={{ninja}} -D{UNITY}=OFF -D{EXPORTS}=ON "
    "--compile-no-warning-as-error"
)
# A preset for another program that builds; nobody starts it here.
FOR_MAKE: Final = {"CMAKE_GENERATOR": MAKE, "CMAKE_MAKE_PROGRAM": "/usr/bin/make"}


@pytest.fixture
def forcing(check: Checking) -> Checking:
    """A command whose build has settings that nobody can change."""
    check.builds = (FORCING,)
    return check


def forced_values(
    check: Checking, programs: Mapping[str, Program]
) -> tuple[dict[str, str], dict[str, str]]:
    """Return the values that count for the build, and those in its cache."""
    wanted = {
        "CMAKE_GENERATOR": "Ninja",
        "CMAKE_MAKE_PROGRAM": str(programs["ninja"].path),
        UNITY: "OFF",
        EXPORTS: "ON",
    }
    cache = read_cache(check.folder())
    return wanted, {name: cache.get(name, "") for name in wanted}


def test_a_build_with_settings_that_win(
    forcing: Checking, programs: dict[str, Program]
) -> None:
    result = forcing.run("-DA=1", VERBOSE)
    assert end(result) == (0, f"devflow4qt: {BUILT}")
    line = f"-B {STRICT.place} -D{BUILD_TYPE}=Release {RUN_PATH} -DA=1 {FORCED}"
    assert cmake_lines(result.err)[0] == configure_line(programs, line)
    wanted, cache = forced_values(forcing, programs)
    assert cache == wanted
    assert notices(result.err) == [PLANNED]


@pytest.mark.parametrize(
    "preset",
    [
        {"generator": MAKE},
        {"generator": MAKE, "cacheVariables": {"CMAKE_MAKE_PROGRAM": "/usr/bin/make"}},
        {
            "generator": SEVERAL,
            "cacheVariables": {"CMAKE_CONFIGURATION_TYPES": "Debug;Release"},
        },
        {"generator": "Ninja", "cacheVariables": {UNITY: "ON", EXPORTS: "OFF"}},
        {"generator": "Ninja", "cacheVariables": {"CMAKE_MAKE_PROGRAM": "/none/ninja"}},
    ],
    ids=["make", "make and its program", "several", "variables", "another Ninja"],
)
def test_settings_that_win_over_a_preset(
    preset: dict[str, object], forcing: Checking, programs: dict[str, Program]
) -> None:
    """The rest of it counts, so nothing is said about it."""
    write_presets(forcing.project, {"name": STRICT.name, **preset})
    result = forcing.run(VERBOSE)
    assert end(result) == (0, f"devflow4qt: {BUILT}")
    wanted, cache = forced_values(forcing, programs)
    assert cache == wanted
    options = (
        f"--preset strict-gcc -B {STRICT.place} -D{BUILD_TYPE}=Release {RUN_PATH} "
        f"{FORCED}"
    )
    assert cmake_lines(result.err)[0] == configure_line(
        programs, options, of_preset(programs, GCC)
    )
    assert notices(result.err) == [PLANNED]


@pytest.mark.parametrize(
    ("options", "says"),
    [
        (
            [f"-D{UNITY}=ON", "-DA=1"],
            f"-D{UNITY} does not count, because this command sets it itself",
        ),
        (
            [
                f"-D{EXPORTS}:BOOL=OFF",
                *(f"-D{name}={value}" for name, value in FOR_MAKE.items()),
            ],
            f"-D{EXPORTS}, -DCMAKE_GENERATOR and -DCMAKE_MAKE_PROGRAM do not count, "
            "because this command sets them itself",
        ),
        (
            [f"-D{UNITY}=ON", f"-D{EXPORTS}=OFF"],
            f"-D{UNITY} and -D{EXPORTS} do not count, because this command sets them "
            "itself",
        ),
        (
            ["-DCMAKE_GENERATOR="],
            "-DCMAKE_GENERATOR does not count, because this command sets it itself",
        ),
        ([f"-D{UNITY}=OFF", "-DCMAKE_GENERATOR=Ninja"], None),
    ],
    ids=["one", "all others", "two", "an empty one", "the same"],
)
@pytest.mark.parametrize("has_preset", [False, True])
def test_settings_that_win_over_an_option(
    *,
    options: list[str],
    says: str | None,
    has_preset: bool,
    forcing: Checking,
    programs: dict[str, Program],
) -> None:
    """The preset sets them too, and is not named as what sets them in every run."""
    if has_preset:
        values = {UNITY: "OFF", EXPORTS: "ON"}
        preset = {"name": STRICT.name, "generator": "Ninja", "cacheVariables": values}
        write_presets(forcing.project, preset)
    result = forcing.run(*options)
    assert end(result) == (0, f"devflow4qt: {BUILT}")
    wanted, cache = forced_values(forcing, programs)
    assert cache == wanted
    assert notices(result.err) == [*([says] if says else []), PLANNED]


@pytest.mark.parametrize("generator", [None, SEVERAL])
def test_a_dry_run_with_settings_that_win(
    generator: str | None, forcing: Checking, tmp_path: Path
) -> None:
    """It knows the generator, whatever the preset says."""
    if generator:
        write_presets(forcing.project, {"name": STRICT.name, "generator": generator})
    before = snapshot(tmp_path)
    dry = forcing.run(DRY)
    assert dry.status == 0, dry.err
    assert snapshot(tmp_path) == before
    assert not any("Ninja" in text for text in notices(dry.err))
    result = forcing.run()
    assert dry.out.splitlines() == cmake_lines(result.err)


def test_settings_that_win_before_cmake_is_installed(
    forcing: Checking, tmp_path: Path
) -> None:
    write_presets(forcing.project, {"name": STRICT.name})
    data = tmp_path / "data"
    dry = forcing.run(f"-D{UNITY}=ON", DRY, env={"XDG_DATA_HOME": str(data)})
    assert dry.status == 0, dry.err
    (said,) = (text for text in notices(dry.err) if "has a preset" in text)
    ninja = f"{data}/devflow4qt/programs/ninja-1.13.2/bin/ninja"
    configuring = said.split(" && ")[0]
    assert configuring.endswith(
        f"--preset strict-gcc -B {STRICT.place} {FORCED.format(ninja=ninja)} "
        "--log-level=NOTICE"
    )
    lost = f"-D{UNITY} does not count, because this command sets it itself"
    assert lost in notices(dry.err)


def test_what_the_settings_do_for_a_project(forcing: Checking) -> None:
    """Each source has a command of its own, and a warning in it is no error."""
    write_project(
        forcing.project,
        "add_library(both STATIC a.c b.c)\n",
        languages="C",
        files={name: f"int {name[0]} = 1;\n" for name in ("a.c", "b.c")},
    )
    values = {UNITY: "ON", AS_ERRORS: "ON"}
    write_presets(forcing.project, {"name": STRICT.name, "cacheVariables": values})
    result = forcing.run()
    assert result.status == 0, result.err
    text = (forcing.folder() / "compile_commands.json").read_text(encoding="utf-8")
    entries = json.loads(text)
    assert sorted(Path(entry["file"]).name for entry in entries) == ["a.c", "b.c"]
    assert "-Werror" not in text


# Configuring alone, and then some files.

MADE: Final = """\
foreach(name IN ITEMS one.h "sub/two words.h" last.h)
    add_custom_command(OUTPUT "${name}"
        COMMAND ${CMAKE_COMMAND} -E echo "making ${name}"
        COMMAND ${CMAKE_COMMAND} -E touch "${name}" VERBATIM)
    list(APPEND names "${CMAKE_CURRENT_BINARY_DIR}/${name}")
endforeach()
file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/sub")
add_custom_target(all_of_them ALL DEPENDS ${names})
foreach(name IN ITEMS bad worse)
    add_custom_command(OUTPUT ${name}.h COMMAND ${CMAKE_COMMAND} -E false)
endforeach()
add_custom_target(never DEPENDS bad.h worse.h)
"""


def makes(
    check: Checking, *targets: Sequence[str], options: Sequence[str] = ()
) -> Result:
    """Configure the project of a command, and then build these targets, one call each."""

    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        given = replace(Arguments.of(arguments), command="check")
        plan = plan_new(given, STRICT, project, output, Steps(), qt_of_dev=nobody)
        assert plan is not None
        with locked(plan.chosen.folder, output) as lock:
            configured = configure(plan, lock, output)
            assert configured.plan is plan
            assert configured.lock == lock
            assert configured.model.generator == "Ninja"
            assert configured.program.generator == "Ninja"
            for names in targets:
                build_targets(configured, names, output)
        return configured.described

    write_project(check.project, MADE)
    check.monkeypatch.setattr(cli, "COMMANDS", {"build": command})
    return check.tool("build", *options, cwd=check.project)


def headers(folder: Path) -> list[str]:
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*.h"))


def test_a_build_that_is_only_configured(check: Checking) -> None:
    result = makes(check, [])
    assert end(result) == (0, f"devflow4qt: {STRICT.place} (Release) without Qt 6")
    assert len(cmake_lines(result.err)) == 1
    assert headers(check.folder()) == []
    assert read_record(check.folder()) == Record(check.project, accepted=True)


def test_files_that_are_made_after_configuring(
    check: Checking, programs: dict[str, Program]
) -> None:
    write_presets(check.project, {"name": STRICT.name, "environment": {"KIND": "x"}})
    result = makes(check, ["one.h", "sub/two words.h"], ["one.h"], options=["-j", "2"])
    assert end(result) == (0, f"devflow4qt: {STRICT.place} (Release) without Qt 6")
    assert headers(check.folder()) == ["one.h", "sub/two words.h"]
    start = f"env KIND=x {programs['cmake'].path} --build {STRICT.place} -j 2 --target"
    assert cmake_lines(result.err)[1:] == [
        f"{start} one.h 'sub/two words.h' -- --quiet -k 20",
        f"{start} one.h -- --quiet -k 20",
    ]
    assert result.out.count("making one.h") == 1


def test_files_that_cannot_be_made(check: Checking) -> None:
    """All of them are tried, so one run shows all errors."""
    result = makes(
        check, ["bad.h", "worse.h", "last.h"], ["one.h"], options=["-j", "1"]
    )
    assert end(result) == (
        1,
        f"devflow4qt: building {STRICT.place} with CMake failed; correct what is "
        "reported above",
    )
    assert headers(check.folder()) == ["last.h"]
    for name in ("bad.h", "worse.h"):
        assert name in result.out


def test_the_programs_of_both_get_the_lock(check: Checking) -> None:
    held = []

    def watched_run(command: Command, output: Output, *, lock: int, what: str) -> int:
        held.append(Path(f"/proc/self/fd/{lock}").readlink())
        return run(command, output, lock=lock, what=what)

    check.monkeypatch.setattr(build, "run", watched_run)
    assert makes(check, ["one.h"]).status == 0
    assert held == [check.folder()] * 2

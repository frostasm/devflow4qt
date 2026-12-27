"""The places in `make()` where a command adds its own steps to configuring and building.

The command of these tests has the options of `build`. It runs as a user starts it, with
CMake and Ninja, and its steps write down how and when they are called.
"""

import fcntl
import json
import os
import shlex
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import Final, NamedTuple, override

import pytest

from devflow4qt import cli
from devflow4qt.build import Ready, Steps, make
from devflow4qt.build_choice import Build
from devflow4qt.cmake import CACHE, Model, read_model
from devflow4qt.output import Status, ToolError
from devflow4qt.presets import Preset
from devflow4qt.process import Command, Value, Variable
from devflow4qt.programs import Program
from devflow4qt.suggest import Arguments
from tests.support import (
    BROKEN,
    ISOLATED,
    NEW,
    STEP,
    Result,
    cmake_lines,
    configure_line,
    end,
    fake_qt,
    notices,
    paste,
    plain_cmake,
    snapshot,
    write_presets,
    write_project,
)

type Run = Callable[..., Result]

DRY: Final = "--dry-run"
QUIET: Final = ("--", "--quiet")
WITH_QT: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"
# A variable that the steps give to the build.
OF_STEPS: Final = "OF_THE_STEPS"
BUILD_TYPE: Final = "CMAKE_BUILD_TYPE"

CHECK_CMAKE: Final = "check_cmake"
BEFORE_CONFIGURING: Final = "before_configuring"
TARGETS: Final = "targets"
VARIABLES: Final = "variables"
BEFORE_BUILDING: Final = "before_building"
AFTER_BUILDING: Final = "after_building"
FORETELL: Final = "foretell"


class Moment(NamedTuple):
    """The call of a step, and what is true for the build folder then."""

    step: str
    configured: bool = False
    built: bool = False
    in_use: bool = False


def is_in_use(folder: Path) -> bool:
    """Whether another run would be refused in a build folder."""
    if not folder.exists():
        return False
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(descriptor)
    return False


class Recorder(Steps):
    """Steps that write down their calls; one of them can refuse the run."""

    task: str = ", build it and run its tests"

    def __init__(
        self, folder: Path, refuses: str = "", wanted: Sequence[str] = ()
    ) -> None:
        self.folder = folder
        self.refuses = refuses
        self.wanted = wanted  # the targets that it names
        self.models: list[Model | None] = []
        self.moments: list[Moment] = []
        self.chosen: Build | None = None
        self.cmake: Program | None = None
        self.presets: list[Preset | None] = []
        self.ready: list[Ready] = []
        self.lock_is_folder = False
        self.foretold: list[tuple[Command, str | None]] = []

    def _note(self, step: str) -> None:
        self.moments.append(
            Moment(
                step,
                configured=(self.folder / CACHE).exists(),
                built=(self.folder / "built").exists(),
                in_use=is_in_use(self.folder),
            )
        )
        if step == self.refuses:
            raise ToolError(f"{step} refuses; choose another one", Status.WRONG)

    @override
    def check_cmake(self, cmake: Program) -> None:
        self.cmake = cmake
        self._note(CHECK_CMAKE)

    @override
    def before_configuring(self, chosen: Build) -> None:
        self.chosen = chosen
        self._note(BEFORE_CONFIGURING)

    @override
    def targets(self, chosen: Build, model: Model | None) -> Sequence[str]:
        self.chosen = chosen
        self.models.append(model)
        self._note(TARGETS)
        return self.wanted

    @override
    def variables(self, preset: Preset | None) -> Mapping[str, Value]:
        self.presets.append(preset)
        self._note(VARIABLES)
        return {OF_STEPS: ("on",)}

    @override
    def before_building(self, ready: Ready) -> None:
        self.ready.append(ready)
        self._note(BEFORE_BUILDING)

    @override
    def after_building(self, ready: Ready) -> str:
        self.ready.append(ready)
        if ready.lock is not None:
            opened = os.fstat(ready.lock)
            self.lock_is_folder = os.path.samestat(opened, self.folder.stat())
        self._note(AFTER_BUILDING)
        return f"the steps say: {ready.last}"

    @override
    def foretell(self, building: Command, build_type: str | None) -> Sequence[Command]:
        self.foretold.append((building, build_type))
        self._note(FORETELL)
        folder = building.args[building.args.index("--build") + 1]
        test = Command(("ctest", "--test-dir", folder), building.folder)
        return [test, Command(("echo", "a b"), building.folder)]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return write_project(tmp_path / "demo", STEP)


@pytest.fixture
def run(tool: Run, project: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    """Run `make()` with these steps, as `run(steps, "-DX=1", env={})`."""

    def with_steps(steps: Steps, *options: str, env: Mapping[str, str] = {}) -> Result:
        command = partial(make, steps=steps)
        monkeypatch.setattr(cli, "COMMANDS", {"build": command})
        return tool("build", *options, cwd=project, env=env)

    return with_steps


# The order of the steps, and what they get.


def test_the_steps_of_a_real_run(
    run: Run, project: Path, programs: dict[str, Program], tmp_path: Path
) -> None:
    write_project(project, WITH_QT)
    qt, folder = fake_qt(tmp_path / "qt", "6.8.3"), project / "build/dev"
    steps = Recorder(folder)
    result = run(steps, "--qt-path", str(qt), "-DA=1", "-j", "2")
    described = f"build/dev (Debug) with Qt 6.8.3 in {qt}"
    assert end(result) == (0, f"devflow4qt: the steps say: built {described}")
    assert steps.moments == [
        Moment(CHECK_CMAKE),
        Moment(BEFORE_CONFIGURING, in_use=True),
        Moment(TARGETS, configured=True, in_use=True),
        Moment(VARIABLES, configured=True, in_use=True),
        Moment(BEFORE_BUILDING, configured=True, in_use=True),
        Moment(AFTER_BUILDING, configured=True, built=True, in_use=True),
    ]
    assert not is_in_use(folder)
    assert steps.lock_is_folder
    chosen, cmake = steps.chosen, programs["cmake"]
    assert chosen is not None
    assert (chosen.folder, chosen.tool_build) == (folder, "dev")
    assert steps.cmake == cmake
    assert steps.presets == [None]
    before, after = steps.ready
    assert before == after
    args = (str(cmake.path), "--build", "build/dev", "-j", "2", *QUIET)
    assert after == Ready(
        given=Arguments("build", qt_path=qt, defines=["A=1"], jobs=2),
        chosen=chosen,
        cmake=cmake,
        lock=after.lock,
        building=Command(args, project, {OF_STEPS: ("on",)}),
        build_type="Debug",
        model=read_model(folder),
        keeps_settings=False,
        described=described,
        last=f"built {described}",
    )
    assert cmake_lines(result.err)[1:] == [after.building.text()]


def test_the_steps_of_a_dry_run(
    run: Run, project: Path, programs: dict[str, Program]
) -> None:
    steps = Recorder(project / "build/dev")
    dry = run(steps, DRY, "--verbose")
    foretold = (
        "a real run would configure build/dev, build it and run its tests; "
        "this dry run has changed nothing"
    )
    assert end(dry) == (0, f"devflow4qt: the steps say: {foretold}")
    assert steps.moments == [
        Moment(CHECK_CMAKE),
        Moment(TARGETS),
        Moment(VARIABLES),
        Moment(AFTER_BUILDING),
    ]
    assert not (project / "build").exists()
    assert steps.presets == [None]
    cmake, (ready,) = programs["cmake"], steps.ready
    assert steps.cmake == cmake
    assert (ready.chosen.place, ready.chosen.tool_build) == (Path("build/dev"), "dev")
    args = (str(cmake.path), "--build", "build/dev")
    assert steps.ready == [
        Ready(
            given=Arguments("build", defines=[], verbose=True),
            chosen=ready.chosen,
            cmake=cmake,
            lock=None,
            building=Command(args, project, {OF_STEPS: ("on",)}),
            build_type="Debug",
            model=None,
            keeps_settings=False,
            described="build/dev",
            last=foretold,
        )
    ]
    assert dry.out.splitlines() == [
        configure_line(programs, NEW),
        f"env {OF_STEPS}=on {' '.join(args)}",
    ]


@pytest.mark.parametrize("options", [(), (DRY,)])
def test_a_cmake_that_is_refused(
    options: tuple[str, ...], run: Run, project: Path
) -> None:
    """It comes before everything that is said about the build folder."""
    write_project(project, BROKEN)
    assert run(Steps(), "-DA=1").status == 1  # the next run tells about this option
    before = snapshot(project)
    steps = Recorder(project / "build/dev", refuses=CHECK_CMAKE)
    said = f"devflow4qt: {CHECK_CMAKE} refuses; choose another one\n"
    assert run(steps, *options) == (2, "", said)
    assert [moment.step for moment in steps.moments] == [CHECK_CMAKE]
    assert snapshot(project) == before


def test_a_refusal_before_configuring(run: Run, project: Path) -> None:
    folder = project / "build/dev"
    steps = Recorder(folder, refuses=BEFORE_CONFIGURING)
    result = run(steps)
    said = f"devflow4qt: {BEFORE_CONFIGURING} refuses; choose another one"
    assert end(result) == (2, said)
    assert steps.moments[-1] == Moment(BEFORE_CONFIGURING, in_use=True)
    assert cmake_lines(result.err) == []
    assert not (folder / CACHE).exists()
    assert not is_in_use(folder)
    # A dry run leaves the step out, because it can change files.
    assert run(Recorder(folder, refuses=BEFORE_CONFIGURING), DRY).status == 0


def test_a_folder_that_is_refused(run: Run, project: Path) -> None:
    """No step touches a folder that is not one of the project."""
    write_project(project / "build/dev", files={"notes.txt": "mine\n"})
    steps = Recorder(project / "build/dev")
    assert run(steps).status == 2
    assert [moment.step for moment in steps.moments] == [CHECK_CMAKE]


def test_a_refusal_before_building(run: Run, project: Path) -> None:
    folder = project / "build/dev"
    steps = Recorder(folder, refuses=BEFORE_BUILDING)
    result = run(steps)
    said = f"devflow4qt: {BEFORE_BUILDING} refuses; choose another one"
    assert end(result) == (2, said)
    assert steps.moments[-1] == Moment(BEFORE_BUILDING, configured=True, in_use=True)
    assert len(cmake_lines(result.err)) == 1
    assert (folder / CACHE).exists()
    assert not (folder / "built").exists()
    assert not is_in_use(folder)
    # A dry run cannot know it.
    assert run(Recorder(folder, refuses=BEFORE_BUILDING), DRY).status == 0


def test_a_refusal_after_building(run: Run, project: Path) -> None:
    """The run ends with it, although the build is done, and leaves the folder free."""
    folder = project / "build/dev"
    said = f"devflow4qt: {AFTER_BUILDING} refuses; choose another one"
    assert end(run(Recorder(folder, refuses=AFTER_BUILDING))) == (2, said)
    assert (folder / "built").exists()
    assert not is_in_use(folder)


@pytest.mark.parametrize("fails", ["configuring", "building"])
def test_no_step_follows_a_failure(fails: str, run: Run, project: Path) -> None:
    false = "add_custom_target(broken ALL COMMAND ${CMAKE_COMMAND} -E false)\n"
    write_project(project, BROKEN if fails == "configuring" else false)
    steps = Recorder(project / "build/dev")
    assert end(run(steps)) == (
        1,
        f"devflow4qt: {fails} build/dev with CMake failed; correct what is reported "
        "above and run the command again",
    )
    called = [CHECK_CMAKE, BEFORE_CONFIGURING]
    if fails == "building":
        called += [TARGETS, VARIABLES, BEFORE_BUILDING]
    assert [moment.step for moment in steps.moments] == called


# The targets of the steps.


# A build step of its own, outside of the default target.
RARE: Final = "add_custom_target(rare COMMAND ${CMAKE_COMMAND} -E touch rare_built)\n"


def test_the_targets_of_the_steps(
    run: Run, project: Path, programs: dict[str, Program]
) -> None:
    """They are built in one go, and stand before the options for Ninja."""
    write_project(project, STEP + RARE)
    folder = project / "build/dev"
    made = [folder / "built", folder / "rare_built"]

    def steps() -> Recorder:
        return Recorder(folder, wanted=("all", "rare"))

    result = run(steps(), "-j", "2")
    assert result.status == 0, result.err
    args = (str(programs["cmake"].path), "--build", "build/dev", "-j", "2")
    words = [*args, "--target", "all", "rare", *QUIET]
    line = f"env {OF_STEPS}=on {shlex.join(words)}"
    assert cmake_lines(result.err)[1:] == [line]
    assert [file.exists() for file in made] == [True, True]
    for file in made:
        file.unlink()
    dry = run(steps(), "-j", "2", DRY)
    assert dry.out.splitlines()[1:] == [line]
    paste(dry.out.splitlines(), project)
    assert [file.exists() for file in made] == [True, True]


def test_the_model_for_the_targets(run: Run, project: Path) -> None:
    """A real run has that of its configuring, a dry run that of the last one."""
    folder = project / "build/dev"
    new, real, later = (Recorder(folder) for _ in range(3))
    assert run(new, DRY).status == 0
    assert run(real, f"-D{BUILD_TYPE}=Release").status == 0
    model = read_model(folder)
    assert run(later, DRY).status == 0
    assert [new.models, real.models, later.models] == [[None], [model], [model]]
    assert later.chosen is not None
    assert later.chosen.folder == folder


class Forgetting(Recorder):
    """Steps that empty the log of the build program when the targets are asked for."""

    def __init__(self, folder: Path, log: Path, refuses: str = "") -> None:
        super().__init__(folder, refuses)
        self.log = log

    @override
    def targets(self, chosen: Build, model: Model | None) -> Sequence[str]:
        self.log.unlink()  # CMake has asked it by now
        return super().targets(chosen, model)


@pytest.mark.parametrize("refuses", ["", TARGETS])
def test_a_refusal_of_the_targets(
    refuses: str,
    run: Run,
    project: Path,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """It ends the run before the build program is asked for anything."""
    folder, log = project / "build/dev", tmp_path / "asked"
    ninja = tmp_path / "ninja"
    ninja.write_text(
        f'#!/bin/sh\necho "$@" >>{shlex.quote(str(log))}\n'
        f'exec {shlex.quote(str(programs["ninja"].path))} "$@"\n',
        encoding="utf-8",
    )
    ninja.chmod(0o755)
    steps = Forgetting(folder, log, refuses)
    result = run(steps, f"-DCMAKE_MAKE_PROGRAM={ninja}")
    assert not is_in_use(folder)
    if not refuses:  # without a refusal it is asked for its version, and then builds
        assert result.status == 0, result.err
        assert log.read_text(encoding="utf-8").splitlines()[0] == "--version"
        return
    said = f"devflow4qt: {TARGETS} refuses; choose another one"
    assert end(result) == (2, said)
    assert steps.moments[-1] == Moment(TARGETS, configured=True, in_use=True)
    assert len(cmake_lines(result.err)) == 1
    assert not (folder / "built").exists()
    assert not log.exists()


def test_a_refusal_of_the_targets_in_a_dry_run(
    run: Run, project: Path, programs: dict[str, Program]
) -> None:
    steps = Recorder(project / "build/dev", refuses=TARGETS)
    dry = run(steps, DRY)
    said = f"devflow4qt: {TARGETS} refuses; choose another one"
    assert end(dry) == (2, said)
    assert dry.out.splitlines() == [
        configure_line(programs, f"{NEW} --log-level=NOTICE")
    ]


# The variables of the steps.


def test_the_variables_of_the_steps(
    run: Run, project: Path, programs: dict[str, Program]
) -> None:
    """The command that builds gets them beside those of the preset, and they win."""
    write_project(
        project,
        f'file(WRITE "${{CMAKE_BINARY_DIR}}/configured" "<$ENV{{{OF_STEPS}}}>")\n'
        "add_custom_target(step ALL COMMAND sh ${CMAKE_SOURCE_DIR}/step.sh)\n",
        files={"step.sh": f'echo "$KIND, $HIDDEN, ${OF_STEPS}" > got\n'},
    )
    preset = {
        "name": "mine",
        "generator": "Ninja",
        "environment": {
            "KIND": "of $penv{WORD}",
            "HIDDEN": "<<WORD>>",  # its parts are not certain, so nobody may see it
            OF_STEPS: "",
        },
    }
    write_presets(project, preset)
    options, env = ["--preset", "mine", "--verbose"], {"WORD": "the caller"}
    dry_steps, steps = (Recorder(project / "build/mine") for _ in range(2))
    dry = run(dry_steps, *options, DRY, env=env)
    result = run(steps, *options, env=env)
    assert (dry.status, result.status) == (0, 0), result.err
    assert (project / "build/mine/configured").read_text(encoding="utf-8") == "<>"
    got = (project / "build/mine/got").read_text(encoding="utf-8")
    assert got == "of the caller, <<WORD>>, on\n"
    assert [preset and preset.name for preset in steps.presets] == ["mine"]
    building = Command(
        (str(programs["cmake"].path), "--build", "build/mine"),
        project,
        {
            "KIND": ("of ", Variable("WORD")),
            "HIDDEN": ("<<WORD>>",),
            OF_STEPS: ("on",),
        },
        untold=("HIDDEN",),
    )
    for ready in (*dry_steps.ready, *steps.ready):
        assert ready.building == building
    line = " ".join(["env", "KIND='of '\"$WORD\"", f"{OF_STEPS}=on", *building.args])
    assert dry.out.splitlines()[1] == line
    assert cmake_lines(result.err)[1] == line


# A dry run that does not know the folder.


def test_a_preset_before_cmake_is_installed(
    run: Run, project: Path, tmp_path: Path
) -> None:
    write_presets(project, {"name": "mine"})
    data = tmp_path / "data"
    steps = Recorder(project / "build/mine")
    options = ["--preset", "mine", "-j3", DRY]
    dry = run(steps, *options, env={"XDG_DATA_HOME": str(data)})
    assert end(dry) == (
        0,
        "devflow4qt: a real run would configure the preset 'mine', build it and run "
        "its tests; this dry run has changed nothing",
    )
    assert steps.moments == [
        Moment(CHECK_CMAKE),
        Moment(VARIABLES),
        Moment(FORETELL),
    ]
    assert steps.presets == [None]
    cmake = f"{data}/devflow4qt/programs/cmake-4.4.5/cmake/data/bin/cmake"
    args = (cmake, "--build", "FOLDER", "-j", "3")
    building = Command(args, project, {OF_STEPS: ("on",)})
    assert steps.foretold == [(building, None)]
    commands = notices(dry.err)[0].partition(" a real run then starts: ")[2]
    configuring, *others = commands.split(" && ")
    assert configuring.endswith(f"{cmake} --preset mine -B FOLDER --log-level=NOTICE")
    assert others == [
        f"env {OF_STEPS}=on {' '.join(args)}",
        "ctest --test-dir FOLDER",
        "echo 'a b'",
    ]
    # Nothing without its folder can be pasted: these two install the programs.
    assert len(dry.out.splitlines()) == 2
    assert not cmake_lines(dry.out)


def test_a_cmake_that_is_refused_before_it_is_installed(
    run: Run, project: Path, tmp_path: Path
) -> None:
    write_presets(project, {"name": "mine"})
    steps = Recorder(project / "build/mine", refuses=CHECK_CMAKE)
    options, env = ["--preset", "mine", DRY], {"XDG_DATA_HOME": str(tmp_path / "data")}
    dry = run(steps, *options, env=env)
    said = f"devflow4qt: {CHECK_CMAKE} refuses; choose another one\n"
    assert (dry.status, dry.err) == (2, said)
    assert steps.cmake is not None
    assert (steps.cmake.version, steps.cmake.path.exists()) == ("4.4.5", False)


@pytest.mark.parametrize(
    ("options", "build_type"),
    [
        (["-DOTHER=1"], None),
        ([f"-D{BUILD_TYPE}=Debug", f"-D{BUILD_TYPE}:STRING=Release"], "Release"),
        ([f"-D{BUILD_TYPE}="], ""),
    ],
)
def test_the_build_type_before_cmake_is_installed(
    options: list[str],
    build_type: str | None,
    run: Run,
    project: Path,
    tmp_path: Path,
) -> None:
    """Only an option can tell it, because nobody knows the preset and its folder."""
    write_presets(project, {"name": "mine", "cacheVariables": {BUILD_TYPE: "Debug"}})
    steps = Recorder(project / "build/mine")
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    assert run(steps, "--preset", "mine", *options, DRY, env=env).status == 0
    assert [known for _, known in steps.foretold] == [build_type]


def test_what_a_dry_run_says_about_the_command_that_builds(
    run: Run, project: Path
) -> None:
    """It is not the last one when a step follows."""
    write_presets(project, {"name": "mine"})
    dry = run(Recorder(project / "build/mine"), "--preset", "mine", DRY)
    assert notices(dry.err)[1:] == [
        "only a real run can find out whether the command that builds ends with "
        "-- --quiet, which leaves out the progress of Ninja"
    ]


# The build type in a dry run: of -D, else the preset, else the folder, else the tool.

# Prepares a project, and returns the options of both runs.
type Case = Callable[[Run, Path, dict[str, Program]], list[str]]


def preset_with(project: Path, build_type: str | None) -> list[str]:
    """Write the preset `mine` with a build type, and return the options for it."""
    values = {} if build_type is None else {BUILD_TYPE: build_type}
    write_presets(project, {"name": "mine", "cacheVariables": values})
    return ["--preset", "mine"]


def an_option(run: Run, project: Path, _: dict[str, Program]) -> list[str]:
    options = preset_with(project, "Release")
    assert run(Steps(), *options).status == 0
    preset_with(project, "MinSizeRel")
    return [*options, f"-D{BUILD_TYPE}=Debug", f"-D{BUILD_TYPE}:STRING=RelWithDebInfo"]


def the_preset(run: Run, project: Path, _: dict[str, Program]) -> list[str]:
    options = preset_with(project, "Release")
    assert run(Steps(), *options).status == 0
    return preset_with(project, "MinSizeRel")


def the_folder(run: Run, project: Path, _: dict[str, Program]) -> list[str]:
    assert run(Steps(), f"-D{BUILD_TYPE}=Release").status == 0
    return []


def the_folder_of_a_preset(run: Run, project: Path, _: dict[str, Program]) -> list[str]:
    options = preset_with(project, None)
    assert run(Steps(), *options, f"-D{BUILD_TYPE}=Release").status == 0
    return options


def the_folder_where_plain_cmake_has_failed(
    run: Run, project: Path, programs: dict[str, Program]
) -> list[str]:
    write_project(project, BROKEN)
    options = ("-G", "Ninja", f"-D{BUILD_TYPE}=Release")
    assert plain_cmake(programs, project, *options).returncode == 1
    write_project(project, STEP)
    return []


def the_tool(run: Run, project: Path, _: dict[str, Program]) -> list[str]:
    return ["--preset", "release"]


def an_option_of_a_failed_run(
    run: Run, project: Path, _: dict[str, Program]
) -> list[str]:
    write_project(project, BROKEN)
    assert run(Steps(), f"-D{BUILD_TYPE}=Release").status == 1
    write_project(project, STEP)
    return []


def nobody(run: Run, project: Path, _: dict[str, Program]) -> list[str]:
    return preset_with(project, None)


def nobody_after_a_failed_run(
    run: Run, project: Path, _: dict[str, Program]
) -> list[str]:
    """CMake forgets the cache of such a run."""
    write_project(project, BROKEN)
    assert run(Steps(), *preset_with(project, "Release")).status == 1
    write_project(project, STEP)
    return preset_with(project, None)


def an_empty_option(run: Run, project: Path, _: dict[str, Program]) -> list[str]:
    assert run(Steps()).status == 0
    return [f"-D{BUILD_TYPE}="]


def a_folder_of_plain_cmake_without_one(
    run: Run, project: Path, programs: dict[str, Program]
) -> list[str]:
    """The tool gives it none, although `release` is a Release build."""
    folder = "build/release"
    assert plain_cmake(programs, project, "-G", "Ninja", folder=folder).returncode == 0
    return ["--preset", "release"]


def a_folder_of_a_preset_without_one(
    run: Run, project: Path, _: dict[str, Program]
) -> list[str]:
    write_project(project, "enable_language(C)\n")  # so the cache has an empty one
    options = preset_with(project, None)
    assert run(Steps(), *options).status == 0
    return options


def a_failure_of_plain_cmake_without_one(
    run: Run, project: Path, programs: dict[str, Program]
) -> list[str]:
    """The tool gives such a folder the settings that it lacks."""
    write_project(project, f"enable_language(C)\n{BROKEN}")
    assert plain_cmake(programs, project, "-G", "Ninja").returncode == 1
    write_project(project, STEP)
    return []


@pytest.mark.parametrize(
    ("case", "build_type"),
    [
        (an_option, "RelWithDebInfo"),
        (an_empty_option, ""),
        (an_option_of_a_failed_run, "Release"),
        (the_preset, "MinSizeRel"),
        (the_folder, "Release"),
        (the_folder_of_a_preset, "Release"),
        (the_folder_where_plain_cmake_has_failed, "Release"),
        (a_folder_of_plain_cmake_without_one, ""),
        (a_folder_of_a_preset_without_one, ""),
        (the_tool, "Release"),
        (a_failure_of_plain_cmake_without_one, "Debug"),
        (nobody, None),
        (nobody_after_a_failed_run, None),
    ],
)
def test_the_build_type(
    case: Case,
    build_type: str | None,
    run: Run,
    project: Path,
    programs: dict[str, Program],
) -> None:
    """The real run after it has the same one, and none where a dry run knows none."""
    options = case(run, project, programs)
    dry_steps, steps = (Recorder(project) for _ in range(2))
    assert run(dry_steps, *options, DRY).status == 0
    result = run(steps, *options)
    assert result.status == 0, result.err
    assert [ready.build_type for ready in dry_steps.ready] == [build_type]
    assert steps.ready[-1].build_type == (build_type or "")


def test_a_build_type_of_the_project(run: Run, project: Path) -> None:
    """What CMake has generated counts, not what its cache says."""
    write_project(project, f"set({BUILD_TYPE} Release)\n{STEP}")
    steps = Recorder(project)
    assert run(steps).status == 0
    assert steps.ready[-1].build_type == "Release"


# What is known of an earlier run.


def test_a_folder_that_keeps_its_settings(run: Run, project: Path) -> None:
    """It does so from its second run on, as long as it has a cache."""

    def keeps(*options: str) -> set[bool]:
        steps = Recorder(project)
        assert run(steps, *options).status == 0
        return {ready.keeps_settings for ready in steps.ready}

    assert [keeps(DRY), keeps(), keeps(DRY), keeps()] == [
        {False},
        {False},
        {True},
        {True},
    ]
    (project / "build/dev" / CACHE).unlink()
    assert [keeps(DRY), keeps()] == [{False}, {False}]


def model_of_a_dry_run(run: Run, project: Path) -> Model | None:
    steps = Recorder(project)
    dry = run(steps, DRY)
    assert dry.status == 0, dry.err
    return steps.ready[-1].model


def test_the_model_of_the_last_configuring(run: Run, project: Path) -> None:
    steps = Recorder(project)
    assert run(steps, f"-D{BUILD_TYPE}=Release").status == 0
    model = steps.ready[-1].model
    assert model is not None
    assert model.build_type == "Release"
    assert model_of_a_dry_run(run, project) == model


@pytest.mark.parametrize("state", ["plain CMake", "no cache", "refused"])
def test_a_folder_without_a_model(
    state: str,
    run: Run,
    project: Path,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """Nobody has asked CMake, or the next configuring begins anew."""
    folder = project / "build/dev"
    if state == "plain CMake":
        assert plain_cmake(programs, project, "-G", "Ninja").returncode == 0
    elif state == "no cache":
        assert run(Steps()).status == 0
        (folder / CACHE).unlink()
    else:  # CMake has generated the build with another Qt than the one that was named
        qt, other = (fake_qt(tmp_path / v, v) for v in ("6.8.3", "6.10.1"))
        write_project(project, f'set(Qt6_ROOT "{other}")\n{WITH_QT}')
        assert run(Steps(), "--qt-path", str(qt)).status == 1
    if state != "plain CMake":
        assert read_model(folder).generator == "Ninja"  # there is one all the same
    assert model_of_a_dry_run(run, project) is None


@pytest.mark.parametrize("damage", ["cut off", "another form", "a part is gone"])
def test_a_broken_reply_of_cmake(damage: str, run: Run, project: Path) -> None:
    """It does not end the dry run, which prints the same as before."""
    assert run(Steps()).status == 0
    before = run(Steps(), DRY)
    reply = project / "build/dev/.cmake/api/v1/reply"
    (index,) = reply.glob("index-*.json")
    text = index.read_text(encoding="utf-8")
    if damage == "cut off":
        index.write_text(text[: len(text) // 2], encoding="utf-8")
    elif damage == "another form":
        index.write_text(json.dumps([text]), encoding="utf-8")
    else:
        next(reply.glob("codemodel-*.json")).unlink()
    assert model_of_a_dry_run(run, project) is None
    assert run(Steps(), DRY) == before

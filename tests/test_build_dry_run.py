"""`devflow4qt build --dry-run`: it prints what a real run prints, and changes nothing.

A case prepares a project. Then a dry run and a real run follow each other, and the lines
of the first one on standard output are compared with the commands that the second one
prints to standard error. So the dry run cannot describe another build.
"""

import json
import os
import re
import shlex
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import CACHE, read_cache
from devflow4qt.folder import locked
from devflow4qt.output import Output
from devflow4qt.programs import Program
from tests.support import (
    BROKEN,
    BUILT,
    ISOLATED,
    NEW,
    PREFIXES,
    STEP,
    Result,
    cmake_lines,
    configure_line,
    end,
    fake_qt,
    lock,
    not_as_root,
    notices,
    paste,
    plain_cmake,
    snapshot,
    write_presets,
    write_project,
    write_pyproject,
)

type Tool = Callable[..., Result]

DRY: Final = "--dry-run"
WITH_QT: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"
OPTIONAL_QT: Final = f"{ISOLATED}find_package(Qt6 QUIET)\n{STEP}"
PACKAGE: Final = "lib/cmake/Qt6"  # the folder of Qt6Config.cmake in a Qt
QUIET: Final = " -- --quiet"
# The notices of a dry run begin like this.
ONLY: Final = "only a real run can find out "
WHETHER_QUIET: Final = (
    f"{ONLY}whether the command that builds ends with -- --quiet, which leaves out "
    "the progress of Ninja"
)
UV_ADDRESS: Final = "https://docs.astral.sh/uv/getting-started/installation/"
# A line that installs a program, as the tool prints it.
INSTALLS: Final = re.compile(r"mkdir -p \S+ && \S+ pip install .* && mv -T \S+ \S+")
SEVERAL: Final = "Ninja Multi-Config"


def which_qt(folder: str = "build/dev") -> str:
    """Return the notice for a run in which nobody says which Qt CMake takes."""
    return (
        f"{ONLY}whether there is a Qt that fits, and which one CMake takes for {folder}"
    )


def would_build(folder: str = "build/dev", with_qt: str = "") -> tuple[int, str]:
    """Return the end of a dry run."""
    return (
        0,
        f"devflow4qt: a real run would configure {folder}{with_qt} and then build it; "
        "this dry run has changed nothing",
    )


def commands(result: Result) -> list[str]:
    """Return the lines of a real run with which it has started programs."""
    of_cmake = cmake_lines(result.err)
    return [
        line
        for line in result.err.splitlines()
        if line in of_cmake or INSTALLS.fullmatch(line)
    ]


@dataclass
class Place:
    """A project, what is around it, and the programs that change it.

    Everything that a run can change is below `root`, also HOME and the folder of data. The
    programs of the tool are there through links, unless a case removes them.
    """

    tool: Tool
    programs: dict[str, Program]
    root: Path
    env: dict[str, str] = field(default_factory=dict)

    @property
    def project(self) -> Path:
        return self.root / "demo"

    @property
    def data(self) -> Path:
        return self.root / "data/devflow4qt"

    def write(self, body: str = STEP, languages: str = "NONE") -> None:
        write_project(self.project, body, languages=languages)

    def qt(self, version: str = "6.8.3") -> Path:
        return fake_qt(self.root / f"qt/{version}", version)

    def run(self, *options: str) -> Result:
        env = {"XDG_DATA_HOME": str(self.data.parent), **self.env}
        return self.tool("build", *options, cwd=self.project, env=env)

    def build(self, *options: str, status: int = 0) -> None:
        """Run the tool to prepare the folder."""
        result = self.run(*options)
        assert result.status == status, result.err

    def plain(self, *options: str, status: int = 0) -> None:
        """Run plain CMake in `build/dev`."""
        ran = plain_cmake(self.programs, self.project, *options, env=self.env)
        assert ran.returncode == status, ran.stderr


@pytest.fixture
def place(tool: Tool, programs: dict[str, Program], tmp_path: Path) -> Place:
    found = Place(tool, programs, tmp_path)
    found.write()
    (found.data / "programs").mkdir(parents=True)
    for program in programs.values():
        folder = next(
            above for above in program.path.parents if above.parent.name == "programs"
        )
        (found.data / "programs" / folder.name).symlink_to(folder)
    return found


# Each case prepares the project, and returns the options of both runs and a part of the
# line that configures. The part shows that the case is what its name says.
type Case = Callable[[Place], tuple[list[str], str]]


def new_folder(at: Place) -> tuple[list[str], str]:
    return [], " -B build/dev -G Ninja "


def new_folder_with_options(at: Place) -> tuple[list[str], str]:
    options = ["-DA=x 'y'", "-DB=1", "--jobs", "3", "--preset", "release"]
    return options, " -DCMAKE_BUILD_TYPE=Release "


def new_folder_and_details(at: Place) -> tuple[list[str], str]:
    return ["--verbose"], "USE_LINK_PATH=ON"


def existing(at: Place) -> tuple[list[str], str]:
    at.build("-DA=1")
    return ["-DB=2"], " -B build/dev -DB=2 "


def only_the_record_is_left(at: Place) -> tuple[list[str], str]:
    at.write(WITH_QT)
    at.build(f"--qt-path={at.qt()}")
    (at.project / "build/dev" / CACHE).unlink()
    return [], f"QT_ROOT={at.qt()} "


def after_a_failure(at: Place) -> tuple[list[str], str]:
    at.write(BROKEN)
    at.build("-DA=1", "-DB=1", status=1)
    at.write()
    return ["-DB=2"], " --fresh -B build/dev -G Ninja "


def variables_of_failed_runs(at: Place) -> tuple[list[str], str]:
    at.write(BROKEN)
    at.build("-DA=1", status=1)
    at.write()
    return [], " -DA=1 "


def qt_of_a_failed_run(at: Place) -> tuple[list[str], str]:
    at.write(BROKEN)
    at.build(f"--qt-path={at.qt()}", status=1)
    at.write(WITH_QT)
    return [], f"Qt6_ROOT={at.qt()} "


def made_by_plain_cmake(at: Place) -> tuple[list[str], str]:
    # With the Ninja of the tool: a dry run does not ask another one what it can do.
    (ninja,) = at.data.glob("programs/ninja-*/bin/ninja")
    at.plain("-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}")
    return [], " -B build/dev --log-level"


def made_with_makefiles(at: Place) -> tuple[list[str], str]:
    at.plain("-G", "Unix Makefiles")
    return [], " -B build/dev --log-level"


def left_by_plain_cmake_after_a_failure(at: Place) -> tuple[list[str], str]:
    at.write(BROKEN)
    at.plain("-DCMAKE_BUILD_TYPE=Release", status=1)
    at.write()
    return [], " -B build/dev -DCMAKE_INSTALL_RPATH"


def ninja_is_gone(at: Place) -> tuple[list[str], str]:
    gone = at.root / "ninja"
    gone.symlink_to(at.programs["ninja"].path)
    at.plain("-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={gone}")
    gone.unlink()
    return [], " -B build/dev -DCMAKE_MAKE_PROGRAM="


def ninja_of_the_user(at: Place) -> tuple[list[str], str]:
    old = at.root / "old-ninja"
    old.write_text(
        '#!/bin/sh\n[ "$1" = --version ] && { echo 1.10.2; exit; }\n'
        f'exec {at.programs["ninja"].path} "$@"\n',
        encoding="utf-8",
    )
    old.chmod(0o755)
    return [f"-DCMAKE_MAKE_PROGRAM={old}"], "/old-ninja "


def makefiles_of_the_user(at: Place) -> tuple[list[str], str]:
    return ["-DCMAKE_GENERATOR=Unix Makefiles"], "'-DCMAKE_GENERATOR=Unix Makefiles' "


def new_preset(at: Place) -> tuple[list[str], str]:
    at.write(WITH_QT)
    qt = at.qt()
    preset = {"name": "mine", "cacheVariables": {"Qt6_DIR": str(qt / PACKAGE)}}
    write_presets(at.project, {**preset, "environment": {"KIND": "$penv{WORD} x"}})
    at.env["WORD"] = "of the caller"
    # Without `--verbose`, the line that builds depends on the generator of the preset.
    return ["--preset", "mine", "--verbose"], f"Qt6_ROOT={qt} "


def existing_preset(at: Place) -> tuple[list[str], str]:
    write_presets(at.project, {"name": "mine", "binaryDir": "${sourceDir}/../out"})
    at.build("--preset", "mine")
    return ["--preset", "mine"], f" --preset mine -B {at.root}/out --log-level"


def preset_with_makefiles(at: Place) -> tuple[list[str], str]:
    write_presets(at.project, {"name": "dev", "generator": "Unix Makefiles"})
    at.build()
    return [], " --preset dev -B build/dev --log-level"


def asan(at: Place) -> tuple[list[str], str]:
    at.env["CXXFLAGS"] = "-Wall"
    return ["--preset", "asan"], ' CXXFLAGS="$CXXFLAGS"'


def existing_asan(at: Place) -> tuple[list[str], str]:
    at.build("--preset", "asan")
    return ["--preset", "asan"], " -B build/asan --log-level"


def named_qt(at: Place) -> tuple[list[str], str]:
    at.write(WITH_QT)
    return ["--qt-path", str(at.qt())], f"Qt6_ROOT={at.qt()} "


def named_qt_in_a_variable(at: Place) -> tuple[list[str], str]:
    at.write(WITH_QT)
    return [f"-DQt6_DIR={at.qt() / PACKAGE}"], f"Qt6_ROOT={at.qt()} "


def folder_that_keeps_its_qt(at: Place) -> tuple[list[str], str]:
    at.write(WITH_QT)
    at.env[PREFIXES] = str(at.qt())
    at.build()
    at.env[PREFIXES] = str(at.qt("6.10.1"))
    return [], f"Qt6_ROOT={at.qt()} "


def qt_that_was_not_found(at: Place) -> tuple[list[str], str]:
    at.write(OPTIONAL_QT)
    at.build()
    return [], " -UQt6_DIR "


def new_computer(at: Place) -> tuple[list[str], str]:
    shutil.rmtree(at.data)
    return [], " -B build/dev -G Ninja "


def programs_are_gone(at: Place) -> tuple[list[str], str]:
    """The folder names the Ninja of the tool, which only a real run installs again."""
    at.build()
    shutil.rmtree(at.data)
    return [], " -B build/dev --log-level"


def version_of_the_project(at: Place) -> tuple[list[str], str]:
    write_pyproject(at.project, '"cmake==4.4.4"')
    lock(at.project)
    return [], "/cmake-4.4.4/cmake/data/bin/cmake "


CASES: Final[list[Case]] = [
    new_folder,
    new_folder_with_options,
    new_folder_and_details,
    existing,
    only_the_record_is_left,
    after_a_failure,
    variables_of_failed_runs,
    qt_of_a_failed_run,
    made_by_plain_cmake,
    made_with_makefiles,
    left_by_plain_cmake_after_a_failure,
    ninja_is_gone,
    ninja_of_the_user,
    makefiles_of_the_user,
    new_preset,
    existing_preset,
    preset_with_makefiles,
    asan,
    existing_asan,
    named_qt,
    named_qt_in_a_variable,
    folder_that_keeps_its_qt,
    qt_that_was_not_found,
    new_computer,
    programs_are_gone,
    version_of_the_project,
]


@pytest.mark.parametrize("case", CASES)
def test_a_dry_run_prints_what_a_real_run_prints(case: Case, place: Place) -> None:
    """And it changes nothing: neither a file nor its time, also no link and no folder."""
    options, part = case(place)
    before = snapshot(place.root)
    dry = place.run(*options, DRY)
    assert snapshot(place.root) == before
    real = place.run(*options)
    assert (dry.status, real.status) == (0, 0), dry.err + real.err
    assert dry.out.splitlines() == commands(real)
    configure, build = cmake_lines(dry.out)
    assert part in configure
    assert " --build " in build


@pytest.mark.parametrize("retry", [False, True])
def test_the_generator_of_a_preset_is_not_known(*, retry: bool, place: Place) -> None:
    """CMake does not tell it, and after a failure the preset can have another one."""
    write_presets(place.project, {"name": "mine"})
    if retry:
        place.write(BROKEN)
        place.build("--preset", "mine", status=1)
        place.write()
    dry = place.run("--preset", "mine", DRY)
    assert dry.status == 0
    assert notices(dry.err) == [which_qt("build/mine"), WHETHER_QUIET]
    configure, build = commands(place.run("--preset", "mine"))
    assert dry.out.splitlines() == [configure, build.removesuffix(QUIET)]
    assert build.endswith(QUIET)


@pytest.mark.scenario("cli", "Dry run with a program of the project")
@pytest.mark.parametrize("named_by", ["an option", "the cache", "a preset"])
def test_a_build_program_of_the_project_is_not_started(
    named_by: str, place: Place
) -> None:
    """Not even for its version: nobody knows what such a program does."""
    started, own = place.root / "started", place.root / "own-ninja"
    ninja = place.programs["ninja"].path
    own.write_text(f'#!/bin/sh\ntouch {started}\nexec {ninja} "$@"\n', "utf-8")
    own.chmod(0o755)
    options, folder = [f"-DCMAKE_MAKE_PROGRAM={own}"], "build/dev"
    if named_by == "the cache":
        place.plain("-G", "Ninja", *options)
        started.unlink()
        options = []
    if named_by == "a preset":
        values = {"CMAKE_MAKE_PROGRAM": str(own)}
        preset = {"name": "mine", "generator": "Ninja", "cacheVariables": values}
        write_presets(place.project, preset)
        options, folder = ["--preset", "mine"], "build/mine"
    dry = place.run(*options, DRY)
    assert (dry.status, started.exists()) == (0, False)
    assert notices(dry.err) == [which_qt(folder), WHETHER_QUIET]
    *others, build = commands(place.run(*options))
    assert started.exists()
    assert build.endswith(QUIET)
    assert dry.out.splitlines() == [*others, build.removesuffix(QUIET)]


def test_the_version_of_ninja_is_not_known(place: Place) -> None:
    """Which line of the lock file counts, only uv can say when it installs."""
    write_pyproject(place.project, "\"ninja==1.13.0 ; sys_platform == 'linux'\"")
    lock(place.project)
    dry = place.run(DRY)
    assert dry.status == 0
    assert notices(dry.err) == [
        f"{ONLY}which version of ninja is for this computer",
        which_qt(),
        WHETHER_QUIET,
    ]
    real = commands(place.run())
    assert dry.out.splitlines() == [*real[:-1], real[-1].removesuffix(QUIET)]


def test_the_place_of_an_older_ninja_is_not_known(place: Place) -> None:
    """Its package has the program elsewhere, which only the installed package shows."""
    write_pyproject(place.project, '"cmake==4.4.4", "ninja==1.11.1.1"')
    lock(place.project)
    dry = place.run(DRY)
    assert notices(dry.err) == [
        f"{ONLY}where the package of ninja 1.11.1.1 has its program; the commands name "
        "the place of newer packages",
        which_qt(),
    ]
    real = commands(place.run())
    ninja = "/ninja-1.11.1.1/bin/ninja "
    assert ninja in dry.out
    assert ninja not in "\n".join(real)
    assert dry.out.splitlines() == [
        line.replace("/ninja/data/bin/ninja ", "/bin/ninja ") for line in real
    ]
    assert notices(place.run(DRY).err) == [which_qt()]  # it is installed now


# What a dry run says besides the lines.


def test_a_dry_run_without_a_name_for_a_qt(place: Place) -> None:
    dry = place.run(DRY)
    assert end(dry) == would_build()
    assert dry.err.splitlines()[:-1] == [f"devflow4qt: notice: {which_qt()}"]


def test_a_dry_run_with_a_qt_that_is_certain(place: Place) -> None:
    """One that `--qt-path` or the folder names; the folder is mentioned as it is named."""
    place.write(WITH_QT)
    qt, other = place.qt(), place.qt("6.10.1")
    with_qt = f" with Qt 6.8.3 in {qt}"
    for _ in range(2):  # a new folder, and one that has this Qt
        options = ["--qt-path", str(qt)]
        dry = place.run(*options, DRY)
        assert end(dry) == would_build(with_qt=with_qt)
        assert notices(dry.err) == []
        place.build(*options)
    place.env[PREFIXES] = str(other)
    dry = place.run(DRY)
    assert (end(dry), notices(dry.err)) == (would_build(with_qt=with_qt), [])


def test_a_qt_that_cmake_need_not_take(place: Place) -> None:
    """The folders of `CMAKE_PREFIX_PATH` can also be there for other libraries."""
    qt, new = place.qt(), place.qt("6.10.1")
    name = f"Qt {{}} in {{}} (named by -D{PREFIXES})"
    old_name = name.format("6.8.3", qt)
    either = f"{old_name} or {name.format('6.10.1', new)}"
    for value, names in ((f"{qt};{qt}", old_name), (f"{qt};{new}", either)):
        dry = place.run(f"-D{PREFIXES}={value}", DRY)
        assert end(dry) == would_build()
        assert notices(dry.err) == [f"{ONLY}whether CMake takes {names} for build/dev"]


def test_a_project_that_does_without_the_qt_of_the_folder(place: Place) -> None:
    """The last line of the dry run does not say with which Qt the build is made."""
    place.write(WITH_QT)
    qt = place.qt()
    place.build("--qt-path", str(qt))
    place.write()
    with_qt = f" with Qt 6.8.3 in {qt}"
    assert end(place.run(DRY)) == would_build(with_qt=with_qt)
    assert end(place.run()) == (0, BUILT)


def test_the_qt_of_the_folder_is_gone(place: Place) -> None:
    place.write(WITH_QT)
    qt = place.qt()
    place.build("--qt-path", str(qt))
    shutil.rmtree(qt)
    dry = place.run(DRY)
    assert (end(dry), notices(dry.err)) == (would_build(), [which_qt()])


def test_the_lines_of_a_dry_run_build_the_project(place: Place) -> None:
    """They also install the programs, in an empty folder of data."""
    shutil.rmtree(place.data)
    dry = place.run("-DA=x 'y'", "--jobs", "2", DRY)
    assert not place.data.exists()
    assert len(dry.out.splitlines()) == 4
    paste(dry.out.splitlines(), place.project)
    assert (place.project / "build/dev/built").exists()
    cache = read_cache(place.project / "build/dev")
    assert cache["A"] == "x 'y'"
    assert Path(cache["CMAKE_MAKE_PROGRAM"]).is_relative_to(place.data)
    result = place.run()  # nothing is left to install
    assert (result.status, len(commands(result))) == (0, 2)


def test_a_folder_in_use(place: Place) -> None:
    """A dry run neither waits for another run nor gets in its way."""
    place.build()
    with locked(place.project / "build/dev", Output()):
        assert place.run().status == 1
        assert end(place.run(DRY)) == would_build()


@pytest.mark.scenario("cli", "Dry run on a new computer")
@pytest.mark.parametrize("uv", ["there", "missing"])
def test_a_dry_run_on_a_new_computer(
    uv: str, place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a compiler, `asan` is asked too, which would name one that is there."""
    place.write(WITH_QT, languages="CXX")
    shutil.rmtree(place.data)
    tools = place.root / "bin"
    tools.mkdir()
    program = str(tools / "uv")
    if uv == "there":
        Path(program).symlink_to(os.environ.get("UV") or str(shutil.which("uv")))
    monkeypatch.delenv("UV", raising=False)  # `uv run` sets it
    place.env["PATH"] = str(tools)
    before = snapshot(place.root)
    for name in ("dev", "asan"):
        dry = place.run("--preset", name, DRY)
        assert end(dry) == would_build(f"build/{name}")
        install_cmake, install_ninja, configure, build = dry.out.splitlines()
        for line, package in ((install_cmake, "cmake"), (install_ninja, "ninja")):
            assert INSTALLS.fullmatch(line)
            words = shlex.split(line)
            assert words[4] == (program if uv == "there" else "uv")
            assert f" {package}==" in line
        folder = place.data / "programs/cmake-4.4.5"
        assert f"{folder}/cmake/data/bin/cmake -B build/{name} " in configure
        assert "CC=" not in configure
        assert build == (
            f"{folder}/cmake/data/bin/cmake --build build/{name} -- --quiet"
        )
        missing = [
            f"uv is not there, and a real run needs it to install {package}: "
            f"{UV_ADDRESS}"
            for package in ("cmake", "ninja")
        ]
        assert notices(dry.err) == [
            *(missing if uv == "missing" else []),
            which_qt(f"build/{name}"),
        ]
    assert snapshot(place.root) == before


def test_a_cmake_of_the_project_and_no_uv(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CMake of the tool is there, but nobody knows whether it is the right one."""
    started = place.root / "started"
    folder = place.data / "programs/cmake-4.4.5"
    folder.unlink()
    program = folder / "cmake/data/bin/cmake"
    program.parent.mkdir(parents=True)
    program.write_text(f"#!/bin/sh\ntouch '{started}'\nexit 1\n", encoding="utf-8")
    program.chmod(0o755)
    write_pyproject(place.project, '"cmake==3.28.3"')
    (place.project / "uv.lock").touch()
    write_presets(place.project, {"name": "one"})
    monkeypatch.delenv("UV", raising=False)
    place.env["PATH"] = str(place.root / "no programs")
    before = snapshot(place.root)
    dry = place.run("--verbose", DRY)
    assert end(dry) == would_build()
    assert not started.exists()
    assert snapshot(place.root) == before
    cmake = f"{place.data}/programs/cmake-VERSION/cmake/data/bin/cmake"
    configure, build = dry.out.splitlines()
    assert configure.startswith(f"{cmake} -B build/dev -G Ninja ")
    assert build == f"{cmake} --build build/dev"
    lock_file = f"{place.project}/uv.lock"
    assert notices(dry.err)[:2] == [
        f"{ONLY}which versions {lock_file} fixes, because uv is not there",
        f"uv is not there, and a real run needs it to read {lock_file}: {UV_ADDRESS}",
    ]
    assert "4.4.5" not in dry.out + dry.err


def test_a_broken_installation(place: Place) -> None:
    """A real run ends there, so the dry run says it, and still prints the lines."""
    folder = place.data / "programs/cmake-4.4.5"
    folder.unlink()
    folder.mkdir()
    dry = place.run(DRY)
    problem = f"{folder} has no program cmake; remove this folder"
    assert end(dry) == would_build()
    assert notices(dry.err) == [
        f"a real run would fail, because {problem}",
        which_qt(),
    ]
    assert dry.out.splitlines()[0].startswith(f"{folder}/cmake/data/bin/cmake -B ")
    real = place.run()
    assert end(real) == (1, f"devflow4qt: {problem} and run the command again")


# Settings that are wrong: the end is that of a real run.


def other_qt(at: Place) -> tuple[list[str], str]:
    at.write(WITH_QT)
    at.build("--qt-path", str(at.qt()))
    return ["--qt-path", str(at.qt("6.10.1"))], "build/dev has Qt 6.8.3 in "


def folder_of_another_project(at: Place) -> tuple[list[str], str]:
    other = write_project(at.root / "other", STEP)
    at.plain("-S", str(other))
    return [], " is the build folder of another project, "


def folder_of_nobody(at: Place) -> tuple[list[str], str]:
    write_project(at.project / "build/dev", files={"notes.txt": "mine\n"})
    return [], " is not empty, and no CMakeCache.txt "


def moved_folder(at: Place) -> tuple[list[str], str]:
    at.build("--preset", "release")
    (at.project / "build/release").rename(at.project / "build/dev")
    return [], "the project or its build folder was moved or copied"


def reserved_folder(at: Place) -> tuple[list[str], str]:
    write_presets(at.project, {"name": "mine", "binaryDir": "${sourceDir}/build/check"})
    return ["--preset", "mine"], "which the tool keeps for itself"


def file_in_the_way(at: Place) -> tuple[list[str], str]:
    (at.project / "build").write_text("a file\n", encoding="utf-8")
    return [], "build/dev as the build folder: Not a directory; remove what is in"


def file_in_the_place_of_the_folder(at: Place) -> tuple[list[str], str]:
    (at.project / "build").mkdir()
    (at.project / "build/dev").write_text("a file\n", encoding="utf-8")
    return [], "build/dev as the build folder: File exists; remove what is in its way"


def link_to_nothing(at: Place) -> tuple[list[str], str]:
    (at.project / "build").mkdir()
    (at.project / "build/dev").symlink_to("nothing")
    return [], "build/dev as the build folder: File exists; remove what is in its way"


def unknown_name(at: Place) -> tuple[list[str], str]:
    write_presets(at.project, {"name": "mine"})
    return ["--preset", "none"], "there is no build 'none'; choose one of dev, release,"


def preset_that_cmake_refuses(at: Place) -> tuple[list[str], str]:
    write_presets(at.project, {"name": "mine", "inherits": "no such"})
    return [], "CMake cannot read the presets of the project; correct what it reports"


def folder_without_a_qt(at: Place) -> tuple[list[str], str]:
    return ["--qt-path", str(at.root)], " leads to no Qt 6; "


def two_names(at: Place) -> tuple[list[str], str]:
    options = [f"--qt-path={at.qt()}", f"-DQt6_DIR={at.qt('6.10.1') / PACKAGE}"]
    return options, "; name only one"


def lock_file_that_does_not_fit(at: Place) -> tuple[list[str], str]:
    write_pyproject(at.project, '"cmake==4.4.4"')
    lock(at.project)
    write_pyproject(at.project, '"cmake==4.4.5"')
    return [], "/uv.lock does not give the versions of the group dev; "


REFUSALS: Final[list[Case]] = [
    other_qt,
    folder_of_another_project,
    folder_of_nobody,
    moved_folder,
    reserved_folder,
    file_in_the_way,
    file_in_the_place_of_the_folder,
    link_to_nothing,
    unknown_name,
    preset_that_cmake_refuses,
    folder_without_a_qt,
    two_names,
    lock_file_that_does_not_fit,
]


@pytest.mark.parametrize("case", REFUSALS)
def test_a_dry_run_refuses_what_a_real_run_refuses(case: Case, place: Place) -> None:
    options, part = case(place)
    before = snapshot(place.root)
    dry = place.run(*options, DRY)
    assert snapshot(place.root) == before
    real = place.run(*options)
    assert (dry.status, dry.out) == (2, "")
    assert part in dry.last
    # uv says how long it has looked.
    said = [re.sub(r"in \d+ms", "", result.err) for result in (dry, real)]
    assert (dry.status, said[0]) == (real.status, said[1])


@not_as_root
def test_a_folder_that_cannot_be_made(place: Place) -> None:
    write_presets(place.project, {"name": "mine", "binaryDir": f"{place.root}/no/out"})
    away = place.root / "no"
    away.mkdir(mode=0o555)
    dry = place.run("--preset", "mine", DRY)
    assert end(dry) == (
        2,
        f"devflow4qt: cannot use {away}/out as the build folder: Permission denied; "
        "remove what is in its way, or allow reading and writing there",
    )
    assert end(place.run("--preset", "mine")) == end(dry)


@pytest.mark.parametrize("made_by", ["plain CMake", "an option", "a preset"])
def test_a_generator_with_several_configurations(made_by: str, place: Place) -> None:
    """A dry run sees it in the cache or in the options, and ends as a real run does."""
    options, first = [f"-DCMAKE_GENERATOR={SEVERAL}"], "Debug"
    configurations = "CMAKE_CONFIGURATION_TYPES"
    if made_by == "plain CMake":
        place.plain("-G", SEVERAL, f"-D{configurations}=Release;Debug")
        options, first = [], "Release"
    elif made_by == "a preset":  # its values win over those of the cache
        preset = {
            "name": "mine",
            "generator": SEVERAL,
            "binaryDir": "${sourceDir}/build/dev",
            "cacheVariables": {configurations: "Release;Debug"},
        }
        write_presets(place.project, preset)
        place.plain("-G", SEVERAL, f"-D{configurations}=Debug;Release")
        options, first = ["--preset", "mine"], "Release"
    dry = place.run(*options, DRY)
    real = place.run(*options)
    cmake = f"{place.data}/programs/cmake-4.4.5/cmake/data/bin/cmake"
    message = (
        "devflow4qt: build/dev has several configurations, which this command does not "
        "build; choose another preset, or build one of them with CMake: "
    )
    assert (dry.status, dry.last.startswith(message)) == (2, True)
    assert dry.last.endswith(f"{cmake} --build build/dev --config {first}")
    assert end(real) == end(dry)
    assert dry.out.splitlines() == commands(real)
    assert len(commands(real)) == 1


@pytest.mark.scenario("cli", "Dry run with a wrong setting")
@pytest.mark.parametrize("cmake", ["there", "missing"])
@pytest.mark.parametrize("name", ["CMakePresets.json", "CMakeUserPresets.json"])
def test_a_dry_run_with_a_wrong_setting(cmake: str, name: str, place: Place) -> None:
    write_presets(place.project, {"name": "mine"})
    (place.project / name).write_text('{"version": 6,\n nonsense}', encoding="utf-8")
    if cmake == "missing":
        shutil.rmtree(place.data)
    before = snapshot(place.root)
    dry = place.run(DRY)
    assert end(dry) == (
        2,
        f"devflow4qt: {place.project / name} is no valid JSON: Expecting property name "
        "enclosed in double quotes: line 2 column 2 (char 16); correct it",
    )
    assert snapshot(place.root) == before
    if cmake == "there":
        assert dry.out == ""
        assert place.run() == dry


def test_presets_that_cannot_be_read(place: Place) -> None:
    presets = place.project / "CMakePresets.json"
    presets.mkdir()
    shutil.rmtree(place.data)
    dry = place.run(DRY)
    assert end(dry) == (
        2,
        f"devflow4qt: cannot read {presets}: Is a directory; allow reading it",
    )


# Presets before CMake is installed.


def without_cmake(at: Place) -> str:
    """Remove the programs, and return the CMake that a real run would install."""
    shutil.rmtree(at.data)
    return f"{at.data}/programs/cmake-4.4.5/cmake/data/bin/cmake"


def which_folder(
    at: Place,
    cmake: str,
    name: str,
    *,
    options: str = " --log-level=NOTICE",
    variables: str = "",
    jobs: str = "",
) -> str:
    """Return the notice for a preset that only CMake can explain."""
    ninja = at.data / "programs/ninja-1.13.0/bin"
    changed = f"env CMAKE_GENERATOR=Ninja CMAKE_PROGRAM_PATH={ninja} {variables}"
    return (
        f"{ONLY}whether the project has a preset {name!r} for this computer, and its "
        "folder and variables, because this dry run has no CMake to ask; with this folder "
        "in the place of "
        f"FOLDER, a real run then starts: {changed}{cmake} --preset {name} -B FOLDER"
        f"{options} && {cmake} --build FOLDER{jobs}"
    )


def assert_only_installs(result: Result) -> None:
    """Check that no line without its folder can be pasted.

    For a preset without `binaryDir`, CMake would make its files beside the sources.
    """
    lines = result.out.splitlines()
    assert [bool(INSTALLS.fullmatch(line)) for line in lines] == [True, True]


@pytest.mark.scenario("build", "Dry run of a preset without CMake")
def test_a_dry_run_of_a_preset_without_cmake(place: Place) -> None:
    folder = "${sourceDir}/out/${presetName}"
    write_presets(
        place.project,
        {"name": "base", "hidden": True, "binaryDir": folder},
        file="cmake/base.json",
    )
    write_presets(
        place.project,
        {"name": "mine", "inherits": "base"},
        include=["cmake/base.json"],
    )
    cmake = without_cmake(place)
    before = snapshot(place.root)
    dry = place.run("--preset", "mine", DRY)
    assert end(dry) == (
        0,
        "devflow4qt: a real run would configure the preset 'mine' and then build it; "
        "this dry run has changed nothing",
    )
    assert notices(dry.err) == [
        which_folder(place, cmake, "mine"),
        WHETHER_QUIET,
        which_qt("the preset 'mine'"),
    ]
    assert_only_installs(dry)
    assert "out/" not in dry.out + dry.err
    assert "build/" not in dry.out + dry.err
    assert snapshot(place.root) == before


def test_a_preset_without_cmake_and_options(place: Place) -> None:
    """The options of the user are certain, also when an included file has the preset."""
    write_presets(place.project, {"name": "dev"}, include=["more.json"])
    write_presets(place.project, {"name": "other"}, file="more.json")
    cmake, qt = without_cmake(place), place.qt()
    options = ["-DA=x y", "--qt-path", str(qt), "-j3", "--verbose"]
    dry = place.run("--preset", "other", *options, DRY)
    assert dry.status == 0
    assert notices(dry.err)[0] == which_folder(
        place,
        cmake,
        "other",
        options=" '-DA=x y'",
        variables=f"Qt6_ROOT={qt} QT_ROOT={qt} ",
        jobs=" -j 3",
    )
    assert_only_installs(dry)
    told = f"devflow4qt: detail: Qt 6.8.3 in {qt} (named by --qt-path)"
    assert told in dry.err.splitlines()


def test_a_default_preset_without_cmake(place: Place) -> None:
    """As in many projects; the file names it, so no included one is needed."""
    write_presets(place.project, {"name": "dev"})
    cmake = without_cmake(place)
    dry = place.run(DRY)
    assert dry.status == 0
    assert notices(dry.err)[0] == which_folder(place, cmake, "dev")
    assert_only_installs(dry)


def test_a_build_of_the_tool_beside_presets_without_cmake(place: Place) -> None:
    """None of them has its name, and with an included file that is not certain."""
    names: list[dict[str, object]] = [
        {"name": "one"},
        {"name": "dev", "hidden": True},
    ]
    write_presets(place.project, *names)
    write_presets(place.project, {"name": "two"}, file="CMakeUserPresets.json")
    without_cmake(place)
    dry = place.run(DRY)
    choose = (
        "no preset of the project is named dev, so this is the build dev that the tool "
        "defines, a Debug build; "
        'choose a preset with --preset: "one", "two"'
    )
    assert (end(dry), notices(dry.err)) == (would_build(), [choose, which_qt()])
    write_presets(place.project, *names, include=["more.json"])
    for name in ("dev", "release"):
        dry = place.run("--preset", name, DRY)
        assert end(dry) == would_build(f"build/{name}")
        assert notices(dry.err) == [
            f"{ONLY}whether an included file has a preset {name!r} for this computer, "
            "which would count instead of the build that the tool defines, because this "
            "dry run has no CMake to ask",
            which_qt(f"build/{name}"),
        ]
        assert f" -B build/{name} -G Ninja " in dry.out


@pytest.mark.parametrize(
    "content",
    [
        {"configurePresets": [{"name": "one"}, {"name": "off", "hidden": True}]},
        {"configurePresets": [{"name": "one"}, {}, 1], "include": []},
    ],
)
def test_an_unknown_name_without_cmake(
    content: dict[str, object], place: Place
) -> None:
    presets = place.project / "CMakePresets.json"
    presets.write_text(json.dumps(content), encoding="utf-8")
    without_cmake(place)
    dry = place.run("--preset", "off", DRY)
    assert end(dry) == (
        2,
        "devflow4qt: there is no build 'off'; choose one of dev, release, asan, "
        'or a preset of the project: "one"',
    )


@pytest.mark.parametrize("content", ["[]", '{"version": 6}', '{"configurePresets": 1}'])
def test_a_file_without_presets_and_without_cmake(content: str, place: Place) -> None:
    presets = place.project / "CMakePresets.json"
    presets.write_text(content, encoding="utf-8")
    without_cmake(place)
    dry = place.run(DRY)
    assert (end(dry), notices(dry.err)) == (would_build(), [which_qt()])


# The help.


def examples(text: str) -> list[str]:
    """Return the command lines of the part `examples` of a help."""
    part = text.partition("\nexamples")[2]
    return [line.strip() for line in part.splitlines() if line.startswith("  devflow")]


@pytest.mark.scenario("cli", "Examples are accepted")
def test_the_examples_are_accepted(place: Place) -> None:
    fake_qt(place.root / "home/Qt/6.8.3/gcc_64", "6.8.3")  # an example names it
    lines = examples(place.run("--help").out)
    assert len(lines) > 5
    before = snapshot(place.root)
    for line in lines:
        command, _, into_a_file = line.partition(" >")
        words = shlex.split(command.replace("~", str(place.root / "home")))
        assert words[:2] == ["devflow4qt", "build"]
        dry = place.run(*words[2:], DRY)
        assert dry.status == 0, line
        assert len(cmake_lines(dry.out)) == 2
        assert into_a_file in ("", "build.log 2>&1")
    assert snapshot(place.root) == before


def test_the_first_line_of_a_new_folder(place: Place) -> None:
    """Written down once by hand, not taken from another run."""
    dry = place.run("--verbose", DRY)
    programs = {
        name: Program(name, "", Path(f"{place.data}/programs/{path}"), "")
        for name, path in (
            ("cmake", "cmake-4.4.5/cmake/data/bin/cmake"),
            ("ninja", "ninja-1.13.0/bin/ninja"),
        )
    }
    assert dry.out.splitlines() == [
        configure_line(programs, NEW),
        f"{programs['cmake'].path} --build build/dev",
    ]

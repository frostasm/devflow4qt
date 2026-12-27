"""The Qt of a new build folder: what names one, and what CMake then takes.

"The Qt of the system" is a stand-in to which `CMAKE_PREFIX_PATH` of the caller leads.
"""

import platform
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import read_cache
from devflow4qt.programs import Program
from devflow4qt.qt import Qt
from devflow4qt.qt_choice import defines_without_qt
from devflow4qt.record import Record, read_record
from tests.support import (
    BROKEN,
    BUILT,
    ISOLATED,
    KIT,
    NEW,
    PREFIXES,
    STEP,
    Result,
    built,
    cmake_lines,
    configure_line,
    end,
    fake_qt,
    notices,
    packages,
    paste,
    plain_cmake,
    removes,
    run_as_user,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

CORE: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"
# As a project does it that can use Qt 5 too.
EITHER: Final = f"""{ISOLATED}\
find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
find_package(Qt${{QT_VERSION_MAJOR}} REQUIRED COMPONENTS Core)
{STEP}"""
NEWER: Final = f"{ISOLATED}find_package(Qt6 6.9 REQUIRED COMPONENTS Core)\n{STEP}"
NEWER_IF_THERE: Final = f"{ISOLATED}find_package(Qt6 6.9 QUIET)\n{STEP}"
IF_THERE: Final = f"{ISOLATED}find_package(Qt6 QUIET COMPONENTS Core)\n{STEP}"

OR_NONE: Final = "name one that it accepts, or none"
CONFIGURING_FAILED: Final = (
    "devflow4qt: configuring build/dev with CMake failed; "
    "correct what is reported above and run the command again"
)

# The beginning of the notice that names the options that count again.
RUN_BEFORE: Final = "the run before did not finish configuring, so its"

# With it CMake looks at `Qt6_ROOT` and `QT_ROOT` in an old project too.
POLICY: Final = "-DCMAKE_POLICY_DEFAULT_CMP0074=NEW"


def old_policy(command: str) -> str:
    """Return the end of a message that shows the way for an old project."""
    return (
        "; if cmake_minimum_required of the project is below 3.12, run: "
        f"devflow4qt build {command}"
    )


def write_old_project(folder: Path, body: str) -> Path:
    """Write a project for which CMake ignores `Qt6_ROOT` and `QT_ROOT`."""
    head = "cmake_minimum_required(VERSION 3.10)\nproject(demo LANGUAGES NONE)\n"
    return write_project(folder, files={"CMakeLists.txt": head + body})


@pytest.fixture
def system(tmp_path: Path) -> Path:
    """The Qt of the system; it has to be named in `CMAKE_PREFIX_PATH`."""
    return fake_qt(tmp_path / "system", "6.4.2", ("Core", "CoreTools", "Gui"))


@pytest.fixture
def old(tmp_path: Path) -> Path:
    return fake_qt(tmp_path / "qt/6.8.3", "6.8.3", ("Core", "CoreTools", "Gui"))


@pytest.fixture
def new(tmp_path: Path) -> Path:
    return fake_qt(tmp_path / "qt/6.10.1", "6.10.1", ("Core", "CoreTools", "Gui"))


# A Qt that --qt-path names.


@pytest.mark.scenario("build", "Qt named by the user")
def test_a_qt_named_by_the_user(
    tool: Tool, programs: dict[str, Program], home: Path, system: Path, tmp_path: Path
) -> None:
    body = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core Gui)\n{STEP}"
    project = write_project(tmp_path / "demo", body)
    qt = fake_qt(home / f"Qt/6.8.3/{KIT}", "6.8.3", ("Core", "Gui"))
    env = {PREFIXES: str(system)}
    result = tool("build", "--qt-path", str(qt), "--verbose", cwd=project, env=env)
    assert end(result) == built(qt)
    assert packages(project) == {qt / "lib/cmake"}
    # Only for configuring: the folder keeps its Qt while it is built.
    lines = [
        f"env Qt6_ROOT={qt} QT_ROOT={qt} {configure_line(programs, NEW)}",
        f"{programs['cmake'].path} --build build/dev",
    ]
    assert cmake_lines(result.err) == lines
    assert notices(result.err) == []
    assert read_record(project / "build/dev") == Record(
        project,
        accepted=True,
        qt=Qt(qt / "lib/cmake/Qt6", "6.8.3"),
        qt_path=str(qt),
    )
    cache = read_cache(project / "build/dev")
    (project / "build").rename(tmp_path / "first")
    paste(lines, project, env)
    assert read_cache(project / "build/dev") == cache


@pytest.mark.scenario("build", "Project for Qt 5 and 6")
def test_a_project_for_qt_5_and_6(
    tool: Tool, system: Path, old: Path, tmp_path: Path
) -> None:
    body = f"""{ISOLATED}
find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
find_package(Qt${{QT_VERSION_MAJOR}} REQUIRED COMPONENTS Core Gui)
message(NOTICE "found ${{QT_VERSION}} ${{Qt6Core_VERSION}} ${{Qt6Gui_VERSION}}")
{STEP}"""
    project = write_project(tmp_path / "demo", body)
    env = {PREFIXES: str(system)}
    result = tool("build", "--qt-path", str(old), cwd=project, env=env)
    assert end(result) == built(old)
    assert "found 6.8.3 6.8.3 6.8.3" in result.err.splitlines()
    assert packages(project) == {old / "lib/cmake"}


@pytest.mark.scenario("build", "Qt of the system by name")
def test_a_qt_in_the_folder_of_an_architecture(tool: Tool, tmp_path: Path) -> None:
    """With a language, because CMake looks into `lib/<arch>` only then."""
    qt = fake_qt(
        tmp_path / "usr",
        "6.4.2",
        libraries=f"lib/{platform.machine()}-linux-gnu",
    )
    project = write_project(tmp_path / "demo", CORE, languages="CXX")
    result = tool("build", "--qt-path", str(qt), cwd=project)
    assert end(result) == built(qt, "6.4.2")


@pytest.mark.parametrize("way", ["environment", "option"])
@pytest.mark.scenario("build", "Other libraries of the caller")
def test_other_libraries_of_the_caller(
    way: str, tool: Tool, system: Path, old: Path, tmp_path: Path
) -> None:
    library = tmp_path / "library"
    write_project(library, files={"lib/cmake/Other/OtherConfig.cmake": ""})
    project = write_project(
        tmp_path / "demo", f"{ISOLATED}find_package(Other REQUIRED)\n{CORE}"
    )
    env, options = {}, ["--qt-path", str(old)]
    if way == "environment":
        env = {PREFIXES: f"{library}:{system}"}
    else:
        options += [f"-D{PREFIXES}={library};{system}"]
    assert end(tool("build", *options, cwd=project, env=env)) == built(old)
    cache = read_cache(project / "build/dev")
    assert cache["Other_DIR"] == str(library / "lib/cmake/Other")
    assert packages(project) == {old / "lib/cmake"}


def test_a_link_stays_a_link(
    tool: Tool, programs: dict[str, Program], old: Path, tmp_path: Path
) -> None:
    link = tmp_path / "current"
    link.symlink_to(old)
    project = write_project(tmp_path / "demo", CORE)
    result = tool("build", "--qt-path", str(link), "--verbose", cwd=project)
    assert end(result) == built(link)
    assert cmake_lines(result.err)[0] == (
        f"env Qt6_ROOT={link} QT_ROOT={link} {configure_line(programs, NEW)}"
    )
    record = read_record(project / "build/dev")
    assert record
    assert record.qt == Qt(old / "lib/cmake/Qt6", "6.8.3")
    assert record.qt_path == str(link)


def test_a_relative_path_from_below_the_project(
    tool: Tool, old: Path, tmp_path: Path
) -> None:
    """It counts from the folder of the user, not from the one where CMake runs."""
    project = write_project(tmp_path / "demo", CORE, files={"src/a.txt": ""})
    here = project / "src"
    result = tool("build", "--qt-path", "../../qt/6.8.3", cwd=here)
    path = f"{here}/../../qt/6.8.3"
    assert result.status == 0
    assert f"env Qt6_ROOT={path} QT_ROOT={path} " in result.err
    record = read_record(project / "build/dev")
    assert record
    assert record.qt_path == path


def test_the_folder_of_the_packages_as_a_path(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """The tools of the Qt are found all the same, and not those of the caller."""
    project = write_project(tmp_path / "demo", CORE)
    path = old / "lib/cmake/Qt6"
    result = tool(
        "build", "--qt-path", str(path), cwd=project, env={PREFIXES: str(new)}
    )
    assert end(result) == built(old)
    assert packages(project) == {old / "lib/cmake"}
    record = read_record(project / "build/dev")
    assert record
    assert record.qt_path == str(path)


def test_two_qts_in_one_folder(tool: Tool, old: Path, tmp_path: Path) -> None:
    """The name that leads to only one of them counts for both searches."""
    fake_qt(old, "6.10.1", libraries="lib64")
    project = write_project(tmp_path / "demo", EITHER)
    result = tool("build", f"-DQt6_DIR={old}/lib64/cmake/Qt6", cwd=project)
    assert end(result) == built(old, "6.10.1")


def test_a_path_with_special_characters(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    qt = fake_qt(tmp_path / "it's ü $HOME/6.8.3", "6.8.3")
    project = write_project(tmp_path / "a 'demo'", CORE)
    result = tool("build", "--qt-path", str(qt), cwd=project)
    assert end(result) == built(qt)
    (project / "build").rename(tmp_path / "first")
    paste(cmake_lines(result.err), project)
    assert packages(project) == {qt / "lib/cmake"}
    write_project(project, STEP)
    (project / "build").rename(tmp_path / "second")
    result = tool("build", "--qt-path", str(qt), cwd=project)
    assert result.status == 1
    # The suggested command, with its quotes, reaches CMake as one variable.
    write_old_project(project, CORE)
    run_as_user(result.last.partition(", run: ")[2], project, programs_home)
    assert packages(project) == {qt / "lib/cmake"}


@pytest.mark.scenario("build", "Folder without a Qt")
def test_a_folder_without_a_qt(tool: Tool, home: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", CORE)
    kit = fake_qt(home / f"Qt/6.8.3/{KIT}", "6.8.3")
    result = tool("build", "--qt-path", str(home / "Qt/6.8.3"), cwd=project)
    assert end(result) == (
        2,
        f"devflow4qt: --qt-path {home}/Qt/6.8.3 leads to no Qt 6; "
        f"name one with --qt-path: {kit}",
    )
    assert not (project / "build").exists()


def test_a_folder_with_kits_for_several_systems(
    tool: Tool, home: Path, tmp_path: Path
) -> None:
    """Only that of this computer can build here; without it nobody knows which one."""
    project = write_project(tmp_path / "demo", CORE)
    folder = home / "Qt/6.8.3"
    names = ("android_arm64_v8a", KIT, "wasm_singlethread")
    kits = [fake_qt(folder / name, "6.8.3") for name in names]
    beginning = f"devflow4qt: --qt-path {folder} leads to no Qt 6; name one with"
    result = tool("build", "--qt-path", str(folder), cwd=project)
    assert end(result) == (2, f"{beginning} --qt-path: {kits[1]}")
    kits[1].rename(tmp_path / "away")
    result = tool("build", "--qt-path", str(folder), cwd=project)
    assert end(result) == (2, f"{beginning} --qt-path: {kits[0]} or {kits[2]}")


def test_a_folder_that_is_not_there(tool: Tool, home: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", CORE)
    data = tmp_path / "data"
    env = {"XDG_DATA_HOME": str(data)}
    result = tool("build", "--qt-path", "/nowhere", cwd=project, env=env)
    assert end(result) == (
        2,
        "devflow4qt: --qt-path /nowhere leads to no Qt 6; "
        "name the folder that holds lib/cmake/Qt6 with --qt-path",
    )
    assert not data.exists()  # before any program is installed
    # The kits of this computer help after a slip in the version.
    kits = [home / "Qt" / version / KIT for version in ("6.10.1", "6.8.3")]
    for folder in kits:
        fake_qt(folder, folder.parent.name)
    result = tool("build", "--qt-path", "/nowhere", cwd=project)
    assert end(result) == (
        2,
        "devflow4qt: --qt-path /nowhere leads to no Qt 6; "
        f"name one with --qt-path: {kits[0]} or {kits[1]}",
    )
    assert not (project / "build").exists()


def test_an_empty_path(tool: Tool, tmp_path: Path) -> None:
    """As after `--qt-path "$QT"` without this variable."""
    project = write_project(tmp_path / "demo", CORE)
    result = tool("build", "--qt-path", "", cwd=project)
    assert end(result) == (
        2,
        "devflow4qt: argument --qt-path: FOLDER must not be empty; "
        "see devflow4qt build --help",
    )


# A Qt that -D or a preset names.


@pytest.mark.parametrize(
    ("name", "below"),
    [
        ("Qt6_DIR", "lib/cmake/Qt6"),
        ("Qt6_DIR:PATH", "lib/cmake/Qt6"),
        ("QT_DIR", "lib/cmake/Qt6"),
        ("Qt6_ROOT", ""),
        ("QT_ROOT", ""),
    ],
)
@pytest.mark.parametrize("who", ["option", "preset", "environment of a preset"])
def test_a_direct_name(
    *, who: str, name: str, below: str, tool: Tool, new: Path, old: Path, tmp_path: Path
) -> None:
    """It counts for both searches of a project, although CMake uses it for one only."""
    project = write_project(tmp_path / "demo", EITHER)
    options = [f"-D{name}={old / below}"] if who == "option" else []
    variables = {name.partition(":")[0]: str(old / below)}
    if who == "preset":
        write_presets(project, {"name": "dev", "cacheVariables": variables})
    if who == "environment of a preset":
        write_presets(project, {"name": "dev", "environment": variables})
    result = tool("build", *options, cwd=project, env={PREFIXES: str(new)})
    assert result.status == 0
    assert result.last.endswith(f" with Qt 6.8.3 in {old}")
    assert packages(project) == {old / "lib/cmake"}
    assert f" Qt6_ROOT={old} QT_ROOT={old} " in cmake_lines(result.err)[0]
    assert "Qt6_ROOT" not in cmake_lines(result.err)[1] or "environment" in who
    record = read_record(project / "build/dev")
    assert record
    assert record.qt_path == ""


def test_a_preset_with_a_direct_name(
    tool: Tool, programs: dict[str, Program], new: Path, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", EITHER)
    write_presets(
        project,
        {
            "name": "dev",
            "cacheVariables": {
                "CMAKE_BUILD_TYPE": "Debug",
                "Qt6_DIR": str(old / "lib/cmake/Qt6"),
            },
        },
    )
    env = {PREFIXES: str(new)}
    result = tool("build", "--verbose", cwd=project, env=env)
    assert end(result) == built(old)
    line = (
        "env CMAKE_GENERATOR=Ninja "
        f"CMAKE_PROGRAM_PATH={programs['ninja'].path.parent} "
        f"Qt6_ROOT={old} QT_ROOT={old} {programs['cmake'].path} --preset dev "
        "-B build/dev"
    )
    assert cmake_lines(result.err)[0] == (
        f"{line} -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON"
    )
    # The folder has its Qt now.
    result = tool("build", "--verbose", cwd=project, env=env)
    assert end(result) == built(old)
    assert cmake_lines(result.err)[0] == line


@pytest.mark.parametrize(
    "form",
    [
        "-DQt6_DIR=../qt/6.8.3/lib/cmake/Qt6",
        "-DQt6_DIR=~/6.8.3/lib/cmake/Qt6",
        "-DQt6_ROOT=/nowhere;../qt/6.8.3",
        "-DCMAKE_PREFIX_PATH=/nowhere;../qt/6.8.3",
        "-DCMAKE_PREFIX_PATH=~/6.8.3",
    ],
)
def test_a_path_as_cmake_understands_it(
    *, form: str, tool: Tool, new: Path, old: Path, home: Path, tmp_path: Path
) -> None:
    """CMake counts from the project, and replaces `~` where a shell does not."""
    (home / "6.8.3").symlink_to(old)
    project = write_project(tmp_path / "demo", CORE, files={"src/a.txt": ""})
    env = {PREFIXES: str(new)}
    result = tool("build", form, cwd=project / "src", env=env)
    assert result.status == 0
    assert " with Qt 6.8.3 in " in result.last
    record = read_record(project / "build/dev")
    assert record
    assert record.qt == Qt(old / "lib/cmake/Qt6", "6.8.3")


@pytest.mark.parametrize("where", ["cacheVariables", "environment"])
def test_a_relative_path_in_a_preset(
    where: str, tool: Tool, new: Path, old: Path, tmp_path: Path
) -> None:
    """It counts from the project too, so the name is there for both searches."""
    project = write_project(tmp_path / "demo", EITHER, files={"src/a.txt": ""})
    variables = {"Qt6_ROOT": "../qt/6.8.3"}
    write_presets(project, {"name": "dev", where: variables})
    result = tool("build", cwd=project / "src", env={PREFIXES: str(new)})
    assert result.status == 0
    assert packages(project) == {old / "lib/cmake"}


def test_a_variable_that_leads_to_qt_5(
    tool: Tool, system: Path, tmp_path: Path
) -> None:
    five = tmp_path / "five/lib/cmake/Qt5"
    write_project(five, files={"Qt5Config.cmake": ""})
    search = "find_package(QT NAMES Qt6 Qt5 REQUIRED)\n"
    project = write_project(tmp_path / "demo", f"{ISOLATED}{search}{STEP}")
    env = {PREFIXES: str(system)}
    result = tool("build", f"-DQT_DIR={five}", cwd=project, env=env)
    assert end(result) == (0, BUILT)


@pytest.mark.parametrize("name", ["Qt6_DIR", "Qt6_ROOT"])
@pytest.mark.scenario("build", "Variable without a Qt")
def test_a_variable_without_a_qt(
    name: str, tool: Tool, system: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    folder = tmp_path / "empty"
    folder.mkdir()
    env = {PREFIXES: str(system)}
    result = tool("build", f"-D{name}={folder}", cwd=project, env=env)
    assert end(result) == (
        2,
        f"devflow4qt: -D{name}={folder} leads to no Qt 6; "
        "name the folder that holds lib/cmake/Qt6 with --qt-path",
    )
    assert not (project / "build").exists()
    # A preset can be meant for another computer.
    write_presets(project, {"name": "dev", "cacheVariables": {name: str(folder)}})
    result = tool("build", cwd=project, env=env)
    assert result.status == 0
    assert result.last.endswith(f" with Qt 6.4.2 in {system}")


def test_a_variable_with_the_wrong_folder_of_a_qt(
    tool: Tool, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    result = tool("build", f"-DQt6_DIR={old}", cwd=project)
    assert end(result) == (
        2,
        f"devflow4qt: -DQt6_DIR={old} leads to no Qt 6; name one with --qt-path: {old}",
    )


@pytest.mark.parametrize("value", ["", "NOTFOUND", "Qt6_DIR-NOTFOUND"])
@pytest.mark.parametrize("name", ["Qt6_DIR", "Qt6_ROOT"])
def test_a_variable_that_names_nothing(
    name: str, value: str, tool: Tool, system: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    env = {PREFIXES: str(system)}
    result = tool("build", f"-D{name}={value}", cwd=project, env=env)
    assert end(result) == built(system, "6.4.2")
    assert "Qt6_ROOT=/" not in result.err


@pytest.mark.parametrize("where", ["cacheVariables", "environment"])
@pytest.mark.scenario("build", "Two names for a Qt")
def test_two_names_for_a_qt(
    where: str, tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    variables = {"Qt6_DIR": str(old / "lib/cmake/Qt6")}
    write_presets(project, {"name": "dev", where: variables})
    result = tool("build", "--qt-path", str(new), cwd=project)
    assert end(result) == (
        2,
        f"devflow4qt: --qt-path names Qt 6.10.1 in {new}, "
        f"the preset 'dev' names Qt 6.8.3 in {old}; name only one",
    )
    assert not (project / "build").exists()


@pytest.mark.parametrize("option", ["-DQt6_DIR={qt}/lib/cmake/Qt6", "-DQT_DIR="])
def test_an_option_in_the_place_of_a_name_of_a_preset(
    option: str, tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """As with CMake: `-D` replaces the value of the preset, so there are no two names."""
    project = write_project(tmp_path / "demo", EITHER)
    name = option.removeprefix("-D").partition("=")[0]
    variables = {name: str(old / "lib/cmake/Qt6")}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    env = {PREFIXES: str(new)}
    result = tool("build", option.format(qt=new), cwd=project, env=env)
    assert result.status == 0
    assert result.last.endswith(f" with Qt 6.10.1 in {new}")
    assert packages(project) == {new / "lib/cmake"}


def test_only_the_same_variable_is_replaced(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    package = str(old / "lib/cmake/Qt6")
    for where, option in (("cacheVariables", "QT_DIR"), ("environment", "Qt6_DIR")):
        write_presets(project, {"name": "dev", where: {"Qt6_DIR": package}})
        result = tool("build", f"-D{option}={new}/lib/cmake/Qt6", cwd=project)
        assert end(result) == (
            2,
            f"devflow4qt: -D{option} names Qt 6.10.1 in {new}, "
            f"the preset 'dev' names Qt 6.8.3 in {old}; name only one",
        )


def test_a_name_of_a_preset_that_an_option_takes_back(
    tool: Tool, programs_home: Path, home: Path, old: Path, tmp_path: Path
) -> None:
    """Without this option the preset would name its Qt again beside `--qt-path`."""
    kit = fake_qt(home / f"Qt/6.10.1/{KIT}", "6.10.1")
    project = write_project(tmp_path / "demo", CORE)
    variables = {"Qt6_DIR": str(old / "lib/cmake/Qt6")}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    result = tool("build", "-DQt6_DIR=", cwd=project)
    assert result.status == 3
    line = result.err.splitlines()[-2]
    assert line.endswith(f"build --qt-path {kit} -DQt6_DIR=")
    run_as_user(line, project, programs_home)
    assert packages(project) == {kit / "lib/cmake"}


def test_two_options_for_a_qt(tool: Tool, old: Path, new: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", CORE)
    options = [f"-DQt6_ROOT={old}", f"-DQT_DIR={new}/lib/cmake/Qt6"]
    result = tool("build", *options, cwd=project)
    assert end(result) == (
        2,
        f"devflow4qt: -DQt6_ROOT names Qt 6.8.3 in {old}, "
        f"-DQT_DIR names Qt 6.10.1 in {new}; name only one",
    )
    # The later value of one variable counts, and names of one Qt agree.
    agree = [f"-DQt6_ROOT={new}", *options, f"-DQT_DIR={old}/lib/cmake/Qt6"]
    result = tool("build", *agree, "--qt-path", str(old), cwd=project)
    assert end(result) == built(old)


# Which one CMake takes.


@pytest.mark.scenario("build", "Named Qt too old")
def test_a_named_qt_that_is_too_old(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", NEWER)
    env = {PREFIXES: str(new)}
    folder = project / "build/dev"
    for _ in range(2):
        result = tool("build", "--qt-path", str(old), cwd=project, env=env)
        assert end(result) == (
            1,
            f"devflow4qt: the project did not accept Qt 6.8.3 in {old} "
            f"(named by --qt-path): CMake has taken Qt 6.10.1 in {new} for build/dev; "
            f"{OR_NONE}",
        )
        assert len(cmake_lines(result.err)) == 1
        assert not (folder / "built").exists()
        assert read_record(folder) == Record(
            project,
            accepted=False,
            cache_time=(folder / "CMakeCache.txt").stat().st_mtime_ns,
        )
    result = tool("build", "--qt-path", str(new), cwd=project)
    assert end(result) == built(new, "6.10.1")


@pytest.mark.scenario("build", "Named Qt that is not needed")
def test_a_named_qt_that_is_not_needed(tool: Tool, old: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", NEWER_IF_THERE)
    result = tool("build", "--qt-path", str(old), cwd=project)
    assert end(result) == (
        1,
        f"devflow4qt: the project did not accept Qt 6.8.3 in {old} "
        "(named by --qt-path): CMake has configured build/dev without Qt 6; "
        f"{OR_NONE}",
    )
    assert not (project / "build/dev/built").exists()
    # A refused name does not come back.
    assert end(tool("build", cwd=project)) == (0, BUILT)


@pytest.mark.parametrize(
    ("option", "by"),
    [
        ("-DQt6_DIR={qt}/lib/cmake/Qt6", "-DQt6_DIR"),
        ("-DQT_ROOT={qt}", "-DQT_ROOT"),
    ],
)
def test_a_refused_variable_does_not_come_back(
    option: str, by: str, tool: Tool, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", NEWER_IF_THERE)
    options = [option.format(qt=old), "-DDEMO=ON", f"-D{PREFIXES}=/other;{old}"]
    result = tool("build", *options, cwd=project)
    assert result.status == 1
    assert f"did not accept Qt 6.8.3 in {old} (named by {by}): " in result.last
    record = read_record(project / "build/dev")
    assert record
    assert record.defines == ("DEMO=ON", f"{PREFIXES}=/other")
    assert end(tool("build", cwd=project)) == (0, BUILT)
    assert read_cache(project / "build/dev")["DEMO"] == "ON"


def test_a_folder_for_cmake_that_is_not_used(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """`CMAKE_PREFIX_PATH` is a name too, but a project can do without this Qt."""
    project = write_project(tmp_path / "demo", NEWER)
    option = f"-D{PREFIXES}:PATH=/other;{old};/more"
    env = {PREFIXES: str(new)}
    result = tool("build", option, "-DDEMO=ON", cwd=project, env=env)
    assert end(result) == (
        1,
        f"devflow4qt: the project did not accept Qt 6.8.3 in {old} "
        f"(named by -D{PREFIXES}): CMake has taken Qt 6.10.1 in {new} for build/dev; "
        f"{OR_NONE}",
    )
    # Only the refused Qt goes, not the other libraries.
    record = read_record(project / "build/dev")
    assert record
    assert record.defines == (f"{PREFIXES}:PATH=/other;/more", "DEMO=ON")
    result = tool("build", "--qt-path", str(new), cwd=project)
    assert end(result) == built(new, "6.10.1")
    assert read_cache(project / "build/dev")[PREFIXES] == "/other;/more"
    without = write_project(tmp_path / "without", NEWER_IF_THERE)
    assert end(tool("build", option, cwd=without)) == (0, BUILT)
    assert read_record(without / "build/dev") == Record(without, accepted=True)


@pytest.mark.parametrize(
    ("define", "left"),
    [
        (f"{PREFIXES}={{qt}}", ""),
        (f"{PREFIXES}:PATH=qt/6.8.3", ""),
        (f"{PREFIXES}:PATH=/a=b;{{qt}};c", f"{PREFIXES}:PATH=/a=b;c"),
        (f"{PREFIXES}=/other", f"{PREFIXES}=/other"),
        (f"{PREFIXES}=", f"{PREFIXES}="),  # it takes back that of a preset
    ],
)
def test_what_is_left_of_the_folders_for_cmake(
    define: str, left: str, old: Path, tmp_path: Path
) -> None:
    given = (define.format(qt=old),)
    assert defines_without_qt(given, tmp_path) == given
    left_ones = (left,) if left else ()
    assert defines_without_qt(given, tmp_path, prefixes=True) == left_ones


def won(old: Path, new: Path, by: str, variable: str, command: str) -> str:
    """Return the last line when a variable of the caller has led CMake to `new`."""
    return (
        f"devflow4qt: CMake has taken Qt 6.10.1 in {new} for build/dev instead of "
        f"Qt 6.8.3 in {old} (named by {by}), because the variable {variable} of the "
        f"caller leads to it; to build with Qt 6.8.3, run: devflow4qt build {command}"
    )


def test_a_command_that_would_break_the_last_line(
    tool: Tool, old: Path, tmp_path: Path
) -> None:
    """A name with a newline is possible in CMake, but not in the line of a message."""
    new = fake_qt(tmp_path / "Qt/6.10.1", "6.10.1")
    project = write_project(tmp_path / "demo", CORE)
    define = f"-D{PREFIXES}={old}"
    result = tool("test", define, "a\nb", cwd=project, env={"Qt6_ROOT": str(new)})
    assert result.status == 1
    assert result.last.startswith("devflow4qt: CMake has taken Qt 6.10.1 ")
    assert result.last.endswith("; to build with Qt 6.8.3, name it with --qt-path")
    project = write_old_project(tmp_path / "old project", CORE)
    result = tool("test", "--qt-path", str(old), "a\nb", cwd=project)
    assert result.status == 1
    assert result.last.startswith("devflow4qt: the project did not accept Qt 6.8.3 ")
    assert result.last.endswith(f"; {OR_NONE}")


@pytest.mark.parametrize(
    ("who", "variable", "body"),
    [
        ("option", "Qt6_ROOT", CORE),
        ("option", "QT_ROOT", EITHER),
        ("cacheVariables", "Qt6_ROOT", CORE),
        ("environment", "Qt6_ROOT", CORE),
        ("environment", "Qt6_DIR", CORE),
        ("environment", "QT_DIR", EITHER),
    ],
)
@pytest.mark.scenario("build", "Variable of the caller that wins")
def test_a_variable_of_the_caller_that_wins(
    *,
    who: str,
    variable: str,
    body: str,
    tool: Tool,
    programs_home: Path,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """The project was never offered the named Qt, so it is not the reason."""
    project = write_project(tmp_path / "demo", body)
    given, options = f"-D{PREFIXES}={old}", ["-DDEMO=ON"]
    if who == "option":
        options.append(given)
    else:
        write_presets(project, {"name": "dev", who: {PREFIXES: str(old)}})
    path = str(new / "lib/cmake/Qt6" if variable.endswith("DIR") else new)
    env = {variable: path}
    if body == EITHER:
        env["Qt6_ROOT"] = str(new)  # otherwise there are two Qts in one build
        variable = "Qt6_ROOT"
    by = f"-D{PREFIXES}" if who == "option" else "the preset 'dev'"
    command = " ".join(["--qt-path", str(old), *options])
    for _ in range(2):
        result = tool("build", *options, cwd=project, env=env)
        assert end(result) == (1, won(old, new, by, variable, command))
        assert not (project / "build/dev/built").exists()
    run_as_user(f"devflow4qt build {command}", project, programs_home, env)
    assert packages(project) == {old / "lib/cmake"}
    assert read_cache(project / "build/dev")["DEMO"] == "ON"


@pytest.mark.parametrize("variable", ["Qt6_ROOT", "QT_ROOT"])
def test_a_variable_of_the_caller_that_wins_for_one_search(
    *,
    variable: str,
    tool: Tool,
    programs_home: Path,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """The other search follows the name, so the build would have two Qts."""
    project = write_project(tmp_path / "demo", EITHER)
    option, env = f"-D{PREFIXES}={old}", {variable: str(new)}
    result = tool("build", option, cwd=project, env=env)
    taken = [f"Qt 6.8.3 in {old}", f"Qt 6.10.1 in {new}"]
    if variable == "QT_ROOT":  # for the first search
        taken.reverse()
    command = f"devflow4qt build --qt-path {old} {option}"
    assert end(result) == (
        1,
        f"devflow4qt: CMake has taken {' and '.join(taken)} for one build in "
        f"build/dev, because the variable {variable} of the caller leads to "
        f"Qt 6.10.1; to build with Qt 6.8.3, run: {command}",
    )
    run_as_user(command, project, programs_home, env)
    assert packages(project) == {old / "lib/cmake"}


def test_a_variable_of_the_caller_with_several_folders(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """CMake counts from the project here too, not from the folder of the user."""
    project = write_project(tmp_path / "demo", CORE, files={"src/a.txt": ""})
    env = {"Qt6_ROOT": "/none:../qt/6.10.1"}
    options = [f"-D{PREFIXES}={old}"]
    result = tool("build", *options, cwd=project / "src", env=env)
    assert result.status == 1
    assert "because the variable Qt6_ROOT of the caller leads to it" in result.last


def test_two_qts_beside_the_named_one(
    tool: Tool, system: Path, old: Path, new: Path, tmp_path: Path
) -> None:
    """The project itself takes one of them, so `--qt-path` for the named one is no way."""
    search = f'find_package(Qt6Gui REQUIRED PATHS "{system}" NO_DEFAULT_PATH)\n'
    project = write_project(tmp_path / "demo", CORE + search)
    options, env = [f"-D{PREFIXES}={old}"], {"Qt6_ROOT": str(new)}
    result = tool("build", *options, cwd=project, env=env)
    assert end(result) == (
        1,
        f"devflow4qt: CMake has taken Qt 6.10.1 in {new} and Qt 6.4.2 in {system} "
        "for one build in build/dev; name one of them with --qt-path",
    )


def test_a_variable_of_the_caller_that_wins_after_a_failed_run(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """The name of the failed run does not come back, so the command has it."""
    project = write_project(tmp_path / "demo", BROKEN)
    options = [f"-D{PREFIXES}={old}", "-DDEMO=ON"]
    env = {"Qt6_ROOT": str(new)}
    assert tool("build", *options, cwd=project, env=env).status == 1
    write_project(project, CORE)
    result = tool("build", cwd=project, env=env)
    by = f"-D{PREFIXES} of a failed run"
    command = " ".join(["--qt-path", str(old), *options])
    assert end(result) == (1, won(old, new, by, "Qt6_ROOT", command))


def test_the_first_folder_that_a_variable_of_the_caller_hides(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """The one before it is too old, so naming it would not help."""
    fake_qt(tmp_path / "older", "6.4.2")
    body = CORE.replace("Qt6 REQUIRED", "Qt6 6.5 REQUIRED")
    project = write_project(tmp_path / "demo", body)
    prefixes = f"-D{PREFIXES}={tmp_path / 'older'};{old}"
    result = tool("build", prefixes, cwd=project, env={"Qt6_ROOT": str(new)})
    command = f"--qt-path {old} '{prefixes}'"
    assert end(result) == (1, won(old, new, f"-D{PREFIXES}", "Qt6_ROOT", command))


@pytest.mark.parametrize(
    ("body", "of_the_preset"),
    [
        (NEWER, {}),
        ("PATHS", {}),
        ("PATHS", {"Qt6_ROOT": ""}),
    ],
    ids=["too old", "another place", "a variable that the preset takes away"],
)
def test_a_variable_of_the_caller_that_is_not_the_reason(
    *,
    body: str,
    of_the_preset: dict[str, str],
    tool: Tool,
    system: Path,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    caller = new
    if body == "PATHS":
        body = f'{ISOLATED}find_package(Qt6 REQUIRED PATHS "{new}" NO_DEFAULT_PATH)\n'
        caller = new if of_the_preset else system
    project = write_project(tmp_path / "demo", body)
    write_presets(project, {"name": "dev", "environment": of_the_preset})
    options = [f"-D{PREFIXES}={old}"]
    result = tool("build", *options, cwd=project, env={"Qt6_ROOT": str(caller)})
    assert end(result) == (
        1,
        f"devflow4qt: the project did not accept Qt 6.8.3 in {old} "
        f"(named by -D{PREFIXES}): CMake has taken Qt 6.10.1 in {new} for build/dev; "
        f"{OR_NONE}",
    )


def test_one_of_several_folders_for_cmake(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", NEWER)
    result = tool("build", f"-D{PREFIXES}={old};{new}", cwd=project)
    assert end(result) == built(new, "6.10.1")
    system = fake_qt(tmp_path / "newest", "6.11.0")
    write_project(project, CORE.replace("Qt6 REQUIRED", "Qt6 6.11 REQUIRED"))
    (project / "build").rename(tmp_path / "first")
    options = [f"-D{PREFIXES}={old};{new}"]
    result = tool("build", *options, cwd=project, env={PREFIXES: str(system)})
    assert result.status == 1
    assert (
        f"did not accept Qt 6.8.3 in {old} (named by -D{PREFIXES}), "
        f"Qt 6.10.1 in {new} (named by -D{PREFIXES}): "
    ) in result.last


def test_a_failure_with_another_qt(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """The refusal comes first: the message of CMake is about the wrong Qt."""
    body = f"{ISOLATED}find_package(Qt6 6.9 REQUIRED COMPONENTS NoSuch)\n"
    project = write_project(tmp_path / "demo", body)
    options = ["--qt-path", str(old)]
    result = tool("build", *options, cwd=project, env={PREFIXES: str(new)})
    assert result.status == 1
    assert result.last.startswith(
        f"devflow4qt: the project did not accept Qt 6.8.3 in {old} "
        f"(named by --qt-path): CMake has taken Qt 6.10.1 in {new} for build/dev; "
    )


@pytest.mark.parametrize(
    "body",
    [
        BROKEN + CORE,
        CORE + BROKEN,
        f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS NoSuch)\n",
    ],
    ids=["before the search", "after the search", "without a module"],
)
def test_a_failure_with_the_named_qt(
    body: str, tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", body)
    # A Qt 6 of a preset that is meant for another computer proves nothing.
    variables = {"Qt6_DIR": "/nowhere/lib/cmake/Qt6"}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    options = ["--qt-path", str(old)]
    result = tool("build", *options, cwd=project, env={PREFIXES: str(new)})
    assert end(result) == (1, CONFIGURING_FAILED)
    record = read_record(project / "build/dev")
    assert record
    assert record.qt_path == str(old)


@pytest.mark.scenario("build", "Two Qts in one build")
def test_two_qts_in_one_build(tool: Tool, old: Path, new: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", EITHER)
    env = {"QT_ROOT": str(old), "Qt6_ROOT": str(new)}
    result = tool("build", cwd=project, env=env)
    assert end(result) == (
        1,
        f"devflow4qt: CMake has taken Qt 6.8.3 in {old} and Qt 6.10.1 in {new} "
        "for one build in build/dev; name one of them with --qt-path",
    )
    assert not (project / "build/dev/built").exists()
    result = tool("build", "--qt-path", str(old), cwd=project, env=env)
    assert end(result) == built(old)
    assert packages(project) == {old / "lib/cmake"}


def test_two_qts_after_a_failure(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", EITHER + BROKEN)
    env = {"QT_ROOT": str(old), "Qt6_ROOT": str(new)}
    result = tool("build", cwd=project, env=env)
    assert result.status == 1
    # In the cache Qt6_DIR stands before QT_DIR.
    assert result.last.startswith(
        f"devflow4qt: CMake has taken Qt 6.10.1 in {new} and Qt 6.8.3 in {old} "
    )


def test_a_module_of_another_qt(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """The project itself mixes them, so naming one with `--qt-path` does not help."""
    search = f'find_package(Qt6Gui REQUIRED PATHS "{new}" NO_DEFAULT_PATH)\n'
    project = write_project(tmp_path / "demo", CORE + search)
    result = tool("build", "--qt-path", str(old), cwd=project)
    assert end(result) == (
        1,
        f"devflow4qt: CMake has taken Qt 6.8.3 in {old} and Qt 6.10.1 in {new} "
        "for one build in build/dev; look for what names another one than --qt-path "
        "does, such as a variable of CMake or a path in CMakeLists.txt"
        f"{old_policy(f'--qt-path {old} {POLICY}')}",
    )


def test_tools_of_the_host(tool: Tool, old: Path, new: Path, tmp_path: Path) -> None:
    fake_qt(new, "6.10.1", ("GuiTools",))
    search = f'find_package(Qt6GuiTools REQUIRED PATHS "{new}" NO_DEFAULT_PATH)\n'
    project = write_project(tmp_path / "demo", CORE + search)
    assert end(tool("build", "--qt-path", str(old), cwd=project)) == built(old)


@pytest.mark.parametrize(
    ("body", "given"),
    [
        pytest.param(CORE, "--qt-path {qt}", id="Qt6, --qt-path"),
        pytest.param(CORE, "-DQt6_ROOT={qt}", id="Qt6, -DQt6_ROOT"),
        pytest.param(EITHER, "--qt-path {qt}", id="QT NAMES, --qt-path"),
        # It alone leaves the other search to CMake.
        pytest.param(EITHER, "-DQt6_DIR={qt}/lib/cmake/Qt6", id="QT NAMES, -DQt6_DIR"),
    ],
)
def test_an_old_policy(
    *,
    body: str,
    given: str,
    tool: Tool,
    programs_home: Path,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    project = write_old_project(tmp_path / "demo", body)
    env = {PREFIXES: str(new)}
    options = [*given.format(qt=old).split(), "-DDEMO=ON"]
    result = tool("build", *options, cwd=project, env=env)
    assert result.status == 1
    command = f"--qt-path {old} -DDEMO=ON {POLICY}"
    assert result.last.endswith(old_policy(command))
    run_as_user(f"devflow4qt build {command}", project, programs_home, env)
    assert packages(project) == {old / "lib/cmake"}
    # CMake keeps the variable, so the next run needs no option.
    assert end(tool("build", cwd=project, env=env)) == built(old)


def test_an_old_policy_and_a_variable_of_the_caller(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """`--qt-path` alone is no way here: this run has it already."""
    project = write_old_project(tmp_path / "demo", CORE)
    env = {"Qt6_DIR": str(new / "lib/cmake/Qt6")}
    result = tool("build", "--qt-path", str(old), cwd=project, env=env)
    assert result.status == 1
    assert "did not accept" in result.last
    assert result.last.endswith(old_policy(f"--qt-path {old} {POLICY}"))


def test_an_old_policy_and_a_preset(
    tool: Tool, programs_home: Path, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_old_project(tmp_path / "demo", CORE)
    variables = {"Qt6_ROOT": str(old)}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    env = {PREFIXES: str(new)}
    result = tool("build", cwd=project, env=env)
    assert result.status == 1
    assert result.last.endswith(old_policy(POLICY))
    run_as_user(f"devflow4qt build {POLICY}", project, programs_home, env)
    assert packages(project) == {old / "lib/cmake"}


def test_an_old_policy_after_a_failed_run(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """The name of the failed run does not come back, so the command has it."""
    project = write_old_project(tmp_path / "demo", BROKEN)
    env = {PREFIXES: str(new)}
    assert tool("build", "--qt-path", str(old), cwd=project, env=env).status == 1
    write_old_project(project, CORE)
    result = tool("build", cwd=project, env=env)
    assert result.last.endswith(old_policy(f"--qt-path {old} {POLICY}"))


def test_no_hint_when_the_policy_is_not_the_reason(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """The command would be the one that has just failed."""
    search = f'find_package(Qt6Gui REQUIRED PATHS "{new}" NO_DEFAULT_PATH)\n'
    project = write_old_project(tmp_path / "demo", CORE + search)
    result = tool("build", "--qt-path", str(old), POLICY, cwd=project)
    assert result.status == 1
    assert result.last.endswith("a path in CMakeLists.txt")


# A folder in which a run has failed before.


@pytest.mark.parametrize(
    "options",
    [
        ["--qt-path", "{qt}"],
        ["-DQt6_ROOT={qt}"],
        ["-DQT_DIR={qt}/lib/cmake/Qt6"],
        ["-DCMAKE_PREFIX_PATH={qt}"],
    ],
)
def test_a_name_of_a_failed_run_counts(
    options: list[str], tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    given = [option.format(qt=old) for option in options]
    env = {PREFIXES: str(new)}
    assert tool("build", *given, cwd=project, env=env).status == 1
    write_project(project, EITHER)
    result = tool("build", "-DDEMO=ON", cwd=project, env=env)
    assert end(result) == built(old)
    assert packages(project) == {old / "lib/cmake"}
    record = read_record(project / "build/dev")
    assert record
    assert record.qt_path == (str(old) if options[0] == "--qt-path" else "")


def test_other_libraries_of_a_failed_run_stay_beside_a_direct_name(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """A folder for CMake can have a Qt and other libraries, which only it leads to."""
    write_project(old, files={"lib/cmake/Other/OtherConfig.cmake": ""})
    project = write_project(tmp_path / "demo", BROKEN)
    assert tool("build", f"-D{PREFIXES}={old}", cwd=project).status == 1
    write_project(project, f"{CORE}find_package(Other REQUIRED CONFIG)\n")
    result = tool("build", f"--qt-path={new}", cwd=project)
    assert end(result) == built(new, "6.10.1")
    assert read_cache(project / "build/dev")[PREFIXES] == str(old)


def test_an_option_takes_back_a_name_of_a_failed_run(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    assert tool("build", f"-DQt6_ROOT={old}", cwd=project).status == 1
    write_project(project, CORE)
    result = tool("build", "-DQt6_ROOT=", cwd=project, env={PREFIXES: str(new)})
    assert end(result) == built(new, "6.10.1")


def test_a_name_of_a_failed_run_that_does_not_fit(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    env = {PREFIXES: str(new)}
    assert tool("build", "--qt-path", str(old), cwd=project, env=env).status == 1
    write_project(project, NEWER)
    result = tool("build", cwd=project, env=env)
    assert result.status == 1
    named = "(named by --qt-path of a failed run)"
    assert f"did not accept Qt 6.8.3 in {old} {named}: " in result.last
    assert end(tool("build", cwd=project, env=env)) == built(new, "6.10.1")


def test_a_qt_of_a_failed_run_that_is_gone(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    options = {
        "--qt-path": f"--qt-path {old} of a failed run",
        "-DQt6_ROOT": f"-DQt6_ROOT={old} of a failed run",
    }
    for option, shown in options.items():
        assert tool("build", f"{option}={old}", cwd=project).status == 1
        old.rename(tmp_path / "away")
        assert end(tool("build", cwd=project)) == (
            2,
            f"devflow4qt: {shown} leads to no Qt 6; "
            "name the folder that holds lib/cmake/Qt6 with --qt-path",
        )
        (tmp_path / "away").rename(old)
    write_project(project, CORE)
    result = tool("build", "--qt-path", str(new), cwd=project)
    assert end(result) == built(new, "6.10.1")


@pytest.mark.parametrize(
    "first", ["--qt-path={qt}", "-DQt6_ROOT={qt}", "-DCMAKE_PREFIX_PATH={qt}"]
)
@pytest.mark.parametrize(
    "who",
    ["--qt-path", "-DCMAKE_PREFIX_PATH", "preset", "environment of a preset"],
)
def test_another_name_replaces_that_of_a_failed_run(
    *, first: str, who: str, tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    presets = {"name": "dev"}
    write_presets(project, presets)
    options = [first.format(qt=old), "-DDEMO=ON"]
    assert tool("build", *options, cwd=project).status == 1
    write_project(project, CORE)
    kinds = {"preset": "cacheVariables", "environment of a preset": "environment"}
    options = [] if who in kinds else [f"{who}={new}"]
    if who in kinds:
        write_presets(project, {**presets, kinds[who]: {PREFIXES: str(new)}})
    result = tool("build", *options, cwd=project)
    assert result.status == 0
    assert result.last.endswith(f" with Qt 6.10.1 in {new}")
    assert packages(project) == {new / "lib/cmake"}
    assert read_cache(project / "build/dev")["DEMO"] == "ON"
    record = read_record(project / "build/dev")
    assert record
    assert record.qt_path == (str(new) if who == "--qt-path" else "")


@pytest.mark.parametrize("who", ["--qt-path", "environment of a preset"])
def test_the_folders_of_other_libraries_stay(
    who: str, tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    """A direct name wins over them, so nothing of `CMAKE_PREFIX_PATH` has to go.

    Beside another `CMAKE_PREFIX_PATH` only its Qt goes.
    """
    project = write_project(tmp_path / "demo", BROKEN)
    prefixes = f"/other;{old}"
    assert tool("build", f"-D{PREFIXES}={prefixes}", cwd=project).status == 1
    write_project(project, CORE)
    options = ["--qt-path", str(new)] if who == "--qt-path" else []
    if not options:
        prefixes = "/other"
        environment = {PREFIXES: str(new)}
        write_presets(project, {"name": "dev", "environment": environment})
    result = tool("build", *options, cwd=project)
    assert result.last.endswith(f" with Qt 6.10.1 in {new}")
    assert read_cache(project / "build/dev")[PREFIXES] == prefixes


def test_a_name_that_is_taken_back(tool: Tool, old: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    assert tool("build", f"-DQt6_ROOT={old}", cwd=project).status == 1
    write_project(project, IF_THERE)
    assert end(tool("build", "-DQt6_ROOT=", cwd=project)) == (0, BUILT)


@pytest.mark.parametrize("more", [[], ["-DX=1"]])
def test_refused_twice(
    *,
    more: list[str],
    tool: Tool,
    programs: dict[str, Program],
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """Plain CMake changes the cache only when it learns something new."""
    project = write_project(tmp_path / "demo", NEWER)
    env = {PREFIXES: str(new)}
    for _ in range(2):
        assert tool("build", f"--qt-path={old}", cwd=project, env=env).status == 1
    assert plain_cmake(programs, project, *more, env=env).returncode == 0
    result = tool("build", cwd=project, env=env)
    assert end(result) == built(new, "6.10.1")
    assert read_cache(project / "build/dev").get("X") == ("1" if more else None)


@pytest.mark.parametrize("found", [False, True])
@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.scenario("build", "Refused after plain CMake")
def test_refused_where_plain_cmake_has_failed(
    *,
    found: bool,
    fails: bool,
    tool: Tool,
    programs: dict[str, Program],
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """The cache comes back, whatever CMake has found before and generated since."""
    project = write_project(tmp_path / "demo", CORE + BROKEN if found else BROKEN)
    env = {PREFIXES: str(new)}
    options = ("-G", "Ninja", "-DDEMO=ON")
    assert plain_cmake(programs, project, *options, env=env).returncode == 1
    folder = project / "build/dev"
    cache = (folder / "CMakeCache.txt").read_bytes()
    assert (b"Qt6_DIR" in cache) is found
    write_project(project, NEWER + BROKEN * fails)
    for more, lost in (
        ([], ""),
        ([], ""),
        (["-DDEMO=OFF", "-DX=1"], "the -D of this run were not kept; "),
        ([], ""),
    ):
        result = tool("build", "--qt-path", str(old), *more, cwd=project, env=env)
        assert end(result) == (
            1,
            f"devflow4qt: the project did not accept Qt 6.8.3 in {old} "
            f"(named by --qt-path): CMake has taken Qt 6.10.1 in {new} for build/dev; "
            f"{lost}{OR_NONE}",
        )
        assert (folder / "CMakeCache.txt").read_bytes() == cache
        assert read_record(folder) == Record(project, accepted=False)
    write_project(project, NEWER)
    result = tool("build", cwd=project, env=env)
    assert end(result) == built(new, "6.10.1")
    assert notices(result.err) == []
    after = read_cache(folder)
    assert (after["DEMO"], "X" in after) == ("ON", False)


def test_another_failure_where_plain_cmake_has_failed(
    tool: Tool, programs: dict[str, Program], old: Path, tmp_path: Path
) -> None:
    """As with plain CMake: no Qt was refused, so nothing is put back."""
    project = write_project(tmp_path / "demo", BROKEN)
    options = ("-G", "Ninja", "-DX=1")
    assert plain_cmake(programs, project, *options).returncode == 1
    result = tool("build", "-DY=1", "--qt-path", str(old), cwd=project)
    assert end(result) == (1, CONFIGURING_FAILED)
    write_project(project, CORE)
    result = tool("build", "--qt-path", str(old), cwd=project)
    assert end(result) == built(old)
    assert notices(result.err) == []
    cache = read_cache(project / "build/dev")
    assert (cache["X"], cache["Y"]) == ("1", "1")


def test_a_stop_where_plain_cmake_has_failed(
    start: Callable[..., subprocess.Popen[bytes]],
    programs: dict[str, Program],
    old: Path,
    tmp_path: Path,
) -> None:
    """No Qt was refused, so what CMake has written until then stays."""
    project = write_project(tmp_path / "demo", BROKEN)
    options = ("-G", "Ninja", "-DDEMO=ON")
    assert plain_cmake(programs, project, *options).returncode == 1
    # CMake writes the cache at the end of configuring; the project does it for the test.
    cache = "${CMAKE_BINARY_DIR}/CMakeCache.txt"
    wait = f"""\
file(APPEND {cache} "X:STRING=1\\n")
message(NOTICE "waiting")
execute_process(COMMAND sleep 60)
"""
    write_project(project, CORE + wait)
    options = ("--qt-path", str(old), "-DX=1")
    process = start("build", *options, cwd=project, stderr=subprocess.PIPE)
    assert process.stderr
    assert b"waiting\n" in iter(process.stderr.readline, b"")
    process.terminate()
    assert process.wait(timeout=30) == 1
    after = read_cache(project / "build/dev")
    assert (after["DEMO"], after["X"]) == ("ON", "1")


@pytest.mark.parametrize("found", ["all of it", "only the first package"])
@pytest.mark.parametrize("name", [PREFIXES, "Qt6_ROOT", "QT_ROOT", "both roots"])
@pytest.mark.parametrize("who", ["--qt-path={qt}", "-DCMAKE_PREFIX_PATH={qt}"])
def test_a_qt_that_plain_cmake_has_left(
    *,
    found: str,
    name: str,
    who: str,
    tool: Tool,
    programs: dict[str, Program],
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """CMake would keep the Qt of its cache, with the tools, although another is named."""
    first = f"{ISOLATED}find_package(QT NAMES Qt6 Qt5 REQUIRED)\n"
    body = EITHER if found == "all of it" else first
    project = write_project(tmp_path / "demo", body + BROKEN)
    names = ["Qt6_ROOT", "QT_ROOT"] if name == "both roots" else [name]
    options = ["-G", "Ninja", "-DX=1", *(f"-D{name}={new}" for name in names)]
    # What leads to no Qt 6 stays, as does the first place where CMake looks.
    others = {PREFIXES: "/other", "Qt6_ROOT": "/none", "QT_ROOT": "/five"}
    kept = {name: value for name, value in others.items() if name not in names}
    options += [f"-D{name}={value}" for name, value in kept.items()]
    env = {PREFIXES: str(new)}  # for the search that a single root does not lead
    assert plain_cmake(programs, project, *options, env=env).returncode == 1
    left = packages(project)
    assert left == {new / "lib/cmake"}
    write_project(project, EITHER)
    result = tool("build", who.format(qt=old), cwd=project)
    assert end(result) == built(old)
    assert packages(project) == {old / "lib/cmake"}
    # The variables of plain CMake that name no Qt stay, and the weaker name too.
    cache = read_cache(project / "build/dev")
    kept["X"] = "1"
    if name == PREFIXES:
        kept[PREFIXES] = str(new)
    if "PREFIX" in who:
        kept[PREFIXES] = str(old)
    assert {name: cache.get(name) for name in kept} == kept
    assert not {"Qt6_ROOT", "QT_ROOT"} & set(names) & set(cache)


def test_a_qt_that_plain_cmake_has_left_and_nobody_names(
    tool: Tool, programs: dict[str, Program], old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE + BROKEN)
    options = ["-G", "Ninja", f"-D{PREFIXES}={new}"]
    assert plain_cmake(programs, project, *options).returncode == 1
    write_project(project, CORE)
    result = tool("build", cwd=project, env={PREFIXES: str(old)})
    assert end(result) == built(new, "6.10.1")
    assert " -U" not in cmake_lines(result.err)[0]


@pytest.mark.parametrize("first", ["--qt-path={qt}", "-DQt6_DIR={qt}/lib/cmake/Qt6"])
def test_plain_cmake_after_a_failed_run_with_a_name(
    *,
    first: str,
    tool: Tool,
    programs: dict[str, Program],
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """What the developer did last counts, not the name in the record."""
    project = write_project(tmp_path / "demo", BROKEN)
    assert tool("build", first.format(qt=old), cwd=project).status == 1
    direct = f"-DQt6_DIR={new}/lib/cmake/Qt6"
    assert plain_cmake(programs, project, direct).returncode == 1
    write_project(project, CORE)
    assert end(tool("build", cwd=project)) == built(new, "6.10.1")
    record = read_record(project / "build/dev")
    assert record
    assert record.qt_path == ""


def test_an_option_of_a_failed_run_before_plain_cmake(
    tool: Tool, programs: dict[str, Program], home: Path, tmp_path: Path
) -> None:
    """Also in a command that a message offers, what the developer did last counts."""
    kit = fake_qt(home / f"Qt/6.8.3/{KIT}", "6.8.3")
    project = write_project(tmp_path / "demo", CORE)
    assert tool("build", "-DB=1", cwd=project).status == 3
    assert plain_cmake(programs, project, "-DB=2").returncode == 1
    result = tool("build", "-DC=1", cwd=project)
    assert result.status == 3
    assert notices(result.err) == []
    assert result.err.splitlines()[-2].endswith(f"build --qt-path {kit} -DC=1")
    record = read_record(project / "build/dev")
    assert record
    assert record.defines == ("C=1",)
    assert read_cache(project / "build/dev")["B"] == "2"


def test_what_counts_again_is_told(tool: Tool, old: Path, tmp_path: Path) -> None:
    """Whoever has stopped a run for a slip would be surprised otherwise."""
    link = tmp_path / "a link"
    link.symlink_to(old)
    project = write_project(tmp_path / "demo", BROKEN)
    options = ["--qt-path", str(link), "-DX=1", "-DY=a b"]
    first = tool("build", *options, cwd=project)
    assert (first.status, notices(first.err)) == (1, [])
    for more, said in (
        (options, []),
        ([], [f"{RUN_BEFORE} --qt-path '{link}', -DX=1 and '-DY=a b' count again"]),
        (options[2:], [f"{RUN_BEFORE} --qt-path '{link}' counts again"]),
        # The name of this run replaces that of the other one.
        ([f"-DQt6_ROOT={old}", "-DY=2"], [f"{RUN_BEFORE} -DX=1 counts again"]),
        (["-DY=2"], [f"{RUN_BEFORE} -DX=1 and -DQt6_ROOT={old} count again"]),
        (["-DQt6_ROOT=", "-DX=2", "-DY=2"], []),
    ):
        result = tool("build", *more, cwd=project)
        assert (result.status, notices(result.err)) == (1, said)
    write_project(project, CORE)
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    assert notices(tool("build", cwd=project).err) == []


def test_a_run_that_is_stopped_keeps_its_name(
    start: Callable[..., subprocess.Popen[bytes]],
    tool: Tool,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    wait = 'message(NOTICE "waiting")\nexecute_process(COMMAND sleep 60)\n'
    project = write_project(tmp_path / "demo", CORE + wait)
    options = ["--qt-path", str(old)]
    process = start("build", *options, cwd=project, stderr=subprocess.PIPE)
    assert process.stderr
    assert b"waiting\n" in iter(process.stderr.readline, b"")
    process.terminate()
    assert process.wait(timeout=30) == 1
    write_project(project, CORE)
    result = tool("build", cwd=project, env={PREFIXES: str(new)})
    assert end(result) == built(old)


# A folder that has its Qt already keeps the name.


def test_the_record_keeps_the_path(tool: Tool, old: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", CORE)
    link = tmp_path / "link"
    link.symlink_to(old)
    for options, path in (
        (["--qt-path", str(old)], old),
        ([], old),
        (["--qt-path", str(link)], link),
        ([f"-DQt6_DIR={old}/lib/cmake/Qt6"], link),
    ):
        result = tool("build", *options, cwd=project)
        assert result.status == 0
        assert f"env Qt6_ROOT={path} QT_ROOT={path} " in result.err
        record = read_record(project / "build/dev")
        assert record
        assert record.qt_path == str(path)


# What the tool says about ~/Qt when nobody has named a Qt.


@pytest.mark.parametrize("below", ["", "src"])
@pytest.mark.scenario("build", "Qt of the system")
def test_the_qt_of_the_system(
    *,
    below: str,
    tool: Tool,
    programs_home: Path,
    home: Path,
    system: Path,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "a demo", CORE, files={"src/a.txt": ""})
    kit = fake_qt(home / f"Qt/6.8.3/{KIT}", "6.8.3")
    env = {PREFIXES: str(system)}
    here = project / below
    result = tool("build", "-DDEMO=a b", cwd=here, env=env)
    assert end(result) == built(system, "6.4.2")
    folder = f"'{project}/build/dev'" if below else "build/dev"
    command = f"rm -rf {folder} && devflow4qt build --qt-path {kit} '-DDEMO=a b'"
    said = [f"project: {project}"] if below else []
    assert notices(result.err) == [
        *said,
        f"CMake has taken Qt 6.4.2 in {system} for build/dev, and ~/Qt also has "
        f"Qt 6.8.3 in {kit}; to build with Qt 6.8.3, run this line, {removes()}: {command}",
    ]
    assert notices(tool("build", cwd=here, env=env).err) == said
    run_as_user(command, here, programs_home, env)
    record = read_record(project / "build/dev")
    assert record
    assert record.qt == Qt(kit / "lib/cmake/Qt6", "6.8.3")
    assert read_cache(project / "build/dev")["DEMO"] == "a b"


def test_several_qts_in_the_home_folder(
    tool: Tool, home: Path, system: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    versions = ("6.10.1", "6.8.3", "6.4.2")
    kits = [
        fake_qt(home / "Qt" / version / KIT, version, ("Core", "Gui"))
        for version in versions
    ]
    assert tool("build", "-DDEMO=ON", cwd=project).status == 1
    write_project(project, CORE)
    # The one that is taken is not another one, and a failed run has set a variable.
    link = tmp_path / "link"
    link.symlink_to(kits[1])
    result = tool("build", cwd=project, env={PREFIXES: str(link)})
    assert notices(result.err) == [
        f"{RUN_BEFORE} -DDEMO=ON counts again",
        f"CMake has taken Qt 6.8.3 in {link} for build/dev, and ~/Qt also has "
        f"Qt 6.10.1 in {kits[0]}, Qt 6.4.2 in {kits[2]}; to build with Qt 6.10.1, "
        f"run this line, {removes()}: "
        f"rm -rf build/dev && devflow4qt build --qt-path {kits[0]} -DDEMO=ON",
    ]


@pytest.mark.parametrize("who", ["--qt-path", "option", "preset", "failed run"])
def test_no_notice_when_a_qt_was_named(
    who: str, tool: Tool, home: Path, old: Path, tmp_path: Path
) -> None:
    fake_qt(home / f"Qt/6.10.1/{KIT}", "6.10.1")
    project = write_project(tmp_path / "demo", CORE)
    options = {"--qt-path": [f"--qt-path={old}"], "option": [f"-D{PREFIXES}={old}"]}
    if who == "preset":
        write_presets(project, {"name": "dev", "cacheVariables": {PREFIXES: str(old)}})
    if who == "failed run":
        write_project(project, BROKEN)
        assert tool("build", f"--qt-path={old}", cwd=project).status == 1
        write_project(project, CORE)
    result = tool("build", *options.get(who, []), cwd=project)
    said = [f"{RUN_BEFORE} --qt-path {old} counts again"] if who == "failed run" else []
    assert (result.status, notices(result.err)) == (0, said)


def test_no_notice_without_a_qt(tool: Tool, home: Path, tmp_path: Path) -> None:
    fake_qt(home / f"Qt/6.10.1/{KIT}", "6.10.1")
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", cwd=project)
    assert (end(result), notices(result.err)) == ((0, BUILT), [])


@pytest.mark.parametrize("more", ["", "/other:"])
def test_a_preset_that_only_passes_on_the_folders_of_the_caller(
    more: str, tool: Tool, home: Path, system: Path, tmp_path: Path
) -> None:
    """Then nobody has named a Qt, so the notice is there."""
    fake_qt(home / f"Qt/6.10.1/{KIT}", "6.10.1")
    project = write_project(tmp_path / "demo", CORE)
    variables = {PREFIXES: f"{more}$penv{{{PREFIXES}}}"}
    write_presets(project, {"name": "dev", "environment": variables})
    result = tool("build", cwd=project, env={PREFIXES: str(system)})
    assert result.status == 0
    assert len(notices(result.err)) == 1


def test_a_preset_that_adds_a_folder_for_cmake(
    *, tool: Tool, home: Path, system: Path, new: Path, old: Path, tmp_path: Path
) -> None:
    fake_qt(home / f"Qt/6.10.1/{KIT}", "6.10.1")
    project = write_project(tmp_path / "demo", CORE)
    variables = {PREFIXES: f"{old}:$penv{{{PREFIXES}}}"}
    write_presets(project, {"name": "dev", "environment": variables})
    env = {PREFIXES: str(system)}
    result = tool("build", cwd=project, env=env)
    assert (result.status, notices(result.err)) == (0, [])
    assert result.last.endswith(f" with Qt 6.8.3 in {old}")
    (project / "build").rename(tmp_path / "first")
    write_project(project, NEWER)
    result = tool("build", cwd=project, env={PREFIXES: str(new)})
    assert result.status == 1
    assert f"did not accept Qt 6.8.3 in {old} (named by the preset 'dev'): " in (
        result.last
    )


def test_a_build_folder_that_must_not_be_removed(
    tool: Tool, home: Path, system: Path, tmp_path: Path
) -> None:
    kit = fake_qt(home / f"Qt/6.8.3/{KIT}", "6.8.3")
    project = write_project(tmp_path / "work/demo", CORE)
    folder = tmp_path / "work/out"
    write_presets(project, {"name": "dev", "binaryDir": str(folder)})
    result = tool("build", cwd=project, env={PREFIXES: str(system)})
    assert result.status == 0
    assert notices(result.err) == [
        f"CMake has taken Qt 6.4.2 in {system} for {folder}, and ~/Qt also has "
        f"Qt 6.8.3 in {kit}; a new build folder gets one with --qt-path FOLDER"
    ]


def test_the_notice_after_plain_cmake_has_failed(
    tool: Tool, programs: dict[str, Program], home: Path, system: Path, tmp_path: Path
) -> None:
    """Its variables are only in the folder that the command removes."""
    kit = fake_qt(home / f"Qt/6.8.3/{KIT}", "6.8.3")
    project = write_project(tmp_path / "demo", BROKEN)
    assert plain_cmake(programs, project, "-G", "Ninja", "-DX=1").returncode == 1
    write_project(project, CORE)
    result = tool("build", cwd=project, env={PREFIXES: str(system)})
    assert result.status == 0
    (notice,) = notices(result.err)
    assert notice.endswith(
        f"; to build with Qt 6.8.3, run this line, {removes()}: "
        f"rm -rf build/dev && devflow4qt build --qt-path {kit}"
    )

"""The Qt of a build folder that has one already: it stays, and nothing gets lost."""

import subprocess
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import CACHE, read_cache
from devflow4qt.programs import Program
from devflow4qt.qt import Qt
from devflow4qt.record import Record, read_record
from tests.support import (
    BROKEN,
    BUILT,
    ISOLATED,
    NEW,
    PREFIXES,
    STEP,
    Result,
    built,
    cmake_lines,
    configure_line,
    end,
    fake_qt,
    git,
    packages,
    plain_cmake,
    removes,
    run_as_user,
    snapshot,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

# A build step with the Qt in its command line, as a compiler has it. Each time that it
# runs, it writes the Qt into the file `steps`.
COMPILE: Final = """\
add_custom_command(OUTPUT compiled
    COMMAND ${CMAKE_COMMAND} -E echo ${Qt6_DIR} >> steps
    COMMAND ${CMAKE_COMMAND} -E touch compiled)
add_custom_target(compile ALL DEPENDS compiled)
"""
CORE: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{COMPILE}"
NEWER: Final = CORE.replace("Qt6 REQUIRED", "Qt6 6.9 REQUIRED")
# As a project does it that can use Qt 5 too.
EITHER: Final = f"""{ISOLATED}\
find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
find_package(Qt${{QT_VERSION_MAJOR}} REQUIRED COMPONENTS Core)
{COMPILE}"""
WITH_GUI: Final = f"""\
option(WITH_GUI "" ON)
if(WITH_GUI)
{CORE}endif()
"""
PACKAGE: Final = "lib/cmake/Qt6"  # the folder of Qt6Config.cmake in a Qt
LEAVE_OUT: Final = "leave out --qt-path to keep the Qt of the folder, or "


def anew(options: str, version: str = "6.10.1", folder: str = "build/dev") -> str:
    """Return the end of a message with the commands that build with another Qt."""
    return (
        f"build anew with Qt {version}, {removes(folder)}: "
        f"rm -rf {folder} && devflow4qt build{options and ' '}{options}"
    )


def command_of(result: Result) -> str:
    """Return the line that a refusal suggests."""
    return result.last.partition(f"{removes()}: ")[2]


def steps(project: Path) -> list[str]:
    """Return the Qts with which the build step has run in `build/dev`."""
    return (project / "build/dev/steps").read_text(encoding="utf-8").splitlines()


def record_of(project: Path) -> Record:
    record = read_record(project / "build/dev")
    assert record
    return record


def refused(result: Result, message: str) -> None:
    """Check that a run has ended before anything was configured."""
    assert end(result) == (2, f"devflow4qt: {message}")
    assert cmake_lines(result.err) == []


@pytest.fixture
def old(tmp_path: Path) -> Path:
    return fake_qt(tmp_path / "qt/6.8.3", "6.8.3", ("Core", "CoreTools"))


@pytest.fixture
def new(tmp_path: Path) -> Path:
    return fake_qt(tmp_path / "qt/6.10.1", "6.10.1", ("Core", "CoreTools", "Gui"))


@pytest.fixture
def project(tool: Tool, old: Path, tmp_path: Path) -> Path:
    """A project with `build/dev`, for which `--qt-path` has named 6.8.3."""
    folder = write_project(tmp_path / "demo", CORE)
    assert end(tool("build", f"--qt-path={old}", cwd=folder)) == built(old)
    return folder


@pytest.fixture
def found_project(tool: Tool, old: Path, tmp_path: Path) -> Path:
    """A project with `build/dev`, for which CMake has found 6.8.3 by itself."""
    folder = write_project(tmp_path / "demo", CORE)
    assert end(tool("build", cwd=folder, env={PREFIXES: str(old)})) == built(old)
    return folder


# A name of another Qt: nothing is changed.


@pytest.mark.scenario("build", "Another Qt")
def test_another_qt(
    tool: Tool, programs_home: Path, project: Path, old: Path, new: Path
) -> None:
    before = snapshot(project)
    for _ in range(2):
        refused(
            tool("build", "--qt-path", str(new), cwd=project),
            f"build/dev has Qt 6.8.3 in {old}, but --qt-path names Qt 6.10.1 in {new}; "
            f"{LEAVE_OUT}{anew(f'--qt-path {new}')}",
        )
        assert snapshot(project) == before
    assert end(tool("build", cwd=project)) == built(old)
    assert steps(project) == [str(old / PACKAGE)]
    result = tool("build", "--qt-path", str(new), cwd=project)
    run_as_user(command_of(result), project, programs_home)
    assert steps(project) == [str(new / PACKAGE)]
    assert record_of(project) == Record(
        project,
        accepted=True,
        qt=Qt(new / PACKAGE, "6.10.1"),
        qt_path=str(new),
    )


@pytest.mark.parametrize(
    ("option", "below"),
    [
        ("-DQt6_DIR", PACKAGE),
        ("-DQT_DIR", PACKAGE),
        ("-DQt6_ROOT", ""),
        ("-DCMAKE_PREFIX_PATH", ""),
    ],
)
def test_a_name_with_minus_d(
    *,
    option: str,
    below: str,
    tool: Tool,
    programs_home: Path,
    project: Path,
    old: Path,
    new: Path,
) -> None:
    """It counts also when the caller has the same value, which alone does not count."""
    before = snapshot(project)
    env = {PREFIXES: str(new)}
    given = f"{option}={new / below}"
    result = tool("build", given, "-DDEMO=a b", cwd=project, env=env)
    refused(
        result,
        f"build/dev has Qt 6.8.3 in {old}, but {option} names Qt 6.10.1 in {new}; "
        f"leave out {option} to keep the Qt of the folder, or "
        f"{anew(f"{given} '-DDEMO=a b'")}",
    )
    assert snapshot(project) == before
    run_as_user(command_of(result), project, programs_home, env)
    assert packages(project) == {new / "lib/cmake"}


def test_several_names(tool: Tool, project: Path, old: Path, new: Path) -> None:
    system = fake_qt(new.parent / "6.4.2", "6.4.2")
    options = [f"--qt-path={new}", f"-DQt6_ROOT={new}"]
    refused(
        tool("build", *options, cwd=project),
        f"build/dev has Qt 6.8.3 in {old}, but --qt-path names Qt 6.10.1 in {new}, "
        f"-DQt6_ROOT names Qt 6.10.1 in {new}; leave out --qt-path and -DQt6_ROOT "
        "to keep the Qt of the folder, or "
        f"{anew(f'--qt-path {new} -DQt6_ROOT={new}')}",
    )
    prefixes = f"-D{PREFIXES}={new};{system}"
    refused(
        tool("build", prefixes, cwd=project),
        f"build/dev has Qt 6.8.3 in {old}, but -D{PREFIXES} names Qt 6.10.1 in {new}, "
        f"-D{PREFIXES} names Qt 6.4.2 in {system}; leave out -D{PREFIXES} "
        f"to keep the Qt of the folder, or {anew(f"'{prefixes}'")}",
    )
    # One of several is enough, and the folder keeps its own.
    result = tool("build", f"-D{PREFIXES}={new};{old}", cwd=project)
    assert end(result) == built(old)
    assert steps(project) == [str(old / PACKAGE)]


@pytest.mark.parametrize("name", [PREFIXES, "Qt6_ROOT"])
@pytest.mark.parametrize("where", ["cacheVariables", "environment"])
@pytest.mark.scenario("build", "Preset with a new Qt")
def test_a_preset_with_a_new_qt(
    *,
    name: str,
    where: str,
    tool: Tool,
    programs_home: Path,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    write_presets(project, {"name": "dev", where: {name: str(old)}})
    result = tool("build", cwd=project)
    assert result.status == 0
    assert result.last.endswith(f" with Qt 6.8.3 in {old}")
    write_presets(project, {"name": "dev", where: {name: str(new)}})
    before = snapshot(project)
    for _ in range(2):
        result = tool("build", cwd=project)
        refused(
            result,
            f"build/dev has Qt 6.8.3 in {old}, but the preset 'dev' names Qt 6.10.1 "
            f"in {new}; take it out of the preset 'dev' to keep the Qt of the folder, "
            f"or {anew('')}",
        )
        assert snapshot(project) == before
    write_presets(project, {"name": "dev"})
    result = tool("build", cwd=project)
    assert result.last.endswith(f" with Qt 6.8.3 in {old}")
    assert steps(project) == [str(old / PACKAGE)]
    write_presets(project, {"name": "dev", where: {name: str(new)}})
    run_as_user(command_of(tool("build", cwd=project)), project, programs_home)
    assert packages(project) == {new / "lib/cmake"}


@pytest.mark.parametrize("option", ["-DQt6_DIR={qt}/lib/cmake/Qt6", "--qt-path={qt}"])
def test_an_option_that_hides_a_new_qt_of_a_preset(
    option: str, tool: Tool, project: Path, old: Path, new: Path
) -> None:
    """Without the option the preset counts again, so leaving it out is not enough."""
    system = fake_qt(new.parent / "6.4.2", "6.4.2")
    named = option.partition("=")[0]
    name = "Qt6_DIR" if named.startswith("-D") else PREFIXES
    given = option.format(qt=system)
    for qt, more in ((new, " and take it out of the preset 'dev'"), (old, "")):
        value = str(qt / PACKAGE) if name == "Qt6_DIR" else str(qt)
        write_presets(project, {"name": "dev", "cacheVariables": {name: value}})
        refused(
            tool("build", given, cwd=project),
            f"build/dev has Qt 6.8.3 in {old}, but {named} names Qt 6.4.2 in {system}; "
            f"leave out {named}{more} to keep the Qt of the folder, or "
            f"{anew(given.replace('path=', 'path '), '6.4.2')}",
        )
    assert tool("build", cwd=project).status == 0


def test_folders_for_cmake_in_the_place_of_those_of_a_preset(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    write_presets(project, {"name": "dev", "cacheVariables": {PREFIXES: str(old)}})
    assert tool("build", cwd=project).status == 0
    option = f"-D{PREFIXES}"
    refused(
        tool("build", f"{option}={new}", cwd=project),
        f"build/dev has Qt 6.8.3 in {old}, but {option} names Qt 6.10.1 in {new}; "
        f"leave out {option} to keep the Qt of the folder, or "
        f"{anew(f'{option}={new}')}",
    )
    # An empty value names none, so the folder keeps its Qt.
    result = tool("build", f"{option}=", cwd=project)
    assert result.last.endswith(f" with Qt 6.8.3 in {old}")


@pytest.mark.parametrize("who", ["caller", "--qt-path"])
@pytest.mark.scenario("build", "Changed by plain CMake")
def test_changed_by_plain_cmake(
    *,
    who: str,
    tool: Tool,
    programs: dict[str, Program],
    programs_home: Path,
    project: Path,
    old: Path,
    new: Path,
) -> None:
    write_project(project, EITHER)  # so two variables of the cache name it
    fresh = plain_cmake(
        programs, project, "--fresh", "-G", "Ninja", env={PREFIXES: str(new)}
    )
    assert fresh.returncode == 0
    # Leaving out the option would not help, so nobody is told to do so.
    options = [f"--qt-path={new}"] if who == "--qt-path" else []
    before = snapshot(project)
    for _ in range(2):
        result = tool("build", *options, cwd=project)
        refused(
            result,
            f"build/dev has Qt 6.8.3 in {old}, but its CMakeCache.txt names Qt 6.10.1 "
            f"in {new}; {anew(f'--qt-path {new}')}",
        )
        assert snapshot(project) == before
    run_as_user(command_of(result), project, programs_home)
    assert packages(project) == {new / "lib/cmake"}


def test_changed_by_plain_cmake_beside_the_right_name(
    tool: Tool, programs: dict[str, Program], project: Path, old: Path, new: Path
) -> None:
    """The commands build with the Qt that this run names."""
    package = new / PACKAGE
    assert plain_cmake(programs, project, f"-DQT_DIR={package}").returncode == 0
    options = [f"--qt-path={old}", "-DDEMO=ON"]
    refused(
        tool("build", *options, cwd=project),
        f"build/dev has Qt 6.8.3 in {old}, but its CMakeCache.txt names Qt 6.10.1 "
        f"in {new}; {anew(f'--qt-path {old} -DDEMO=ON', '6.8.3')}",
    )


@pytest.mark.scenario("build", "Another variable")
def test_another_variable(
    tool: Tool, programs: dict[str, Program], found_project: Path, old: Path, new: Path
) -> None:
    for env in (
        {PREFIXES: str(new)},
        {"Qt6_ROOT": str(new), "QT_ROOT": str(new), "Qt6_DIR": str(new / PACKAGE)},
    ):
        result = tool("build", "--verbose", cwd=found_project, env=env)
        assert end(result) == built(old)
        assert cmake_lines(result.err)[0] == (
            f"env Qt6_ROOT={old} QT_ROOT={old} "
            f"{configure_line(programs, '-B build/dev')}"
        )
    assert steps(found_project) == [str(old / PACKAGE)]
    assert record_of(found_project).qt_path == ""


def test_a_new_search_does_not_follow_the_caller(
    tool: Tool, found_project: Path, old: Path, new: Path
) -> None:
    """The cache leads it nowhere: neither one for `QT` nor one for a module or tools."""
    fake_qt(old, "6.8.3", ("Core", "CoreTools", "Gui", "GuiTools"))
    fake_qt(new, "6.10.1", ("Core", "CoreTools", "Gui", "GuiTools"))
    write_project(found_project, EITHER.replace("COMPONENTS Core", "COMPONENTS Gui"))
    result = tool("build", cwd=found_project, env={PREFIXES: str(new)})
    assert end(result) == built(old)
    assert {"QT_DIR", "Qt6Gui_DIR", "Qt6GuiTools_DIR"} <= set(
        read_cache(found_project / "build/dev")
    )
    assert packages(found_project) == {old / "lib/cmake"}
    assert steps(found_project) == [str(old / PACKAGE)]


@pytest.mark.scenario("build", "Link to the same Qt")
def test_a_link_to_the_same_qt(
    tool: Tool, project: Path, old: Path, tmp_path: Path
) -> None:
    link = tmp_path / "link"
    link.symlink_to(old)
    assert end(tool("build", "--qt-path", str(link), cwd=project)) == built(old)
    assert steps(project) == [str(old / PACKAGE)]


@pytest.mark.scenario("build", "Link to another Qt")
def test_a_link_to_another_qt(
    tool: Tool, programs_home: Path, old: Path, new: Path, tmp_path: Path
) -> None:
    link = tmp_path / "link"
    link.symlink_to(old)
    project = write_project(tmp_path / "demo", CORE)
    assert end(tool("build", "--qt-path", str(link), cwd=project)) == built(link)
    link.unlink()
    link.symlink_to(new)
    before = snapshot(project)
    for _ in range(2):
        result = tool("build", cwd=project)
        refused(
            result,
            f"build/dev has Qt 6.8.3 in {old}, but its CMakeCache.txt names Qt 6.10.1 "
            f"in {link}; {anew(f'--qt-path {link}')}",
        )
        assert snapshot(project) == before
    # Another link to the Qt of the folder changes nothing.
    link.unlink()
    (tmp_path / "current").symlink_to(old)
    link.symlink_to("current")
    assert end(tool("build", cwd=project)) == built(link)
    assert steps(project) == [str(link / PACKAGE)]
    link.unlink()
    link.symlink_to(new)
    command = command_of(tool("build", cwd=project))
    run_as_user(command, project, programs_home)
    assert record_of(project).qt == Qt(new / PACKAGE, "6.10.1")


@pytest.mark.parametrize("cache", ["resolved", "gone"])
def test_a_link_that_only_the_record_knows(
    cache: str, tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    link = tmp_path / "link"
    link.symlink_to(old)
    resolved = "set(CMAKE_FIND_PACKAGE_RESOLVE_SYMLINKS ON)\n"
    project = write_project(tmp_path / "demo", resolved + CORE)
    assert end(tool("build", "--qt-path", str(link), cwd=project)) == built(old)
    assert end(tool("build", cwd=project)) == built(old)
    link.unlink()
    link.symlink_to(new)
    if cache == "gone":
        (project / "build/dev" / CACHE).unlink()
    before = snapshot(project)
    refused(
        tool("build", cwd=project),
        f"build/dev has Qt 6.8.3 in {old}, but --qt-path of an earlier run names "
        f"Qt 6.10.1 in {link}; name {old} with --qt-path to keep the Qt of the folder, "
        f"or {anew(f'--qt-path {link}')}",
    )
    assert snapshot(project) == before
    # A name of another kind counts for this run, also for the tools of the Qt.
    result = tool("build", f"-DQt6_DIR={old / PACKAGE}", cwd=project)
    assert end(result) == built(old)
    assert packages(project) == {old / "lib/cmake"}
    assert end(tool("build", "--qt-path", str(old), cwd=project)) == built(old)
    assert end(tool("build", cwd=project)) == built(old)
    assert steps(project) == [str(old / PACKAGE)]


def test_a_link_that_is_gone(tool: Tool, old: Path, new: Path, tmp_path: Path) -> None:
    """The Qt itself is there, so the folder keeps it."""
    link = tmp_path / "link"
    link.symlink_to(old)
    project = write_project(tmp_path / "demo", CORE)
    assert end(tool("build", "--qt-path", str(link), cwd=project)) == built(link)
    link.unlink()
    result = tool("build", cwd=project, env={PREFIXES: str(new)})
    assert result.status == 0
    assert record_of(project).qt == Qt(old / PACKAGE, "6.8.3")
    assert packages(project) == {old / "lib/cmake"}


def test_a_new_version_in_the_same_folder(tool: Tool, project: Path, old: Path) -> None:
    fake_qt(old, "6.8.4")
    assert end(tool("build", cwd=project)) == built(old, "6.8.4")
    assert record_of(project).qt == Qt(old / PACKAGE, "6.8.4")
    fake_qt(old, "6.10.0")
    before = snapshot(project)
    refused(
        tool("build", cwd=project),
        f"build/dev has Qt 6.8.4 in {old}, which is gone, but its CMakeCache.txt names "
        f"Qt 6.10.0 in {old}; {anew(f'--qt-path {old}', '6.10.0')}",
    )
    assert snapshot(project) == before


@pytest.mark.scenario("build", "Folder that plain CMake has made")
def test_a_folder_that_plain_cmake_has_made(
    tool: Tool, programs: dict[str, Program], old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    options = ("-G", "Ninja", "-DCMAKE_BUILD_TYPE=Debug")
    made = plain_cmake(programs, project, *options, env={PREFIXES: str(old)})
    assert made.returncode == 0
    message = (
        f"build/dev has Qt 6.8.3 in {old}, but --qt-path names Qt 6.10.1 in {new}; "
        f"{LEAVE_OUT}{anew(f'--qt-path {new}')}"
    )
    before = snapshot(project)
    refused(tool("build", "--qt-path", str(new), cwd=project), message)
    assert snapshot(project) == before
    result = tool("build", cwd=project, env={PREFIXES: str(new)})
    assert end(result) == built(old)
    assert record_of(project).qt == Qt(old / PACKAGE, "6.8.3")
    refused(tool("build", "--qt-path", str(new), cwd=project), message)


def test_a_relative_path_in_the_cache_of_plain_cmake(
    tool: Tool, programs: dict[str, Program], old: Path, new: Path, tmp_path: Path
) -> None:
    """CMake leaves it as it is, and counts from the project, not from the user."""
    project = write_project(tmp_path / "demo", CORE, files={"src/a.txt": ""})
    given = f"-DQt6_DIR=../qt/6.8.3/{PACKAGE}"
    assert plain_cmake(programs, project, "-G", "Ninja", given).returncode == 0
    for _ in range(2):
        result = tool("build", cwd=project / "src", env={PREFIXES: str(new)})
        assert result.status == 0
        assert record_of(project).qt == Qt(old / PACKAGE, "6.8.3")


@pytest.mark.scenario("build", "Folder around other builds")
def test_a_folder_around_other_builds(
    tool: Tool, project: Path, old: Path, new: Path
) -> None:
    write_presets(project, {"name": "all", "binaryDir": "${sourceDir}/build"})
    before = snapshot(project / "build/dev")
    options = ["--preset", "all", "--qt-path"]
    result = tool("build", *options, str(old), cwd=project)
    assert end(result) == (
        0,
        f"devflow4qt: built build (no build type) with Qt 6.8.3 in {old}",
    )
    assert snapshot(project / "build/dev") == before
    refused(
        tool("build", *options, str(new), cwd=project),
        f"build has Qt 6.8.3 in {old}, but --qt-path names Qt 6.10.1 in {new}; "
        f"{LEAVE_OUT}give the preset 'all' another binaryDir for Qt 6.10.1",
    )


@pytest.mark.parametrize("known", ["a file", "build/install"])
@pytest.mark.scenario("build", "Files that are no build")
def test_a_folder_with_what_is_no_build(
    known: str, tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    write_presets(project, {"name": "all", "binaryDir": "${sourceDir}/build"})
    options = ["--preset", "all", "--qt-path"]
    assert tool("build", *options, str(old), cwd=project).status == 0
    if known == "a file":
        (project / "build/package.sh").touch()
        git(project, "init", "--quiet")
        git(project, "add", "build/package.sh")
    else:
        (project / known).mkdir()
    refused(
        tool("build", *options, str(new), cwd=project),
        f"build has Qt 6.8.3 in {old}, but --qt-path names Qt 6.10.1 in {new}; "
        f"{LEAVE_OUT}give the preset 'all' another binaryDir for Qt 6.10.1",
    )


def test_a_folder_at_another_place(
    tool: Tool, project: Path, old: Path, new: Path, tmp_path: Path
) -> None:
    """Whose files are there cannot be proven, so no command removes them."""
    away = tmp_path / "away"
    (project / "build/dev").rename(away)
    (project / "build/dev").symlink_to(away)
    (away / CACHE).unlink()
    assert end(tool("build", cwd=project)) == built(old)
    refused(
        tool("build", "--qt-path", str(new), cwd=project),
        f"build/dev has Qt 6.8.3 in {old}, but --qt-path names Qt 6.10.1 in {new}; "
        f"{LEAVE_OUT}move that folder away for Qt 6.10.1",
    )


# Another Qt that CMake takes: the folder is as before.


def changed(old: Path, new: Path) -> str:
    """Return the beginning of the message."""
    return (
        f"CMake has taken Qt 6.10.1 in {new} for build/dev, "
        f"which has Qt 6.8.3 in {old}; "
    )


@pytest.mark.scenario("build", "Project that asks for more")
def test_a_project_that_asks_for_more(
    *,
    tool: Tool,
    programs_home: Path,
    project: Path,
    old: Path,
    new: Path,
) -> None:
    record = record_of(project)
    cache = (project / "build/dev" / CACHE).read_bytes()
    env = {PREFIXES: str(new)}
    write_project(project, NEWER)
    for _ in range(2):
        result = tool("build", cwd=project, env=env)
        assert end(result) == (
            1,
            f"devflow4qt: {changed(old, new)}let the project take Qt 6.8.3 again, "
            f"or {anew(f'--qt-path {new}')}",
        )
        assert len(cmake_lines(result.err)) == 1  # nothing is built
        assert (project / "build/dev" / CACHE).read_bytes() == cache
        assert record_of(project) == record
    write_project(project, CORE)
    assert end(tool("build", cwd=project, env=env)) == built(old)
    assert steps(project) == [str(old / PACKAGE)]
    write_project(project, NEWER)
    run_as_user(command_of(result), project, programs_home)
    assert steps(project) == [str(new / PACKAGE)]


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("version", ["6.9 ", ""])
def test_the_cache_is_put_back(
    *,
    fails: bool,
    version: str,
    tool: Tool,
    programs: dict[str, Program],
    found_project: Path,
    old: Path,
    new: Path,
) -> None:
    """Also when CMake takes only a module of another Qt, and when it fails then."""
    folder = found_project / "build/dev"
    cache = (folder / CACHE).read_bytes()
    module = f"find_package(Qt6Gui {version}REQUIRED)\n"
    search = CORE.replace("Qt6 REQUIRED", f"Qt6 {version}REQUIRED") + module
    write_project(found_project, search + BROKEN * fails)
    env = {PREFIXES: str(new)}
    result = tool("build", "-DDEMO=a b", cwd=found_project, env=env)
    taken = f"Qt 6.10.1 in {new}"
    if not version:
        taken = f"Qt 6.8.3 in {old} and {taken}"
    assert end(result) == (
        1,
        f"devflow4qt: CMake has taken {taken} for build/dev, which has Qt 6.8.3 in "
        f"{old}; the -D of this run were not kept; let the project take Qt 6.8.3 "
        f"again, or {anew(f"--qt-path {new} '-DDEMO=a b'")}",
    )
    assert (folder / CACHE).read_bytes() == cache
    # Without the tool too: the cache is newer than what CMake has generated for the
    # other Qt, so building begins with configuring.
    write_project(found_project, CORE)
    building = [str(programs["cmake"].path), "--build", "build/dev"]
    subprocess.run(building, cwd=found_project, check=True, capture_output=True)
    assert steps(found_project) == [str(old / PACKAGE)]
    assert str(new) not in (folder / "build.ninja").read_text(encoding="utf-8")


def test_a_named_qt_that_the_project_no_longer_takes(
    *,
    tool: Tool,
    programs_home: Path,
    project: Path,
    old: Path,
    new: Path,
) -> None:
    """The commands name the other one in the place of the name that does not fit."""
    write_project(project, NEWER)
    env = {PREFIXES: str(new)}
    prefixes = f"-D{PREFIXES}=/other;{old}"
    for options in (
        [f"--qt-path={old}", "-DDEMO=ON"],
        [f"-DQt6_DIR={old / PACKAGE}", prefixes],
    ):
        result = tool("build", *options, cwd=project, env=env)
        kept = f"'{prefixes}'" if prefixes in options else "-DDEMO=ON"
        assert end(result) == (
            1,
            f"devflow4qt: {changed(old, new)}the -D of this run were not kept; "
            f"let the project take Qt 6.8.3 again, "
            f"or {anew(f'--qt-path {new} {kept}')}",
        )
    run_as_user(command_of(result), project, programs_home)
    assert packages(project) == {new / "lib/cmake"}


@pytest.mark.parametrize(
    "options", [[], ["-DQt6_DIR={qt}/lib/cmake/Qt6"], ["--qt-path={qt}"]]
)
def test_a_preset_whose_qt_the_project_no_longer_takes(
    *,
    options: list[str],
    tool: Tool,
    programs_home: Path,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """With `--qt-path` it would name two, so the preset has to be changed first.

    That alone would be refused, because the folder keeps its Qt. The command leaves out
    an option that names a Qt, and then the preset counts again.
    """
    project = write_project(tmp_path / "demo", CORE)
    variables = {"Qt6_DIR": str(old / PACKAGE)}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    assert tool("build", cwd=project).status == 0
    write_project(project, NEWER)
    given = [option.format(qt=old) for option in options]
    lost = "the -D of this run were not kept; " if "-D" in "".join(given) else ""
    line = "rm -rf build/dev && devflow4qt build"
    for _ in range(2):
        result = tool("build", *given, cwd=project, env={PREFIXES: str(new)})
        assert end(result) == (
            1,
            f"devflow4qt: {changed(old, new)}{lost}let the project take Qt 6.8.3 "
            "again, or name Qt 6.10.1 in the preset 'dev' and build anew, "
            f"{removes()}: {line}",
        )
    variables = {"Qt6_DIR": str(new / PACKAGE)}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    run_as_user(line, project, programs_home)
    assert packages(project) == {new / "lib/cmake"}


@pytest.mark.parametrize("option", ["-DQt6_DIR=", "-DQt6_DIR=NOTFOUND"])
def test_a_qt_of_a_preset_that_an_option_takes_back(
    *,
    option: str,
    tool: Tool,
    programs_home: Path,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """The commands keep this option, so `--qt-path` is the only name beside it."""
    project = write_project(tmp_path / "demo", CORE)
    variables = {"Qt6_DIR": str(old / PACKAGE)}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    assert tool("build", cwd=project).status == 0
    write_project(project, NEWER)
    env = {PREFIXES: str(new)}
    result = tool("build", option, cwd=project, env=env)
    assert end(result) == (
        1,
        f"devflow4qt: {changed(old, new)}the -D of this run were not kept; let the "
        f"project take Qt 6.8.3 again, or {anew(f'--qt-path {new} {option}')}",
    )
    run_as_user(command_of(result), project, programs_home, env)
    assert packages(project) == {new / "lib/cmake"}


def test_a_preset_with_folders_and_a_qt_that_the_project_no_longer_takes(
    tool: Tool, programs_home: Path, old: Path, new: Path, tmp_path: Path
) -> None:
    """Beside `CMAKE_PREFIX_PATH`, `--qt-path` helps."""
    project = write_project(tmp_path / "demo", CORE)
    write_presets(project, {"name": "dev", "cacheVariables": {PREFIXES: str(old)}})
    assert tool("build", cwd=project).status == 0
    write_project(project, NEWER)
    env = {PREFIXES: str(new)}
    result = tool("build", cwd=project, env=env)
    assert end(result) == (
        1,
        f"devflow4qt: {changed(old, new)}let the project take Qt 6.8.3 again, "
        f"or {anew(f'--qt-path {new}')}",
    )
    run_as_user(command_of(result), project, programs_home, env)
    assert packages(project) == {new / "lib/cmake"}


@pytest.mark.parametrize("cache", ["there", "gone"])
def test_a_stop_while_cmake_configures(
    *,
    cache: str,
    start: Callable[..., subprocess.Popen[bytes]],
    tool: Tool,
    project: Path,
    old: Path,
    new: Path,
) -> None:
    file = project / "build/dev" / CACHE
    record = record_of(project)
    before = file.read_bytes()
    if cache == "gone":
        file.unlink()
    # CMake writes the cache at the end of configuring, and then it generates. So that
    # the test can wait for this moment, the project does both.
    wait = f"""
file(WRITE ${{CMAKE_BINARY_DIR}}/{CACHE} "Qt6_DIR:PATH={new / PACKAGE}\\n")
message(NOTICE "waiting")
execute_process(COMMAND sleep 60)
"""
    write_project(project, CORE + wait)
    process = start("build", "-DX=1", cwd=project, stderr=subprocess.PIPE)
    assert process.stderr
    assert b"waiting\n" in iter(process.stderr.readline, b"")
    process.terminate()
    assert process.stderr.read().endswith(b"devflow4qt: stopped by SIGTERM\n")
    assert process.wait(timeout=30) == 1
    if cache == "gone":  # so nothing else would know the option
        assert not file.exists()
        record = replace(record, defines=("X=1",))
    else:
        assert file.read_bytes() == before
    assert record_of(project) == record
    write_project(project, CORE)
    result = tool("build", cwd=project, env={PREFIXES: str(new)})
    assert end(result) == built(old)
    assert ("X" in read_cache(project / "build/dev")) is (cache == "gone")
    assert steps(project) == [str(old / PACKAGE)]


def test_an_error_of_the_tool_while_it_checks(tool: Tool, project: Path) -> None:
    """Nobody has seen then which Qt CMake has taken."""
    cache = (project / "build/dev" / CACHE).read_bytes()
    reply = "${CMAKE_BINARY_DIR}/.cmake/api/v1/reply"
    no_reply = f"file(REMOVE_RECURSE {reply})\nfile(TOUCH {reply})\n"
    write_project(project, CORE + no_reply)
    result = tool("build", "-DDEMO=ON", cwd=project)
    assert result.status == 1
    assert "no reply of the file API" in result.last
    assert (project / "build/dev" / CACHE).read_bytes() == cache


@pytest.mark.parametrize("cache", ["there", "gone"])
def test_an_ordinary_failure_keeps_the_options(
    cache: str, tool: Tool, project: Path, old: Path
) -> None:
    """As with plain CMake: it has taken no other Qt, so nothing is put back."""
    if cache == "gone":
        (project / "build/dev" / CACHE).unlink()
    write_project(project, BROKEN + CORE)
    options = ["--qt-path", str(old), "-DDEMO=ON"]
    result = tool("build", *options, cwd=project)
    assert end(result) == (
        1,
        "devflow4qt: configuring build/dev with CMake failed; "
        "correct what is reported above and run the command again",
    )
    write_project(project, CORE)
    assert end(tool("build", cwd=project)) == built(old)
    assert read_cache(project / "build/dev")["DEMO"] == "ON"


# A Qt that is gone.


@pytest.mark.scenario("build", "Qt that is gone")
def test_a_qt_that_is_gone(
    *,
    tool: Tool,
    programs_home: Path,
    project: Path,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    old.rename(tmp_path / "away")
    env = {PREFIXES: str(new)}
    for _ in range(2):
        result = tool("build", cwd=project, env=env)
        assert end(result) == (
            1,
            f"devflow4qt: CMake has taken Qt 6.10.1 in {new} for build/dev, whose "
            f"Qt 6.8.3 in {old} is gone; put that Qt back, or "
            f"{anew(f'--qt-path {new}')}",
        )
        assert len(cmake_lines(result.err)) == 1
    refused(
        tool("build", "--qt-path", str(new), cwd=project, env=env),
        f"build/dev has Qt 6.8.3 in {old}, which is gone, but --qt-path names "
        f"Qt 6.10.1 in {new}; {anew(f'--qt-path {new}')}",
    )
    (tmp_path / "away").rename(old)
    assert end(tool("build", cwd=project, env=env)) == built(old)
    assert steps(project) == [str(old / PACKAGE)]
    old.rename(tmp_path / "away")
    run_as_user(command_of(result), project, programs_home)
    assert steps(project) == [str(new / PACKAGE)]


def test_a_qt_that_is_gone_without_a_record(
    tool: Tool, programs: dict[str, Program], old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    made = plain_cmake(programs, project, "-G", "Ninja", env={PREFIXES: str(old)})
    assert made.returncode == 0
    old.rename(tmp_path / "away")
    cache = (project / "build/dev" / CACHE).read_bytes()
    for _ in range(2):
        result = tool("build", cwd=project, env={PREFIXES: str(new)})
        assert end(result) == (
            1,
            f"devflow4qt: CMake has taken Qt 6.10.1 in {new} for build/dev, whose "
            f"Qt in {old} is gone; put that Qt back, or {anew(f'--qt-path {new}')}",
        )
        assert (project / "build/dev" / CACHE).read_bytes() == cache
        assert read_record(project / "build/dev") is None


def test_two_qts_in_a_folder_of_plain_cmake(
    tool: Tool, programs: dict[str, Program], old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", EITHER)
    env = {"Qt6_ROOT": str(old), "QT_ROOT": str(new)}
    assert plain_cmake(programs, project, "-G", "Ninja", env=env).returncode == 0
    before = snapshot(project)
    refused(
        tool("build", cwd=project),
        f"build/dev has Qt 6.8.3 in {old}, but its CMakeCache.txt names Qt 6.10.1 "
        f"in {new}; {anew(f'--qt-path {new}')}",
    )
    assert snapshot(project) == before


# A folder without a Qt, and a project that does without the one of its folder.


@pytest.mark.parametrize(
    "option", ["--qt-path={qt}", "-DQt6_ROOT={qt}", "-DCMAKE_PREFIX_PATH={qt}", ""]
)
def test_a_folder_without_qt_can_get_one(
    option: str, tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    assert end(tool("build", cwd=project)) == (0, BUILT)
    write_project(project, EITHER)
    given = [option.format(qt=old)] if option else []
    env = {PREFIXES: str(new if option else old)}
    assert end(tool("build", *given, cwd=project, env=env)) == built(old)
    assert packages(project) == {old / "lib/cmake"}
    assert record_of(project) == Record(
        project,
        accepted=True,
        qt=Qt(old / PACKAGE, "6.8.3"),
        qt_path=str(old) if "path" in option else "",
    )
    # From now on it keeps this one.
    assert tool("build", "--qt-path", str(new), cwd=project).status == 2


def test_a_folder_without_qt_that_gets_another_one(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    assert end(tool("build", cwd=project)) == (0, BUILT)
    cache = (project / "build/dev" / CACHE).read_bytes()
    record = record_of(project)
    write_project(project, NEWER)
    options = ["--qt-path", str(old), "-DDEMO=ON"]
    for _ in range(2):
        result = tool("build", *options, cwd=project, env={PREFIXES: str(new)})
        assert end(result) == (
            1,
            f"devflow4qt: the project did not accept Qt 6.8.3 in {old} (named by "
            f"--qt-path): CMake has taken Qt 6.10.1 in {new} for build/dev; the -D of "
            "this run were not kept; name one that it accepts, or none",
        )
        assert (project / "build/dev" / CACHE).read_bytes() == cache
        assert record_of(project) == record
    assert end(tool("build", "--qt-path", str(new), cwd=project)) == built(
        new, "6.10.1"
    )


def test_plain_cmake_has_given_a_qt_to_a_folder_without_one(
    tool: Tool, programs: dict[str, Program], old: Path, new: Path, tmp_path: Path
) -> None:
    """The files that it has made are there too, so the folder has this Qt now."""
    project = write_project(tmp_path / "demo", STEP)
    assert end(tool("build", cwd=project)) == (0, BUILT)
    write_project(project, CORE)
    assert plain_cmake(programs, project, env={PREFIXES: str(new)}).returncode == 0
    refused(
        tool("build", "--qt-path", str(old), cwd=project),
        f"build/dev has Qt 6.10.1 in {new}, but --qt-path names Qt 6.8.3 in {old}; "
        f"{LEAVE_OUT}{anew(f'--qt-path {old}', '6.8.3')}",
    )
    assert end(tool("build", cwd=project)) == built(new, "6.10.1")


def test_a_preset_for_another_computer_gives_no_qt(
    tool: Tool, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    variables = {"Qt6_DIR": "/nowhere/lib/cmake/Qt6"}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    assert tool("build", cwd=project).status == 0
    assert record_of(project).qt is None
    write_project(project, CORE)
    for name, status in ((old, 0), (fake_qt(tmp_path / "new", "6.10.1"), 0)):
        # The preset has no Qt here, so the caller names one only for the first run.
        result = tool("build", cwd=project, env={PREFIXES: str(name)})
        assert result.status == status
        assert result.last.endswith(f" with Qt 6.8.3 in {old}")


@pytest.mark.parametrize("name", ["Qt6_DIR", PREFIXES])
def test_a_preset_that_names_a_qt_for_a_project_without_one(
    name: str, tool: Tool, old: Path, tmp_path: Path
) -> None:
    """Only a direct name of the preset has to go too: CMake has to take that one."""
    project = write_project(tmp_path / "demo", WITH_GUI + STEP)
    value = str(old / PACKAGE) if name == "Qt6_DIR" else str(old)
    write_presets(project, {"name": "dev", "cacheVariables": {name: value}})
    options = [f"--qt-path={old}"]
    assert tool("build", *options, cwd=project).status == 0
    result = tool("build", *options, "-DWITH_GUI=OFF", cwd=project)
    assert result.status == 1
    more = " and take it out of the preset 'dev'" if name == "Qt6_DIR" else ""
    assert result.last.endswith(f"; leave out --qt-path{more} to build without Qt 6")


def test_a_project_that_does_without_qt(
    tool: Tool, old: Path, new: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", WITH_GUI + STEP)
    assert end(tool("build", f"--qt-path={old}", cwd=project)) == built(old)
    record = record_of(project)
    assert end(tool("build", "-DWITH_GUI=OFF", cwd=project)) == (0, BUILT)
    assert record_of(project) == record
    assert tool("build", f"--qt-path={new}", cwd=project).status == 2
    env = {PREFIXES: str(new)}
    result = tool("build", "-DWITH_GUI=ON", cwd=project, env=env)
    assert end(result) == built(old)
    assert steps(project) == [str(old / PACKAGE)]


@pytest.mark.scenario("build", "Named Qt that is not needed any more")
def test_a_named_qt_that_the_project_does_without(
    tool: Tool, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", WITH_GUI + STEP)
    options = [f"--qt-path={old}"]
    assert end(tool("build", *options, cwd=project)) == built(old)
    result = tool("build", *options, "-DWITH_GUI=OFF", cwd=project)
    assert end(result) == (
        1,
        f"devflow4qt: the project did not accept Qt 6.8.3 in {old} (named by "
        "--qt-path): CMake has configured build/dev without Qt 6; the -D of this run "
        "were not kept; leave out --qt-path to build without Qt 6",
    )
    assert read_cache(project / "build/dev")["WITH_GUI"] == "ON"
    assert end(tool("build", "-DWITH_GUI=OFF", cwd=project)) == (0, BUILT)


# A cache that is gone, or that does not lead to the Qt of the folder.


@pytest.mark.parametrize("named", [False, True])
def test_no_cache_but_a_record(
    *,
    named: bool,
    tool: Tool,
    programs: dict[str, Program],
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", EITHER)
    link = tmp_path / "link"
    link.symlink_to(old)
    options, env = ([f"--qt-path={link}"], {}) if named else ([], {PREFIXES: str(old)})
    assert tool("build", *options, cwd=project, env=env).status == 0
    record = record_of(project)
    (project / "build/dev" / CACHE).unlink()
    result = tool("build", "--verbose", cwd=project, env={PREFIXES: str(new)})
    folder = link if named else old
    assert end(result) == built(folder)
    assert cmake_lines(result.err)[0] == (
        f"env Qt6_ROOT={folder} QT_ROOT={folder} {configure_line(programs, NEW)}"
    )
    assert record_of(project) == record
    assert steps(project) == [str(folder / PACKAGE)]


def test_no_cache_and_another_name(tool: Tool, old: Path, tmp_path: Path) -> None:
    """The record keeps the path that `--qt-path` has had."""
    link = tmp_path / "link"
    link.symlink_to(old)
    project = write_project(tmp_path / "demo", CORE)
    assert tool("build", f"--qt-path={link}", cwd=project).status == 0
    record = record_of(project)
    (project / "build/dev" / CACHE).unlink()
    result = tool("build", f"-DQt6_DIR={old / PACKAGE}", cwd=project)
    assert result.status == 0
    assert record_of(project) == record
    assert record.qt_path == str(link)


def test_no_cache_and_another_qt(
    tool: Tool, found_project: Path, old: Path, new: Path
) -> None:
    file = found_project / "build/dev" / CACHE
    file.unlink()
    record = record_of(found_project)
    write_project(found_project, NEWER)
    env = {PREFIXES: str(new)}
    for _ in range(2):
        result = tool("build", cwd=found_project, env=env)
        assert result.status == 1
        assert result.last.startswith(f"devflow4qt: {changed(old, new)}")
        assert not file.exists()
        assert record_of(found_project) == record
    write_project(found_project, CORE)
    assert end(tool("build", cwd=found_project, env=env)) == built(old)


def test_the_qt_of_the_folder_after_a_failure(
    tool: Tool, found_project: Path, old: Path, new: Path
) -> None:
    """The cache that the failure has made does not lead to it."""
    (found_project / "build/dev" / CACHE).unlink()
    write_project(found_project, BROKEN + CORE)
    assert tool("build", "-DDEMO=ON", cwd=found_project).status == 1
    write_project(found_project, CORE)
    result = tool("build", cwd=found_project, env={PREFIXES: str(new)})
    assert end(result) == built(old)
    assert steps(found_project) == [str(old / PACKAGE)]
    assert read_cache(found_project / "build/dev")["DEMO"] == "ON"


@pytest.mark.parametrize("cache", ["there", "gone"])
@pytest.mark.parametrize("search", [CORE, EITHER], ids=["Qt6", "QT NAMES"])
@pytest.mark.parametrize("who", ["nobody", "--qt-path", "-DQt6_ROOT"])
def test_a_project_that_asks_for_a_qt_that_is_not_there(
    *,
    who: str,
    search: str,
    cache: str,
    tool: Tool,
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """CMake forgets the Qt of the folder then, but the folder does not."""
    project = write_project(tmp_path / "demo", search)
    assert end(tool("build", cwd=project, env={PREFIXES: str(old)})) == built(old)
    file = project / "build/dev" / CACHE
    before = file.read_bytes()
    if cache == "gone":
        file.unlink()
    record = record_of(project)
    asks = search.replace("(Qt6 ", "(Qt6 6.9 ").replace("(QT ", "(QT 6.9 ")
    write_project(project, asks)
    wanted = "CMake has found no Qt 6.9 or newer for build/dev"
    options, status = [], 3
    if who != "nobody":
        options, status = [f"{who}={old}"], 1
        wanted = (
            f"the project did not accept Qt 6.8.3 in {old} (named by {who}): {wanted}"
        )
    lost = "the -D of this run were not kept; "
    once = lost if who == "-DQt6_ROOT" else ""
    for more, said in (([], once), ([], once), (["-DDEMO=ON"], lost)):
        result = tool("build", *options, *more, cwd=project)
        helps = (
            "install Qt 6.9 or newer and build anew with its folder in the place of "
            f"FOLDER, {removes()}: rm -rf build/dev && "
            f"{' '.join(['devflow4qt build', *more])} --qt-path FOLDER"
        )
        assert end(result) == (status, f"devflow4qt: {wanted}; {said}{helps}")
        assert file.read_bytes() == before if cache == "there" else not file.exists()
        assert record_of(project) == record
    write_project(project, search)
    assert end(tool("build", cwd=project, env={PREFIXES: str(new)})) == built(old)
    assert steps(project) == [str(old / PACKAGE)]
    assert packages(project) == {old / "lib/cmake"}


def test_a_folder_without_qt_keeps_the_options_when_none_is_found(
    tool: Tool, old: Path, tmp_path: Path
) -> None:
    """There is no Qt to lose, so it is an ordinary failure."""
    project = write_project(tmp_path / "demo", STEP)
    assert end(tool("build", cwd=project)) == (0, BUILT)
    write_project(project, CORE)
    assert end(tool("build", "-DDEMO=ON", cwd=project)) == (
        3,
        "devflow4qt: CMake has found no Qt 6 for build/dev; "
        "install Qt 6 and name its folder with --qt-path",
    )
    assert end(tool("build", cwd=project, env={PREFIXES: str(old)})) == built(old)
    assert read_cache(project / "build/dev")["DEMO"] == "ON"


def test_plain_cmake_has_not_found_the_qt_of_the_folder(
    tool: Tool, programs: dict[str, Program], old: Path, new: Path, tmp_path: Path
) -> None:
    """Its cache leads nowhere, and the caller has another one now."""
    project = write_project(tmp_path / "demo", EITHER)
    assert end(tool("build", cwd=project, env={PREFIXES: str(old)})) == built(old)
    write_project(project, EITHER.replace("(QT ", "(QT 6.9 "))
    assert plain_cmake(programs, project).returncode == 1
    assert read_cache(project / "build/dev")["QT_DIR"] == "QT_DIR-NOTFOUND"
    write_project(project, EITHER)
    result = tool("build", cwd=project, env={PREFIXES: str(new)})
    assert end(result) == built(old)
    assert packages(project) == {old / "lib/cmake"}


@pytest.mark.parametrize(
    ("before", "after"),
    [("old", "demo"), ("demo", "old")],
    ids=["its name sorts after", "its name sorts first"],
)
def test_the_qt_of_a_record_of_another_project_does_not_count(
    *,
    before: str,
    after: str,
    tool: Tool,
    programs: dict[str, Program],
    old: Path,
    new: Path,
    tmp_path: Path,
) -> None:
    """Plain CMake has configured the folder of a moved project anew, with another Qt."""
    first = write_project(tmp_path / before, CORE)
    assert end(tool("build", f"--qt-path={old}", cwd=first)) == built(old)
    project = first.rename(tmp_path / after)
    options = ("--fresh", "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Debug")
    env = {PREFIXES: str(new)}
    plain = plain_cmake(programs, project, *options, env=env)
    assert plain.returncode == 0, plain.stderr
    result = tool("build", cwd=project)
    assert end(result) == built(new, "6.10.1")

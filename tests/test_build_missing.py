"""Why configuring failed: no compiler, or no Qt 6 that fits.

A project without a compiler looks for one only in `PATH`, and the test gives it an empty
one.
"""

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import CACHE, read_cache
from devflow4qt.programs import Program
from devflow4qt.record import read_record
from tests.support import (
    BROKEN,
    BUILT,
    ISOLATED,
    KIT,
    PREFIXES,
    STEP,
    Result,
    cmake_lines,
    end,
    fake_qt,
    notices,
    plain_cmake,
    removes,
    run_as_user,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

CORE: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"
GUI: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core Gui)\n{STEP}"
EITHER: Final = f"""{ISOLATED}\
find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
find_package(Qt${{QT_VERSION_MAJOR}} REQUIRED COMPONENTS Core)
{STEP}"""
NEWER: Final = f"{ISOLATED}find_package(Qt6 6.9 REQUIRED COMPONENTS Core)\n{STEP}"
# CMake writes the events of a search into a log that is gone, as if it wrote none.
NO_EVENTS: Final = (
    'file(REMOVE "${CMAKE_BINARY_DIR}/CMakeFiles/CMakeConfigureLog.yaml")\n'
)

OFFERED: Final = (
    "build with a Qt of ~/Qt by one of the commands above, the newest first"
)
OFFERED_ANEW: Final = (
    "build anew with a Qt of ~/Qt by one of the commands above, the newest first, "
    f"{removes()}"
)
OR_NONE: Final = "name one that it accepts, or none"
FAILED: Final = (
    "devflow4qt: configuring build/dev with CMake failed; "
    "correct what is reported above and run the command again"
)


def no_qt(helps: str, wanted: str = "Qt 6", folder: str = "build/dev") -> str:
    """Return the last line of a run for which CMake has found no Qt."""
    return f"devflow4qt: CMake has found no {wanted} for {folder}; {helps}"


def install(wanted: str = "Qt 6") -> str:
    return f"install {wanted} and name its folder with --qt-path"


def no_compiler(languages: str, package: str, folder: str = "build/dev") -> str:
    """Return the last line of a run for which CMake has found no compiler."""
    return (
        f"devflow4qt: CMake has found no {languages} compiler for {folder}; "
        f"install one, on Ubuntu with: sudo apt install {package}"
    )


def not_accepted(qt: Path, by: str, wanted: str = "Qt 6") -> str:
    """Return the message for a named Qt when CMake has found none."""
    return (
        f"devflow4qt: the project did not accept Qt 6.8.3 in {qt} (named by {by}): "
        f"CMake has found no {wanted} for build/dev"
    )


def offered(result: Result) -> list[str]:
    """Return the lines of an output that a user can paste as they are."""
    starts = ("devflow4qt build", "rm -rf ")
    return [line for line in result.err.splitlines() if line.startswith(starts)]


def command(qt: Path, more: str = "") -> str:
    return f"devflow4qt build --qt-path {qt}{more}"


def kit(home: Path, version: str, modules: tuple[str, ...] = ("Core",)) -> Path:
    """Write a stand-in for a Qt where the official installer puts it."""
    return fake_qt(home / f"Qt/{version}/{KIT}", version, modules)


def project_without_compiler(folder: Path, languages: str, more: str = "") -> Path:
    head = f"cmake_minimum_required(VERSION 3.21)\n{ISOLATED}{more}"
    text = f"{head}project(demo LANGUAGES {languages})\n{STEP}"
    return write_project(folder, files={"CMakeLists.txt": text})


@pytest.fixture
def path(tmp_path: Path) -> Path:
    """A folder for `PATH` without any program."""
    folder = tmp_path / "path"
    folder.mkdir()
    return folder


@pytest.fixture
def old(tmp_path: Path) -> Path:
    return fake_qt(tmp_path / "qt/6.8.3", "6.8.3", ("Core", "Gui"))


@pytest.fixture
def system(tmp_path: Path) -> Path:
    """The Qt of the system, without the module Gui; `CMAKE_PREFIX_PATH` names it."""
    return fake_qt(tmp_path / "system", "6.4.2")


# No Qt, or none that is new enough.


@pytest.mark.parametrize("body", [CORE, EITHER], ids=["Qt6", "QT NAMES"])
@pytest.mark.scenario("build", "No Qt found")
def test_no_qt_found(
    body: str, tool: Tool, home: Path, programs_home: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", body)
    older, newer = kit(home, "6.8.3"), kit(home, "6.10.1")
    result = tool("build", "-DDEMO=ON", cwd=project)
    assert end(result) == (3, no_qt(OFFERED))
    assert "Could not find a package configuration file" in result.err
    lines = [command(newer, " -DDEMO=ON"), command(older, " -DDEMO=ON")]
    assert result.err.splitlines()[-3:-1] == lines
    assert offered(result) == lines
    run_as_user(lines[1], project, programs_home)
    cache = read_cache(project / "build/dev")
    assert cache["DEMO"] == "ON"
    assert cache["Qt6_DIR"] == str(older / "lib/cmake/Qt6")


@pytest.mark.scenario("build", "Qt too old")
@pytest.mark.parametrize("by", ["the caller", "-D"])
def test_a_qt_that_is_too_old(
    by: str, tool: Tool, home: Path, system: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", NEWER)
    kit(home, "6.8.3")
    newer = kit(home, "6.10.1")
    # The path can lead to other libraries too, so it is no name of a Qt alone.
    given = [f"-D{PREFIXES}={system}"] if by == "-D" else []
    env = {} if given else {PREFIXES: str(system)}
    result = tool("build", *given, cwd=project, env=env)
    assert end(result) == (3, no_qt(OFFERED, "Qt 6.9 or newer"))
    assert 'compatible\n  with requested version "6.9"' in result.err
    assert offered(result) == [command(newer, "".join(f" {it}" for it in given))]


@pytest.mark.parametrize(
    ("asked", "wanted", "fitting"),
    [
        ("6.8", "Qt 6.8 or newer", ["6.10.1", "6.8.3", "6.8.0"]),
        ("6.8.1", "Qt 6.8.1 or newer", ["6.10.1", "6.8.3"]),
        ("6.5...6.8", "Qt in the range 6.5...6.8", ["6.8.0", "6.5.0"]),
        ("6.5...6.8.3", "Qt in the range 6.5...6.8.3", ["6.8.3", "6.8.0", "6.5.0"]),
        ("6.5...<6.8", "Qt in the range 6.5...<6.8", ["6.5.0"]),
        ("6.8.0 EXACT", "Qt 6.8.0 exactly", ["6.8.0"]),
        ("5.15", "Qt 6", ["6.10.1", "6.8.3", "6.8.0", "6.5.0", "6.4.2"]),
        ("6", "Qt 6", ["6.10.1", "6.8.3", "6.8.0", "6.5.0", "6.4.2"]),
    ],
)
def test_the_versions_that_a_search_accepts(
    *,
    asked: str,
    wanted: str,
    fitting: list[str],
    tool: Tool,
    home: Path,
    tmp_path: Path,
) -> None:
    body = f"{ISOLATED}find_package(Qt6 {asked} REQUIRED)\n"
    project = write_project(tmp_path / "demo", body)
    kits = {
        version: kit(home, version)
        for version in ("6.4.2", "6.5.0", "6.8.0", "6.8.3", "6.10.1")
    }
    result = tool("build", cwd=project)
    assert end(result) == (3, no_qt(OFFERED, wanted))
    assert offered(result) == [command(kits[version]) for version in fitting]


@pytest.mark.scenario("build", "No Qt anywhere")
def test_no_qt_anywhere(tool: Tool, home: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", CORE)
    result = tool("build", cwd=project)
    assert end(result) == (3, no_qt(install()))
    assert offered(result) == []
    assert not (home / "Qt").exists()


def test_no_qt_that_is_new_enough(tool: Tool, home: Path, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", NEWER)
    kit(home, "6.8.3")
    result = tool("build", cwd=project)
    wanted = "Qt 6.9 or newer"
    assert end(result) == (3, no_qt(install(wanted), wanted))
    assert offered(result) == []


def test_a_folder_of_a_preset_that_must_not_be_removed(
    tool: Tool, home: Path, tmp_path: Path
) -> None:
    """A new folder needs no removal, wherever it is."""
    project = write_project(tmp_path / "demo", CORE)
    write_presets(project, {"name": "dev", "binaryDir": str(tmp_path / "out")})
    qt = kit(home, "6.8.3")
    result = tool("build", cwd=project)
    assert end(result) == (3, no_qt(OFFERED, folder=str(tmp_path / "out")))
    assert offered(result) == [command(qt)]


@pytest.mark.parametrize(
    "first",
    [GUI, BROKEN],
    ids=["a Qt without a module", "no search"],
)
def test_a_new_folder_after_a_failed_run(
    first: str, tool: Tool, home: Path, system: Path, tmp_path: Path
) -> None:
    """It is still new, whatever its cache holds, and keeps the `-D` of that run."""
    project = write_project(tmp_path / "demo", first)
    env = {PREFIXES: str(system)}
    assert tool("build", "-DDEMO=ON", cwd=project, env=env).status == 1
    newer = kit(home, "6.10.1")
    write_project(project, NEWER)
    result = tool("build", cwd=project, env=env)
    assert result.status == 3
    assert offered(result) == [command(newer, " -DDEMO=ON")]


# No compiler.


@pytest.mark.parametrize("preset", ["dev", "asan"])
@pytest.mark.scenario("build", "No compiler")
def test_no_compiler(preset: str, tool: Tool, path: Path, tmp_path: Path) -> None:
    project = project_without_compiler(tmp_path / "demo", "CXX")
    options = ["--preset", preset]
    result = tool("build", *options, cwd=project, env={"PATH": str(path)})
    assert end(result) == (3, no_compiler("C++", "g++", f"build/{preset}"))
    assert "No CMAKE_CXX_COMPILER could be found." in result.err
    assert "CC=" not in cmake_lines(result.err)[0]


def test_no_cxx_compiler_beside_gcc(tool: Tool, path: Path, tmp_path: Path) -> None:
    """`asan` takes GCC only as a pair, so no name of it hides what is missing."""
    gcc = shutil.which("gcc")
    if gcc is None:
        pytest.skip("this computer has no gcc")
    (path / "gcc").symlink_to(gcc)
    project = project_without_compiler(tmp_path / "demo", "CXX")
    env = {"PATH": str(path)}
    result = tool("build", "--preset", "asan", cwd=project, env=env)
    assert end(result) == (3, no_compiler("C++", "g++", "build/asan"))
    assert "CC=" not in cmake_lines(result.err)[0]


@pytest.mark.parametrize(
    ("languages", "missing", "package"),
    [("C", "C", "gcc"), ("C CXX", "C and C++", "g++")],
)
def test_the_compilers_that_are_missing(
    *,
    languages: str,
    missing: str,
    package: str,
    tool: Tool,
    path: Path,
    tmp_path: Path,
) -> None:
    project = project_without_compiler(tmp_path / "demo", languages)
    result = tool("build", cwd=project, env={"PATH": str(path)})
    assert end(result) == (3, no_compiler(missing, package))


@pytest.mark.parametrize("given", ["option", "variable"])
def test_a_compiler_that_is_named_and_not_there(
    given: str, tool: Tool, path: Path, tmp_path: Path
) -> None:
    """CMake names it itself; nothing says that the computer has no compiler."""
    project = project_without_compiler(tmp_path / "demo", "CXX")
    options = ["-DCMAKE_CXX_COMPILER=/nowhere/g++"] if given == "option" else []
    env = {"PATH": str(path)} | ({"CXX": "nowhere"} if given == "variable" else {})
    result = tool("build", *options, cwd=project, env=env)
    assert end(result) == (1, FAILED)


# Every other failure.


@pytest.mark.parametrize("others", [True, False])
@pytest.mark.parametrize(
    "body",
    [
        GUI,
        # As qt_standard_project_setup(REQUIRES) does it with an older Qt.
        f'{CORE}message(SEND_ERROR "Project required a Qt of 6.9")\n',
    ],
    ids=["a module", "a newer Qt later"],
)
@pytest.mark.scenario("build", "Module of Qt")
def test_a_qt_that_was_found(
    *, body: str, others: bool, tool: Tool, home: Path, system: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", body)
    notice = f"build/dev has Qt 6.4.2 in {system}"
    if others:
        older, newer = kit(home, "6.8.3"), kit(home, "6.10.1")
        notice += (
            f", and ~/Qt also has Qt 6.10.1 in {newer}, Qt 6.8.3 in {older}; "
            "--qt-path names one of them for a new build folder"
        )
    result = tool("build", cwd=project, env={PREFIXES: str(system)})
    assert end(result) == (1, FAILED)
    assert "CMake Error" in result.err
    assert notices(result.err) == [notice]


def test_the_qt_in_home_is_not_another_one(
    tool: Tool, home: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", GUI)
    qt = kit(home, "6.8.3")
    result = tool("build", "--qt-path", str(qt), cwd=project)
    assert end(result) == (1, FAILED)
    assert notices(result.err) == [f"build/dev has Qt 6.8.3 in {qt}"]


@pytest.mark.parametrize(
    "body",
    [
        "find_package(Qt6 QUIET)\nfind_package(Other REQUIRED)\n",
        "find_package(Qt6 QUIET)\nmessage(FATAL_ERROR stop)\n",
        # A search for Qt that is not the last one says nothing.
        "find_package(Qt6 QUIET)\nfind_package(Qt6Core QUIET)\n"
        "message(FATAL_ERROR stop)\n",
    ],
    ids=["a library", "an own check", "a module by its own name"],
)
@pytest.mark.scenario("build", "Other library")
def test_another_library_is_missing(
    body: str, tool: Tool, home: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", ISOLATED + body)
    kit(home, "6.8.3")
    result = tool("build", cwd=project)
    assert end(result) == (1, FAILED)
    assert "CMake Error" in result.err
    assert (notices(result.err), offered(result)) == ([], [])


@pytest.mark.parametrize("first", ["tool", "plain CMake"])
@pytest.mark.scenario("build", "Other failure after a missing Qt")
def test_another_failure_after_a_missing_qt(
    first: str, tool: Tool, programs: dict[str, Program], home: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    kit(home, "6.8.3")
    if first == "tool":
        assert tool("build", cwd=project).status == 3
    else:
        assert plain_cmake(programs, project, "-G", "Ninja").returncode == 1
    write_project(project, BROKEN + CORE)
    result = tool("build", cwd=project)
    assert end(result) == (1, FAILED)
    assert (notices(result.err), offered(result)) == ([], [])


@pytest.mark.parametrize("missing", ["Qt", "compiler"])
def test_an_older_cmake_ends_with_1(
    missing: str, tool: Tool, home: Path, path: Path, tmp_path: Path
) -> None:
    """A log without events, as CMake before 4.1 leaves it."""
    env = {}
    if missing == "Qt":
        body = f"{ISOLATED}{NO_EVENTS}find_package(Qt6 REQUIRED)\n"
        project = write_project(tmp_path / "demo", body)
        kit(home, "6.8.3")
    else:
        more = f"project(before LANGUAGES NONE)\n{NO_EVENTS}"
        project = project_without_compiler(tmp_path / "demo", "CXX", more)
        env = {"PATH": str(path)}
    result = tool("build", cwd=project, env=env)
    assert end(result) == (1, FAILED)
    assert (notices(result.err), offered(result)) == ([], [])


@pytest.mark.parametrize("body", [BROKEN + CORE, CORE], ids=["command", "nothing"])
def test_before_the_search(
    body: str, tool: Tool, old: Path, path: Path, tmp_path: Path
) -> None:
    """`--qt-path` and a failure that has nothing to do with a search for Qt."""
    project = write_project(tmp_path / "demo", BROKEN + body)
    result = tool("build", "--qt-path", str(old), cwd=project)
    assert end(result) == (1, FAILED)
    assert notices(result.err) == []
    other = project_without_compiler(tmp_path / "other", "CXX")
    env = {"PATH": str(path)}
    result = tool("build", "--qt-path", str(old), cwd=other, env=env)
    assert end(result) == (3, no_compiler("C++", "g++"))


# The same failure again.


@pytest.mark.parametrize("first", ["tool", "plain CMake"])
@pytest.mark.parametrize("missing", ["Qt", "QT NAMES", "newer Qt", "compiler"])
def test_the_same_failure_twice(
    *,
    missing: str,
    first: str,
    tool: Tool,
    programs: dict[str, Program],
    system: Path,
    path: Path,
    tmp_path: Path,
) -> None:
    env = {}
    if missing == "compiler":
        project = project_without_compiler(tmp_path / "demo", "C CXX")
        env = {"PATH": str(path)}
        last = no_compiler("C and C++", "g++")
    elif missing == "newer Qt":
        project = write_project(tmp_path / "demo", NEWER)
        env = {PREFIXES: str(system)}
        last = no_qt(install("Qt 6.9 or newer"), "Qt 6.9 or newer")
    else:
        body = CORE if missing == "Qt" else EITHER
        project = write_project(tmp_path / "demo", body)
        last = no_qt(install())
    if first == "plain CMake":
        ninja = f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}"
        plain = plain_cmake(programs, project, "-G", "Ninja", ninja, env=env)
        assert plain.returncode == 1
    for _ in range(2):
        assert end(tool("build", cwd=project, env=env)) == (3, last)


def test_only_what_was_not_found_is_removed(
    tool: Tool,
    programs: dict[str, Program],
    system: Path,
    old: Path,
    tmp_path: Path,
) -> None:
    """A Qt that plain CMake has found stays, and so does one that this run names."""
    project = write_project(tmp_path / "demo", GUI)
    env = {PREFIXES: str(system)}
    assert plain_cmake(programs, project, "-G", "Ninja", env=env).returncode == 1
    result = tool("build", cwd=project, env=env)
    assert end(result) == (1, FAILED)
    assert " -U" not in cmake_lines(result.err)[0]
    other = write_project(tmp_path / "other", CORE)
    assert plain_cmake(programs, other, "-G", "Ninja").returncode == 1
    folder = old / "lib/cmake/Qt6"
    result = tool("build", f"-DQt6_DIR={folder}", cwd=other)
    assert result.status == 0
    assert " -U" not in cmake_lines(result.err)[0]


def test_a_project_that_needs_a_qt_later(tool: Tool, tmp_path: Path) -> None:
    """The folder was built without a Qt, so its cache already says that there is none."""
    body = f"{ISOLATED}find_package(Qt6 QUIET)\n{STEP}"
    project = write_project(tmp_path / "demo", body)
    assert tool("build", cwd=project).status == 0
    assert read_cache(project / "build/dev")["Qt6_DIR"] == "Qt6_DIR-NOTFOUND"
    result = tool("build", cwd=project)
    assert end(result) == (0, BUILT)
    assert " -B build/dev -UQt6_DIR " in cmake_lines(result.err)[0]
    write_project(project, CORE)
    for _ in range(2):
        assert end(tool("build", cwd=project)) == (3, no_qt(install()))


def test_a_variable_that_a_preset_leaves_empty(tool: Tool, tmp_path: Path) -> None:
    """The preset sets it in every run, so CMake has nothing to forget."""
    body = f"{ISOLATED}find_package(Qt6 QUIET)\n{STEP}"
    project = write_project(tmp_path / "demo", body)
    write_presets(project, {"name": "dev", "cacheVariables": {"Qt6_DIR": ""}})
    assert tool("build", cwd=project).status == 0
    write_project(project, CORE)
    for _ in range(2):
        result = tool("build", cwd=project)
        assert end(result) == (3, no_qt(install()))
        assert " -U" not in cmake_lines(result.err)[0]


def test_what_plain_cmake_has_not_found_is_removed(
    tool: Tool, programs: dict[str, Program], path: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", EITHER)
    assert plain_cmake(programs, project, "-G", "Ninja").returncode == 1
    result = tool("build", cwd=project)
    assert " -B build/dev -UQT_DIR " in cmake_lines(result.err)[0]
    other = project_without_compiler(tmp_path / "other", "C CXX")
    env = {"PATH": str(path)}
    ninja = f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}"
    assert plain_cmake(programs, other, "-G", "Ninja", ninja, env=env).returncode == 1
    result = tool("build", cwd=other, env=env)
    line = cmake_lines(result.err)[0]
    assert " -UCMAKE_C_COMPILER -UCMAKE_CXX_COMPILER " in line
    # The folder of a failed run of the tool is configured anew, with --fresh.
    third = write_project(tmp_path / "third", CORE)
    assert tool("build", cwd=third).status == 3
    result = tool("build", cwd=third)
    assert " -U" not in cmake_lines(result.err)[0]


def test_a_compiler_of_a_preset_is_not_removed(
    tool: Tool, programs: dict[str, Program], path: Path, tmp_path: Path
) -> None:
    """CMake would remove what the preset sets too, and look for a compiler itself."""
    compiler = shutil.which("g++")
    if compiler is None:
        pytest.skip("this computer has no g++")
    project = project_without_compiler(tmp_path / "demo", "CXX")
    env = {"PATH": str(path)}
    ninja = f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}"
    plain = plain_cmake(programs, project, "-G", "Ninja", ninja, env=env)
    assert plain.returncode == 1
    variables = {"CMAKE_CXX_COMPILER": compiler}
    write_presets(project, {"name": "dev", "cacheVariables": variables})
    result = tool("build", cwd=project)
    assert result.status == 0
    assert read_cache(project / "build/dev")["CMAKE_CXX_COMPILER"] == compiler


def test_no_compiler_beside_a_preset(
    tool: Tool, programs: dict[str, Program], path: Path, tmp_path: Path
) -> None:
    project = project_without_compiler(tmp_path / "demo", "CXX")
    write_presets(project, {"name": "dev"})
    env = {"PATH": str(path)}
    ninja = f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}"
    plain = plain_cmake(programs, project, "-G", "Ninja", ninja, env=env)
    assert plain.returncode == 1
    for _ in range(2):
        result = tool("build", cwd=project, env=env)
        assert end(result) == (3, no_compiler("C++", "g++"))


@pytest.mark.parametrize("first", ["tool", "plain CMake"])
def test_variables_with_names_of_qt_survive(
    first: str, tool: Tool, programs: dict[str, Program], old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    options = ["-DQt6Keychain_DIR=/custom", "-DQT_FEATURE_demo=ON"]
    if first == "tool":
        assert tool("build", *options, cwd=project).status == 3
    else:
        plain = plain_cmake(programs, project, "-G", "Ninja", *options)
        assert plain.returncode == 1
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    cache = read_cache(project / "build/dev")
    assert (cache["Qt6Keychain_DIR"], cache["QT_FEATURE_demo"]) == ("/custom", "ON")


@pytest.mark.scenario("build", "Again after a failure")
def test_again_after_a_failure(
    tool: Tool, system: Path, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", GUI)
    env = {PREFIXES: str(system)}
    assert end(tool("build", "-DDEMO=ON", cwd=project, env=env)) == (1, FAILED)
    result = tool("build", "--qt-path", str(old), cwd=project, env=env)
    assert end(result) == (
        0,
        f"devflow4qt: built build/dev (Debug) with Qt 6.8.3 in {old}",
    )
    cache = read_cache(project / "build/dev")
    assert cache["DEMO"] == "ON"
    assert [cache[name] for name in ("Qt6_DIR", "Qt6Core_DIR", "Qt6Gui_DIR")] == [
        str(old / "lib/cmake" / name) for name in ("Qt6", "Qt6Core", "Qt6Gui")
    ]


@pytest.mark.parametrize(
    "then", ["--qt-path", "-DCMAKE_PREFIX_PATH", "a preset with its folder"]
)
@pytest.mark.parametrize("given", ["--qt-path", "-DQt6_ROOT"])
@pytest.mark.scenario("build", "Again after a failure")
def test_a_retry_can_name_another_qt(
    *, given: str, then: str, tool: Tool, system: Path, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", GUI)
    name = f"--qt-path={system}" if given == "--qt-path" else f"{given}={system}"
    assert end(tool("build", name, cwd=project)) == (1, FAILED)
    options = [f"{then}={old}"]
    if then == "a preset with its folder":
        variables = {PREFIXES: str(old)}
        write_presets(project, {"name": "dev", "cacheVariables": variables})
        options = []
    result = tool("build", *options, cwd=project)
    assert result.status == 0
    assert result.last.endswith(f" with Qt 6.8.3 in {old}")


def test_a_retry_after_no_qt_and_no_compiler(
    tool: Tool, programs: dict[str, Program], old: Path, tmp_path: Path
) -> None:
    """After plain CMake has found no Qt, `--qt-path` builds in the first run."""
    project = write_project(tmp_path / "demo", GUI)
    assert plain_cmake(programs, project, "-G", "Ninja", "-DX=1").returncode == 1
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    assert read_cache(project / "build/dev")["X"] == "1"


# A Qt that is named, and CMake finds none.


@pytest.mark.parametrize(
    ("option", "by"),
    [
        ("--qt-path={qt}", "--qt-path"),
        ("-DQt6_DIR={qt}/lib/cmake/Qt6", "-DQt6_DIR"),
    ],
)
def test_a_named_qt_that_is_too_old_and_no_other(
    *,
    option: str,
    by: str,
    tool: Tool,
    home: Path,
    programs_home: Path,
    old: Path,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", NEWER)
    newer = kit(home, "6.10.1")
    result = tool("build", option.format(qt=old), "-DDEMO=ON", cwd=project)
    last = not_accepted(old, by, "Qt 6.9 or newer")
    assert end(result) == (1, f"{last}; {OFFERED}")
    assert offered(result) == [command(newer, " -DDEMO=ON")]
    # The refused name does not come back.
    record = read_record(project / "build/dev")
    assert record
    assert (record.qt_path, record.defines) == ("", ("DEMO=ON",))
    run_as_user(offered(result)[0], project, programs_home)
    assert read_cache(project / "build/dev")["Qt6_DIR"] == str(newer / "lib/cmake/Qt6")


@pytest.mark.parametrize("why", ["no Qt fits", "the preset names it"])
def test_a_named_qt_that_is_too_old_without_a_command(
    why: str, tool: Tool, home: Path, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", NEWER)
    options, by = [f"--qt-path={old}"], "--qt-path"
    if why == "the preset names it":
        kit(home, "6.10.1")
        variables = {"Qt6_ROOT": str(old)}
        write_presets(project, {"name": "dev", "cacheVariables": variables})
        options, by = [], "the preset 'dev'"
    result = tool("build", *options, cwd=project)
    last = not_accepted(old, by, "Qt 6.9 or newer")
    assert end(result) == (1, f"{last}; {OR_NONE}")
    assert offered(result) == []


def test_a_named_qt_in_a_project_with_an_old_policy(
    tool: Tool, home: Path, programs_home: Path, old: Path, tmp_path: Path
) -> None:
    """CMake ignores the name, so the reason is not the version."""
    head = "cmake_minimum_required(VERSION 3.10)\nproject(demo LANGUAGES NONE)\n"
    project = write_project(tmp_path / "demo", files={"CMakeLists.txt": head + CORE})
    kit(home, "6.10.1")
    result = tool("build", "--qt-path", str(old), cwd=project)
    given = f"--qt-path {old} -DCMAKE_POLICY_DEFAULT_CMP0074=NEW"
    assert end(result) == (
        1,
        f"{not_accepted(old, '--qt-path')}; {OR_NONE}; if cmake_minimum_required of "
        f"the project is below 3.12, run: devflow4qt build {given}",
    )
    run_as_user(f"devflow4qt build {given}", project, programs_home)
    assert read_cache(project / "build/dev")["Qt6_DIR"] == str(old / "lib/cmake/Qt6")


def test_a_named_qt_after_plain_cmake(
    tool: Tool, programs: dict[str, Program], old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", NEWER)
    assert plain_cmake(programs, project, "-G", "Ninja", "-DX=1").returncode == 1
    result = tool("build", "--qt-path", str(old), cwd=project)
    last = not_accepted(old, "--qt-path", "Qt 6.9 or newer")
    assert end(result) == (
        1,
        f"{last}; {OR_NONE}",
    )
    assert read_cache(project / "build/dev")["X"] == "1"


# A folder that is not new.


def build_then_ask_for_more(tool: Tool, project: Path, qt: Path) -> Result:
    """Build with a Qt that CMake finds, then let the project ask for 6.9."""
    env = {PREFIXES: str(qt)}
    write_project(project, CORE)
    assert tool("build", cwd=project, env=env).status == 0
    write_project(project, NEWER)
    return tool("build", cwd=project)


def test_a_folder_that_has_a_qt(
    tool: Tool, home: Path, programs_home: Path, system: Path, tmp_path: Path
) -> None:
    project = tmp_path / "demo"
    newer = kit(home, "6.10.1")
    result = build_then_ask_for_more(tool, project, system)
    wanted = "Qt 6.9 or newer"
    assert end(result) == (3, no_qt(OFFERED_ANEW, wanted))
    line = f"rm -rf build/dev && {command(newer)}"
    assert offered(result) == [line]
    run_as_user(line, project, programs_home)
    assert read_cache(project / "build/dev")["Qt6_DIR"] == str(newer / "lib/cmake/Qt6")


@pytest.mark.scenario("build", "No Qt anywhere")
def test_a_folder_that_has_a_qt_and_no_other_anywhere(
    tool: Tool, programs_home: Path, system: Path, tmp_path: Path
) -> None:
    """Its Qt would be refused beside the new one, so the folder has to go."""
    project = tmp_path / "demo"
    result = build_then_ask_for_more(tool, project, system)
    line = "rm -rf build/dev && devflow4qt build --qt-path FOLDER"
    helps = (
        "install Qt 6.9 or newer and build anew with its folder in the place of "
        f"FOLDER, {removes()}: {line}"
    )
    assert end(result) == (3, no_qt(helps, "Qt 6.9 or newer"))
    installed = fake_qt(tmp_path / "a new Qt", "6.10.1")
    line = line.replace("FOLDER", f"'{installed}'")
    run_as_user(line, project, programs_home)
    qt = read_cache(project / "build/dev")["Qt6_DIR"]
    assert qt == str(installed / "lib/cmake/Qt6")


@pytest.mark.parametrize(
    ("preset", "way"),
    [
        (True, "give the preset 'dev' another binaryDir"),
        (False, "move that folder away"),
    ],
)
def test_a_folder_that_has_a_qt_and_must_not_be_removed(
    preset: bool, way: str, tool: Tool, system: Path, tmp_path: Path
) -> None:
    project, out = tmp_path / "demo", tmp_path / "out"
    folder = str(out)
    if preset:
        write_presets(project, {"name": "dev", "binaryDir": folder})
    else:
        folder = "build/dev"
        out.mkdir()
        (project / "build").mkdir(parents=True)
        (project / folder).symlink_to(out)
    result = build_then_ask_for_more(tool, project, system)
    helps = f"install Qt 6.9 or newer, {way}, and name the Qt with --qt-path"
    assert end(result) == (3, no_qt(helps, "Qt 6.9 or newer", folder))


@pytest.mark.parametrize("cache", ["there", "gone"])
@pytest.mark.parametrize("in_project", [True, False])
def test_a_folder_with_a_qt_of_a_preset_that_is_too_old(
    *,
    cache: str,
    in_project: bool,
    tool: Tool,
    programs_home: Path,
    old: Path,
    tmp_path: Path,
) -> None:
    """Only another name in the preset would be refused: the folder keeps its Qt."""
    project = write_project(tmp_path / "demo", CORE)
    folder = "build/own" if in_project else str(tmp_path / "out")
    preset = {"name": "mine", "binaryDir": str(project / folder)}

    def name_in_preset(qt: Path) -> None:
        write_presets(project, {**preset, "environment": {"Qt6_ROOT": str(qt)}})

    name_in_preset(old)
    options = ["build", "--preset", "mine"]
    assert tool(*options, cwd=project).status == 0
    defines = "-DDEMO=ON"
    if cache == "gone":  # then the options of a failed run count again
        (project / folder / CACHE).unlink()
        write_project(project, BROKEN)
        assert tool(*options, "-DX=1", cwd=project).status == 1
        defines = "-DX=1 -DDEMO=ON"
    write_project(project, NEWER)
    line = f"rm -rf {folder} && devflow4qt build --preset mine {defines}"
    way = f"build anew, {removes(folder)}: {line}"
    if not in_project:
        way = "give the preset 'mine' another binaryDir"
    for _ in range(2):
        result = tool(*options, "-DDEMO=ON", cwd=project)
        assert end(result) == (
            1,
            f"devflow4qt: the project did not accept Qt 6.8.3 in {old} (named by the "
            f"preset 'mine'): CMake has found no Qt 6.9 or newer for {folder}; "
            "the -D of this run were not kept; name Qt 6.9 or newer in the preset "
            f"'mine' and {way}",
        )
    if in_project:
        newer = fake_qt(tmp_path / "qt/6.10.1", "6.10.1")
        name_in_preset(newer)
        run_as_user(line, project, programs_home)
        values = read_cache(project / folder)
        qt = str(newer / "lib/cmake/Qt6")
        assert (values["Qt6_DIR"], values["DEMO"]) == (qt, "ON")


def test_a_folder_of_plain_cmake_that_has_a_qt(
    tool: Tool,
    programs: dict[str, Program],
    home: Path,
    system: Path,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    env = {PREFIXES: str(system)}
    assert plain_cmake(programs, project, "-G", "Ninja", env=env).returncode == 0
    newer = kit(home, "6.10.1")
    write_project(project, NEWER)
    result = tool("build", cwd=project)
    assert result.status == 3
    assert offered(result) == [f"rm -rf build/dev && {command(newer)}"]


def test_a_folder_with_a_qt_that_must_not_be_removed(
    tool: Tool, home: Path, system: Path, tmp_path: Path
) -> None:
    project = tmp_path / "demo"
    out = tmp_path / "out"
    write_presets(project, {"name": "dev", "binaryDir": str(out)})
    newer = kit(home, "6.10.1")
    result = build_then_ask_for_more(tool, project, system)
    wanted = "Qt 6.9 or newer"
    helps = f"a new build folder gets one with --qt-path: {newer}"
    assert end(result) == (3, no_qt(helps, wanted, str(out)))
    assert offered(result) == []


def test_a_folder_without_a_qt_gets_one(
    tool: Tool, home: Path, programs_home: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    assert tool("build", cwd=project).status == 0
    write_project(project, CORE)
    qt = kit(home, "6.8.3")
    result = tool("build", cwd=project)
    assert end(result) == (3, no_qt(OFFERED))
    assert offered(result) == [command(qt)]
    run_as_user(offered(result)[0], project, programs_home)
    assert read_cache(project / "build/dev")["Qt6_DIR"] == str(qt / "lib/cmake/Qt6")


def test_a_named_qt_for_a_folder_that_has_it(
    tool: Tool, home: Path, old: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", CORE)
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    newer = kit(home, "6.10.1")
    write_project(project, NEWER)
    result = tool("build", "--qt-path", str(old), cwd=project)
    last = not_accepted(old, "--qt-path", "Qt 6.9 or newer")
    assert end(result) == (1, f"{last}; {OFFERED_ANEW}")
    assert offered(result) == [f"rm -rf build/dev && {command(newer)}"]
    assert (project / "build/dev/built").exists()
    record = read_record(project / "build/dev")
    assert record
    assert record.accepted


def test_a_named_qt_that_is_not_found_in_a_folder_that_has_it(
    tool: Tool, home: Path, old: Path, tmp_path: Path
) -> None:
    """Its version is not the reason, so no other Qt is offered."""
    project = write_project(tmp_path / "demo", CORE)
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    kit(home, "6.10.1")
    hidden = "unset(Qt6_DIR CACHE)\nset(CMAKE_FIND_USE_PACKAGE_ROOT_PATH FALSE)\n"
    write_project(project, hidden + CORE)
    result = tool("build", "--qt-path", str(old), cwd=project)
    assert end(result) == (1, f"{not_accepted(old, '--qt-path')}; {OR_NONE}")
    assert offered(result) == []

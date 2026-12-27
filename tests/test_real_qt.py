"""`build` and `test` with two real Qts, where a stand-in would not show the behavior.

`DEVFLOW4QT_TEST_QT` names their folders, the older one first. Without it these tests
are skipped; `DEVFLOW4QT_NEEDS_QT=1` makes them fail instead.
"""

import os
import platform
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Final, NamedTuple, NoReturn

import pytest

from devflow4qt.cmake import read_cache
from devflow4qt.programs import Program
from devflow4qt.qt import is_module
from tests.support import (
    BROKEN,
    KIT,
    PREFIXES,
    Result,
    built,
    contents,
    ctest_lines,
    end,
    notices,
    packages,
    plain_cmake,
    removes,
    run_as_user,
    write_project,
)

pytestmark = pytest.mark.qt

type Tool = Callable[..., Result]

QTS: Final = "DEVFLOW4QT_TEST_QT"
NEEDS_QTS: Final = "DEVFLOW4QT_NEEDS_QT"
SYSTEM: Final = Path("/usr")
# Where a Qt has its packages: of the official installer, of Ubuntu, of others.
PACKAGES: Final = (
    "lib/cmake",
    f"lib/{platform.machine()}-linux-gnu/cmake",
    "lib64/cmake",
)

# A static library, a QML module that uses it, a test with Qt Test and one with Qt
# Quick Test; {requires} is the only minimum version of Qt that it names.
LIBRARY: Final = """\
find_package(Qt6 REQUIRED COMPONENTS Qml QuickTest Test)
qt_standard_project_setup(REQUIRES {requires})
enable_testing()

add_library(core STATIC core.cpp)
target_include_directories(core PUBLIC ${{CMAKE_CURRENT_SOURCE_DIR}})
target_link_libraries(core PUBLIC Qt6::Core)

qt_add_qml_module(ui URI Demo VERSION 1.0 OUTPUT_DIRECTORY Demo
    SOURCES number.h QML_FILES Answer.qml)
target_link_libraries(ui PRIVATE core)

add_executable(tst_core tst_core.cpp)
target_link_libraries(tst_core PRIVATE core Qt6::Test)
add_test(NAME core COMMAND tst_core)

add_executable(tst_quick tst_quick.cpp)
target_link_libraries(tst_quick PRIVATE Qt6::QuickTest)
add_test(NAME quick COMMAND tst_quick
    -import ${{CMAKE_BINARY_DIR}} -input ${{CMAKE_SOURCE_DIR}}/tst_answer.qml)
"""
LIBRARY_FILES: Final = {
    "core.h": "int twice(int value);\n",
    "core.cpp": '#include "core.h"\n\nint twice(int value) { return 2 * value; }\n',
    "number.h": """\
#pragma once

#include <QObject>
#include <qqmlregistration.h>

#include "core.h"

class Number : public QObject
{
    Q_OBJECT
    QML_ELEMENT
public slots:
    int doubled(int value) const { return twice(value); }
};
""",
    "Answer.qml": """\
import QtQml
import Demo

QtObject {
    property Number number: Number {}
    property int value: number.doubled(21)
}
""",
    "tst_core.cpp": """\
#include <QTest>

#include "core.h"

class CoreTest : public QObject
{
    Q_OBJECT
private slots:
    void doubles() { QCOMPARE(twice(21), 42); }
};

QTEST_GUILESS_MAIN(CoreTest)
#include "tst_core.moc"
""",
    "tst_quick.cpp": """\
#include <QtQuickTest>

QUICK_TEST_MAIN(demo)
""",
    "tst_answer.qml": """\
import QtTest
import Demo

TestCase {
    name: "Answer"

    Answer { id: answer }

    function test_value() { compare(answer.value, 42) }
}
""",
}

# A program that says nothing about the run path.
PROGRAM: Final = """\
find_package(Qt6 REQUIRED COMPONENTS Core)
add_executable(app main.cpp)
target_link_libraries(app PRIVATE Qt6::Core)
install(TARGETS app)
"""
PROGRAM_FILES: Final = {
    "main.cpp": "#include <QString>\n\nint main() { return qVersion() == nullptr; }\n"
}

MOC: Final = """\
set(CMAKE_AUTOMOC ON)
add_executable(app main.cpp)
target_link_libraries(app PRIVATE Qt6::Core)
"""
MOC_SOURCE: Final = """\
#include <QObject>

class Thing : public QObject
{
    Q_OBJECT
};

int main()
{
    Thing thing;
    return thing.isWidgetType();
}

#include "main.moc"
"""

# A test that shows a window, and one that counts on from its argument.
WINDOW: Final = """\
find_package(Qt6 REQUIRED COMPONENTS Widgets)
enable_testing()
add_executable(window window.cpp)
target_link_libraries(window PRIVATE Qt6::Widgets)
add_test(NAME window COMMAND window)
"""
WINDOW_SOURCE: Final = """\
#include <QApplication>
#include <QTimer>
#include <QWidget>

int main(int argc, char *argv[])
{
    QApplication app(argc, argv);
    QWidget window;
    window.show();
    QTimer::singleShot(0, &app, &QCoreApplication::quit);
    return app.exec();
}
"""
COUNTS: Final = """\
find_package(Qt6 REQUIRED COMPONENTS Core)
enable_testing()
add_executable(count count.cpp)
target_link_libraries(count PRIVATE Qt6::Core)
add_test(NAME small COMMAND count 1)
add_test(NAME large COMMAND count 2147483647)
"""
COUNTS_SOURCE: Final = """\
#include <QCoreApplication>
#include <QDebug>

int main(int argc, char *argv[])
{
    QCoreApplication app(argc, argv);
    int number = app.arguments().at(1).toInt();
    number = number + 1;
    qInfo() << "the next number is" << number;
}
"""

# Programs that `devflow4qt run` starts: one without a window, and one with.
ARGUMENTS: Final = """\
find_package(Qt6 REQUIRED COMPONENTS Core)
add_executable(app app.cpp)
target_link_libraries(app PRIVATE Qt6::Core)
"""
ARGUMENTS_SOURCE: Final = """\
#include <QCoreApplication>
#include <QStringList>
#include <cstdio>

int main(int argc, char *argv[])
{
    QCoreApplication app(argc, argv);
    const QString words = app.arguments().mid(1).join(u'|');
    std::printf("Qt %s: %s\\n", qVersion(), qPrintable(words));
}
"""
SHOWS: Final = """\
find_package(Qt6 REQUIRED COMPONENTS Widgets)
add_executable(app app.cpp)
target_link_libraries(app PRIVATE Qt6::Widgets)
"""
SHOWS_SOURCE: Final = """\
#include <QApplication>
#include <QTimer>
#include <QWidget>
#include <cstdio>

int main(int argc, char *argv[])
{
    QApplication app(argc, argv);
    QWidget window;
    window.show();
    QTimer::singleShot(0, &app, [&] {
        const int visible = window.isVisible();
        std::printf("%s %d\\n", qPrintable(app.platformName()), visible);
        app.quit();
    });
    return app.exec();
}
"""


class RealQt(NamedTuple):
    """A Qt of this computer, as its own files tell it.

    The tests read it themselves, so that a fault of the tool cannot hide in them.
    """

    folder: Path
    packages: Path
    version: str


class Pair(NamedTuple):
    """The two Qts of `DEVFLOW4QT_TEST_QT`."""

    old: RealQt
    new: RealQt


def read_qt(folder: Path) -> RealQt | None:
    """Return the Qt 6 below a folder; None without one."""
    for below in PACKAGES:
        file = folder / below / "Qt6/Qt6ConfigVersionImpl.cmake"
        if file.is_file():
            text = file.read_text(encoding="utf-8")
            if found := re.search(r'set\(PACKAGE_VERSION "(6\.[0-9.]+)"\)', text):
                return RealQt(folder, folder / below, found[1])
    return None


def _without(reason: str) -> NoReturn:
    """Skip a test for which a Qt is missing, or fail when the Qts have to be there."""
    if os.environ.get(NEEDS_QTS) == "1":
        pytest.fail(reason, pytrace=False)
    pytest.skip(reason)


@pytest.fixture(scope="module")
def qts() -> Pair:
    value = os.environ.get(QTS, "")
    how = f"set {QTS}=OLDER:NEWER to the folders of two Qt 6, such as /usr:~/Qt/…"
    if not value:
        _without(f"needs two real Qts; {how}")
    found = [qt for folder in value.split(":") if (qt := read_qt(Path(folder)))]
    numbers = [tuple(map(int, qt.version.split("."))) for qt in found]
    if len(value.split(":")) != 2 or len(found) != 2 or numbers[0] >= numbers[1]:
        pytest.fail(f"{QTS}={value} is wrong; {how}", pytrace=False)
    return Pair(*found)


@pytest.fixture
def system_qt() -> RealQt:
    """The Qt in `/usr`."""
    return read_qt(SYSTEM) or _without(f"there is no Qt 6 in {SYSTEM}")


@pytest.fixture(autouse=True)
def one_job(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Let each build compile one file at a time: the tests run at the same time."""
    monkeypatch.setenv("CMAKE_BUILD_PARALLEL_LEVEL", "1")


def as_system(qt: RealQt) -> dict[str, str]:
    """Return the variables with which CMake finds a Qt as that of the system."""
    return {} if qt.folder == SYSTEM else {PREFIXES: str(qt.folder)}


def assert_built(result: Result, project: Path, qt: RealQt) -> None:
    """Check that a run has built `dev` with all packages of this Qt, and no others."""
    assert end(result) == built(qt.folder, qt.version), result.err
    assert {path.resolve() for path in packages(project)} == {qt.packages.resolve()}


def write_library(folder: Path, qts: Pair) -> Path:
    requires = ".".join(qts.old.version.split(".")[:2])
    body = LIBRARY.format(requires=requires)
    return write_project(folder, body, languages="CXX", files=LIBRARY_FILES)


def assert_tests_pass(programs: dict[str, Program], project: Path) -> None:
    """Run the two tests that were built."""
    ctest = programs["cmake"].path.parent / "ctest"
    result = subprocess.run(
        [ctest, "--test-dir", "build/dev", "--output-on-failure"],
        cwd=project,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "100% tests passed out of 2" in result.stdout


def outside_of_build(project: Path) -> dict[str, bytes]:
    return {
        name: content
        for name, content in contents(project).items()
        if Path(name).parts[0] != "build"
    }


@pytest.mark.scenario("build", "Library with a QML module")
def test_a_library_with_a_qml_module(
    tool: Tool, programs: dict[str, Program], qts: Pair, tmp_path: Path
) -> None:
    project = write_library(tmp_path / "demo", qts)
    before = outside_of_build(project)
    result = tool("build", "--qt-path", str(qts.new.folder), cwd=project)
    assert_built(result, project, qts.new)
    assert_tests_pass(programs, project)
    assert outside_of_build(project) == before


@pytest.mark.scenario("build", "Qt of the system by name")
def test_the_system_qt_by_name(
    *,
    tool: Tool,
    programs: dict[str, Program],
    qts: Pair,
    system_qt: RealQt,
    tmp_path: Path,
) -> None:
    project = write_library(tmp_path / "demo", qts)
    result = tool("build", "--qt-path", str(SYSTEM), cwd=project)
    assert_built(result, project, system_qt)
    assert_tests_pass(programs, project)


@pytest.mark.scenario("build", "Installed program")
def test_an_installed_program(
    tool: Tool, programs: dict[str, Program], qts: Pair, tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "demo", PROGRAM, languages="CXX", files=PROGRAM_FILES
    )
    result = tool("build", "--qt-path", str(qts.new.folder), cwd=project)
    assert_built(result, project, qts.new)
    installed = tmp_path / "installed"
    subprocess.run(
        [programs["cmake"].path, "--install", "build/dev", "--prefix", installed],
        cwd=project,
        capture_output=True,
        check=True,
    )
    dynamic = subprocess.run(
        ["readelf", "-d", installed / "bin/app"],
        env={**os.environ, "LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    run_paths = re.findall(r"\((?:RUNPATH|RPATH)\).*\[(.*)\]", dynamic)
    assert run_paths == [f"{qts.new.folder}/lib"]


@pytest.mark.scenario("build", "Project for Qt 5 and 6")
def test_a_project_for_qt_5_and_6(tool: Tool, qts: Pair, tmp_path: Path) -> None:
    body = """\
find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
find_package(Qt${QT_VERSION_MAJOR} REQUIRED COMPONENTS Core Test)
message(NOTICE "found ${QT_VERSION} ${Qt6Core_VERSION} ${Qt6Test_VERSION}")
"""
    project = write_project(tmp_path / "demo", body, languages="CXX")
    options = ["--qt-path", str(qts.new.folder)]
    result = tool("build", *options, cwd=project, env=as_system(qts.old))
    assert_built(result, project, qts.new)
    version = qts.new.version
    assert f"found {version} {version} {version}" in result.err.splitlines()


@pytest.mark.scenario("build", "Again after a failure")
def test_again_after_a_failure(tool: Tool, qts: Pair, tmp_path: Path) -> None:
    body = "find_package(Qt6 REQUIRED COMPONENTS Core Test)\n"
    project = write_project(tmp_path / "demo", body, languages="CXX")
    # The first Qt as one that has not all modules, whatever is installed.
    hidden = f"-DCMAKE_IGNORE_PATH={qts.old.packages}/Qt6Test"
    env = as_system(qts.old)
    result = tool("build", "-DDEMO=ON", hidden, cwd=project, env=env)
    assert end(result) == (
        1,
        "devflow4qt: configuring build/dev with CMake failed; "
        "correct what is reported above and run the command again",
    )
    assert read_cache(project / "build/dev")["Qt6Test_DIR"] == "Qt6Test_DIR-NOTFOUND"
    result = tool("build", "--qt-path", str(qts.new.folder), cwd=project, env=env)
    assert_built(result, project, qts.new)
    assert read_cache(project / "build/dev")["DEMO"] == "ON"


@pytest.mark.scenario("build", "Qt of the system")
def test_the_qt_of_the_system(
    tool: Tool, programs_home: Path, home: Path, qts: Pair, tmp_path: Path
) -> None:
    body = "find_package(Qt6 REQUIRED COMPONENTS Core)\n"
    project = write_project(tmp_path / "demo", body, languages="CXX")
    kit = home / "Qt" / qts.new.version / KIT
    kit.parent.mkdir(parents=True)
    kit.symlink_to(qts.new.folder)
    env = as_system(qts.old)
    result = tool("build", cwd=project, env=env)
    assert_built(result, project, qts.old)
    command = f"rm -rf build/dev && devflow4qt build --qt-path {kit}"
    assert notices(result.err) == [
        f"CMake has taken Qt {qts.old.version} in {qts.old.folder} for build/dev, "
        f"and ~/Qt also has Qt {qts.new.version} in {kit}; "
        f"to build with Qt {qts.new.version}, run this line, {removes()}: {command}"
    ]
    run_as_user(command, project, programs_home, env)
    # The folder keeps the Qt that it has now.
    named = qts.new._replace(folder=kit)
    assert_built(tool("build", cwd=project, env=env), project, named)


# CMake looks for the tools of Qt, such as `moc`, on its own. It takes those
# of a newer Qt too, to which the variables of the caller lead, and then the compiler
# refuses what `moc` has written.


def write_moc_project(
    folder: Path, components: str = "Core", minimum: str = "3.21"
) -> Path:
    head = f"cmake_minimum_required(VERSION {minimum})\nproject(demo LANGUAGES CXX)\n"
    search = f"find_package(Qt6 REQUIRED COMPONENTS {components})\n"
    files = {"CMakeLists.txt": f"{head}{search}{MOC}", "main.cpp": MOC_SOURCE}
    return write_project(folder, files=files)


def test_the_tools_of_a_direct_name(tool: Tool, qts: Pair, tmp_path: Path) -> None:
    project = write_moc_project(tmp_path / "demo")
    given = f"-DQt6_DIR={qts.old.packages}/Qt6"
    result = tool("build", given, cwd=project, env=as_system(qts.new))
    assert_built(result, project, qts.old)


def test_the_tools_of_a_module_that_is_added_later(
    tool: Tool, qts: Pair, tmp_path: Path
) -> None:
    project = write_moc_project(tmp_path / "demo")
    env = {PREFIXES: str(qts.old.folder)}
    assert_built(tool("build", cwd=project, env=env), project, qts.old)
    write_moc_project(project, "Core Qml")
    result = tool("build", cwd=project, env=as_system(qts.new))
    assert_built(result, project, qts.old)


def test_the_tools_after_a_failed_run_of_plain_cmake(
    tool: Tool, programs: dict[str, Program], qts: Pair, tmp_path: Path
) -> None:
    project = write_moc_project(tmp_path / "demo")
    listfile = project / "CMakeLists.txt"
    text = listfile.read_text("utf-8")
    listfile.write_text(text + BROKEN, "utf-8")
    env = {PREFIXES: str(qts.new.folder)}
    assert plain_cmake(programs, project, "-G", "Ninja", env=env).returncode == 1
    assert {path.resolve() for path in packages(project)} == {qts.new.packages}
    listfile.write_text(text, "utf-8")
    result = tool("build", "--qt-path", str(qts.old.folder), cwd=project, env=env)
    assert_built(result, project, qts.old)


def test_the_tools_in_an_old_project(
    tool: Tool, programs_home: Path, qts: Pair, tmp_path: Path
) -> None:
    project = write_moc_project(tmp_path / "demo", minimum="3.10")
    env = as_system(qts.new)
    result = tool("build", "--qt-path", str(qts.old.folder), cwd=project, env=env)
    assert result.status == 1
    command = result.last.partition("below 3.12, run: ")[2]
    run_as_user(command, project, programs_home, env)
    assert_built(tool("build", cwd=project, env=env), project, qts.old)


def test_the_packages_with_the_name_of_tools(qts: Pair) -> None:
    """Three of them are libraries, which the tool knows by name."""
    for qt in qts:
        texts = {
            folder.name: (folder / f"{folder.name}Targets.cmake").read_text("utf-8")
            for folder in qt.packages.glob("Qt6*Tools")
        }
        assert "Qt6CoreTools" in texts
        modules = {
            name
            for name in texts
            if is_module(qt.packages / name / f"{name}Config.cmake")
        }
        assert modules == {
            name for name, text in texts.items() if "add_library(" in text
        }


# Tests of the project, run by `devflow4qt test`.


@pytest.mark.scenario("test", "Computer without a display")
def test_a_window_without_a_display(tool: Tool, qts: Pair, tmp_path: Path) -> None:
    """The same command without the variable of the tool shows that it is needed."""
    project = write_project(
        tmp_path / "demo", WINDOW, languages="CXX", files={"window.cpp": WINDOW_SOURCE}
    )
    env = {"DISPLAY": "", "WAYLAND_DISPLAY": ""}
    result = tool("test", "--qt-path", str(qts.new.folder), cwd=project, env=env)
    in_dev = f"in build/dev (Debug) with Qt {qts.new.version} in {qts.new.folder}"
    assert end(result) == (0, f"devflow4qt: 1 test passed {in_dev}"), result.out
    (line,) = ctest_lines(result.err)
    variable = "env QT_QPA_PLATFORM=offscreen "
    assert line.startswith(variable)
    without = subprocess.run(
        ["sh", "-c", line.removeprefix(variable)],
        cwd=project,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert without.returncode != 0
    assert "no Qt platform plugin could be initialized" in without.stdout


def test_an_overflow_in_a_program_with_qt(
    tool: Tool, qts: Pair, tmp_path: Path
) -> None:
    """The same program without the overflow passes: Qt itself has no finding there."""
    project = write_project(
        tmp_path / "demo", COUNTS, languages="CXX", files={"count.cpp": COUNTS_SOURCE}
    )
    qt = str(qts.new.folder)
    result = tool("test", "--preset", "asan", "--qt-path", qt, cwd=project)
    assert end(result) == (
        1,
        "devflow4qt: 1 test failed, 1 passed in build/asan (Debug) with Qt "
        f"{qts.new.version} in {qt}; correct it and run it again: "
        f"devflow4qt test --preset asan --qt-path {qt} large",
    )
    finding = r"/count\.cpp:8:\d+: runtime error: signed integer overflow"
    assert re.search(finding, result.out)


# Programs of the project, started by `devflow4qt run`.


def test_a_program_with_qt_is_started(alone: Tool, qts: Pair, tmp_path: Path) -> None:
    files = {"app.cpp": ARGUMENTS_SOURCE}
    project = write_project(tmp_path / "demo", ARGUMENTS, languages="CXX", files=files)
    qt = str(qts.new.folder)
    result = alone("run", "--qt-path", qt, "--", "one", "two words", cwd=project)
    assert end(result) == (0, "build/dev/app one 'two words'"), result.err
    assert result.out == f"Qt {qts.new.version}: one|two words\n"
    assert built(qts.new.folder, qts.new.version)[1] in result.err.splitlines()


def test_a_program_with_a_window_is_started(
    alone: Tool, qts: Pair, tmp_path: Path
) -> None:
    """The platform for a computer without a display is that of the caller."""
    files = {"app.cpp": SHOWS_SOURCE}
    project = write_project(tmp_path / "demo", SHOWS, languages="CXX", files=files)
    env = {"DISPLAY": "", "WAYLAND_DISPLAY": "", "QT_QPA_PLATFORM": "offscreen"}
    qt = str(qts.new.folder)
    result = alone("run", "--qt-path", qt, cwd=project, env=env)
    assert end(result) == (0, "build/dev/app"), result.err
    assert result.out == "offscreen 1\n"

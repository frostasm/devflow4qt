"""The command `test`: it builds a project and runs its tests, started as a user does it."""

import subprocess
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import ctest
from devflow4qt.process import Command
from devflow4qt.programs import Program
from tests.processes import wait_until
from tests.support import (
    BROKEN,
    NEW,
    NOTED_TESTS,
    Result,
    cmake_lines,
    configure_line,
    ctest_lines,
    end,
    lock,
    not_as_root,
    notices,
    paste,
    plain_cmake,
    ran,
    snapshot,
    write_presets,
    write_project,
    write_pyproject,
)

type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

# With a display the tool sets no platform of Qt, so the printed commands are the same on
# every computer.
WITH_DISPLAY: Final = {"DISPLAY": ":0"}
WITHOUT_DISPLAY: Final = {"DISPLAY": "", "WAYLAND_DISPLAY": ""}
IN_DEV: Final = "in build/dev (Debug) without Qt 6"
TWO: Final = f"{NOTED_TESTS}noted_test(io)\nnoted_test(net)\n"
TWO_PASSED: Final = f"devflow4qt: 2 tests passed {IN_DEV}"
REPORT: Final = "Testing/Temporary/devflow4qt.xml"
LAST_LOG: Final = "Testing/Temporary/LastTest.log"

# A program that checks a function of the project. It fails when the answer is not 42.
CHECKED: Final = """\
enable_testing()
add_executable(check check.c answer.c)
add_test(NAME answer COMMAND check)
"""
CHECK: Final = """\
#include <stdio.h>
int answer(void);
int main(void) { puts("checking"); return answer() != 42; }
"""


def answers(number: int | str) -> dict[str, str]:
    """Return the sources of `CHECKED` for a function with this answer."""
    return {
        "check.c": CHECK,
        "answer.c": f"int answer(void) {{ return {number}; }}\n",
    }


def ctest_line(programs: Mapping[str, Program], options: str) -> str:
    """Return the line that runs CTest with these options."""
    return f"{programs['cmake'].path.with_name('ctest')} {options}"


# The commands of a run.


def test_the_commands_of_a_new_folder(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", TWO)
    result = tool("test", cwd=project, env=WITH_DISPLAY)
    assert end(result) == (0, TWO_PASSED)
    cmake = programs["cmake"].path
    assert [*cmake_lines(result.err), *ctest_lines(result.err)] == [
        configure_line(programs, f"{NEW} --log-level=NOTICE"),
        f"{cmake} --build build/dev -- --quiet",
        ctest_line(
            programs,
            "--test-dir build/dev -C Debug --output-on-failure "
            f"--output-junit {REPORT}",
        ),
    ]
    assert ran(project / "build/dev") == ["io", "net"]
    assert (project / "build/dev" / REPORT).is_file()


def test_the_options_of_ctest(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", TWO)
    options = ("--verbose", "-j", "3", "-L", "a b", "-L", "c", "io")
    result = tool("test", *options, "--dry-run", cwd=project, env=WITH_DISPLAY)
    assert result.status == 0
    assert ctest_lines(result.out) == [
        ctest_line(
            programs,
            f"--test-dir build/dev -C Debug -V --output-junit {REPORT} -j 3 "
            r"-R '^(io)$' -L '^(a\ b|c)$'",
        )
    ]


def test_the_printed_commands_do_the_same(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", TWO)
    result = tool("test", "net", cwd=project)
    assert end(result) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    folder = project / "build/dev"
    assert ran(folder) == ["net"]
    folder.rename(tmp_path / "first")
    paste([*cmake_lines(result.err), *ctest_lines(result.err)], project)
    assert ran(folder) == ["net"]


def test_a_folder_that_only_plain_cmake_has_configured(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """It has no build type, and so CTest gets none."""
    project = write_project(tmp_path / "demo", TWO)
    assert plain_cmake(programs, project, "-G", "Ninja").returncode == 0
    result = tool("test", cwd=project, env=WITH_DISPLAY)
    assert end(result) == (
        0,
        "devflow4qt: 2 tests passed in build/dev (no build type) without Qt 6",
    )
    assert ctest_lines(result.err) == [
        ctest_line(
            programs,
            f"--test-dir build/dev --output-on-failure --output-junit {REPORT}",
        )
    ]


def test_details_of_a_run(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", TWO)
    result = tool("test", "--verbose", cwd=project)
    assert result.status == 0
    assert "detail: testing build/dev with CTest ended with status 0 " in result.err


# The scenarios of a run.


@pytest.mark.scenario("test", "Tests after a change")
def test_tests_after_a_change(tool: Tool, tmp_path: Path) -> None:
    project = tmp_path / "demo"
    write_project(project, CHECKED, languages="C", files=answers(42))
    assert end(tool("test", cwd=project)) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    write_project(project, CHECKED, languages="C", files=answers(7))
    result = tool("test", cwd=project)
    assert result.status == 1
    assert result.last.startswith(f"devflow4qt: 1 test failed {IN_DEV}; ")
    assert "answer (Failed)" in " ".join(result.out.split())


@pytest.mark.scenario("test", "Error in the code")
def test_an_error_in_the_code(tool: Tool, tmp_path: Path) -> None:
    project = tmp_path / "demo"
    write_project(project, CHECKED, languages="C", files=answers(42))
    assert tool("test", cwd=project).status == 0
    log = project / "build/dev" / LAST_LOG
    before = log.stat().st_mtime_ns
    write_project(project, CHECKED, languages="C", files=answers("no_such_name"))
    result = tool("test", cwd=project)
    assert end(result) == (
        1,
        "devflow4qt: building build/dev with CMake failed; "
        "correct what is reported above and run the command again",
    )
    assert "return no_such_name;" in result.out  # the compiler shows the line
    assert (project / "build/dev/check").exists()
    assert ctest_lines(result.err) == []
    assert log.stat().st_mtime_ns == before


@pytest.mark.scenario("test", "Build during the tests")
def test_a_build_during_the_tests(tool: Tool, start: Start, tmp_path: Path) -> None:
    """The test waits until the other run has ended, but not for ever."""
    waits = """\
touch waiting
tries=0
while [ ! -e go ] && [ "$tries" -lt 3000 ]; do
    sleep 0.01
    tries=$((tries + 1))
done
test -e go
"""
    body = """\
enable_testing()
add_test(NAME waits COMMAND sh ${CMAKE_SOURCE_DIR}/waits.sh)
"""
    project = write_project(tmp_path / "demo", body, files={"waits.sh": waits})
    folder = project / "build/dev"
    first = start("test", cwd=project, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    wait_until((folder / "waiting").exists)
    try:
        second = tool("build", cwd=project)
        assert second.status == 1
        assert f"the folder {folder} is in use by another run" in second.last
        assert first.poll() is None
    finally:
        (folder / "go").touch()
    err = first.communicate(timeout=60)[1].decode()
    assert (first.returncode, err.splitlines()[-1]) == (
        0,
        f"devflow4qt: 1 test passed {IN_DEV}",
    )


@pytest.mark.scenario("test", "Together with CTest")
def test_together_with_ctest(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    says = "add_test(NAME {0} COMMAND sh -c \"echo 'this is {0}'; {1}\")\n"
    body = "enable_testing()\n" + "".join(
        says.format(name, then)
        for name, then in {"io": "true", "net": "false", "gui": "true"}.items()
    )
    project = write_project(tmp_path / "demo", body)
    result = tool("test", cwd=project)
    assert result.status == 1
    assert result.last.startswith(f"devflow4qt: 1 test failed, 2 passed {IN_DEV}; ")
    log = (project / "build/dev" / LAST_LOG).read_text(encoding="utf-8")
    for name in ("io", "net", "gui"):
        assert f"\nthis is {name}\n" in log
    again = subprocess.run(
        [programs["cmake"].path.with_name("ctest"), "--rerun-failed"],
        cwd=project / "build/dev",
        capture_output=True,
        text=True,
        check=False,
    )
    assert again.returncode != 0
    assert "2 - net (Failed)" in again.stdout
    assert "0% tests passed, 1 tests failed out of 1" in again.stdout


@pytest.mark.scenario("test", "Another build")
def test_another_build(tool: Tool, tmp_path: Path) -> None:
    """The question of the tool needs the variable as well as the run."""
    body = """\
enable_testing()
file(WRITE ${CMAKE_BINARY_DIR}/more.cmake [==[
if(DEFINED ENV{SERVER})
    add_test(net sh -c [=[echo "$SERVER" >server]=])
endif()
]==])
set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES ${CMAKE_BINARY_DIR}/more.cmake)
"""
    project = write_project(tmp_path / "demo", body)
    folder = tmp_path / "elsewhere"
    write_presets(
        project,
        {
            "name": "mine",
            "binaryDir": str(folder),
            "cacheVariables": {"CMAKE_BUILD_TYPE": "Release"},
            "environment": {"SERVER": "one two"},
        },
    )
    result = tool("test", "--preset", "mine", cwd=project)
    assert end(result) == (
        0,
        f"devflow4qt: 1 test passed in {folder} (Release) without Qt 6",
    )
    assert (folder / "server").read_text(encoding="utf-8") == "one two\n"
    assert not (project / "build").exists()


@pytest.mark.scenario("test", "Tests of a build type")
def test_tests_of_a_build_type(tool: Tool, tmp_path: Path) -> None:
    body = f"""{NOTED_TESTS}\
noted_test(always)
add_test(NAME speed COMMAND sh -c "echo speed >>ran" CONFIGURATIONS Release)
"""
    project = write_project(tmp_path / "demo", body)
    result = tool("test", "--preset", "release", "speed", cwd=project)
    assert end(result) == (
        0,
        "devflow4qt: 1 test passed in build/release (Release) without Qt 6",
    )
    assert ran(project / "build/release") == ["speed"]
    result = tool("test", "speed", cwd=project)
    assert end(result) == (
        2,
        "devflow4qt: no test has the name 'speed'; the project has 'always'",
    )
    assert ran(project / "build/dev") == []


@pytest.mark.parametrize(("options", "most"), [(["-j", "2"], 2), ([], 4)])
@pytest.mark.scenario("test", "Jobs of the tests")
def test_the_jobs_of_the_tests(
    options: list[str], most: int, tool: Tool, tmp_path: Path
) -> None:
    """Each test waits until as many as MOST run, and counts them."""
    job = """\
mkdir -p started running
touch "started/$1" "running/$1"
tries=0
while [ "$(ls started | wc -l)" -lt "$MOST" ] && [ "$tries" -lt 500 ]; do
    sleep 0.01
    tries=$((tries + 1))
done
ls running | wc -l >>counts
sleep 0.05
rm "running/$1"
"""
    body = """\
enable_testing()
foreach(number RANGE 1 4)
    add_test(NAME job${number} COMMAND sh ${CMAKE_SOURCE_DIR}/job.sh ${number})
endforeach()
"""
    project = write_project(tmp_path / "demo", body, files={"job.sh": job})
    env = {"CTEST_PARALLEL_LEVEL": "4", "MOST": str(most)}
    assert tool("test", *options, cwd=project, env=env).status == 0
    counts = (project / "build/dev/counts").read_text(encoding="utf-8").split()
    assert (len(counts), max(map(int, counts))) == (4, most)


@pytest.mark.parametrize("options", [[], ["--dry-run"]], ids=["real", "dry"])
@pytest.mark.scenario("test", "Older CMake of a project")
def test_an_older_cmake_of_a_project(
    options: list[str], tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    """The package is one of the test, and stands where the tool would install it."""
    project = write_project(tmp_path / "demo", TWO)
    package = "cmake-3.20.5"
    (tmp_path / "wheels").mkdir()
    with zipfile.ZipFile(tmp_path / f"wheels/{package}-py3-none-any.whl", "w") as wheel:
        for name, content in {
            "METADATA": "Metadata-Version: 2.1\nName: cmake\nVersion: 3.20.5\n",
            "WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
            "RECORD": "",
        }.items():
            wheel.writestr(f"{package}.dist-info/{name}", content)
    source = '[tool.uv]\nno-index = true\nfind-links = ["../wheels"]\n'
    write_pyproject(project, '"cmake==3.20.5"', source)
    lock(project)
    own = tmp_path / "data/devflow4qt/programs"
    program = own / package / "cmake/data/bin/cmake"
    program.parent.mkdir(parents=True)
    program.write_text(f"#!/bin/sh\ntouch {tmp_path}/started\n", encoding="utf-8")
    program.chmod(0o755)
    for ninja in (programs_home / "devflow4qt/programs").glob("ninja-*"):
        (own / ninja.name).symlink_to(ninja)
    before = snapshot(project)
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    result = tool("test", *options, cwd=project, env=env)
    assert end(result) == (
        2,
        "devflow4qt: CMake 3.20.5, the version of uv.lock, is too old for this "
        "command: only 3.21 and later write a result for each test; name a later one "
        "in the group dev of pyproject.toml and run uv lock",
    )
    assert snapshot(project) == before
    assert not (tmp_path / "started").exists()


@pytest.mark.parametrize(
    ("version", "is_refused"),
    [
        ("3.20", True),
        ("3.20.99", True),
        ("2.99", True),
        ("3.21.0", False),
        ("3.21.0rc1", False),
        ("3.100", False),
        ("4.0.0", False),
        ("", False),  # a dry run cannot know it
    ],
)
def test_which_cmake_is_too_old(
    *,
    version: str,
    is_refused: bool,
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = write_project(tmp_path / "demo", TWO)
    cmake = Program("cmake", version, programs["cmake"].path, "uv.lock")
    found = {**programs, "cmake": cmake}
    monkeypatch.setattr("devflow4qt.build.find_programs", lambda *_: found)
    result = tool("test", "--dry-run", cwd=project)
    assert (result.status == 2) is is_refused
    assert (f"CMake {version}, the version of uv.lock, " in result.last) is is_refused


# The variables of both commands.


def test_without_a_display_both_commands_get_a_platform(
    tool: Tool, tmp_path: Path
) -> None:
    body = """\
enable_testing()
add_custom_target(step ALL COMMAND sh -c "echo $QT_QPA_PLATFORM >built" VERBATIM)
add_test(NAME window COMMAND sh -c "echo $QT_QPA_PLATFORM >tested")
"""
    project = write_project(tmp_path / "demo", body)
    result = tool("test", cwd=project, env=WITHOUT_DISPLAY)
    assert result.status == 0
    configure, build = cmake_lines(result.err)
    (test,) = ctest_lines(result.err)
    assert "QT_QPA_PLATFORM" not in configure
    for line in (build, test):
        assert line.startswith("env QT_QPA_PLATFORM=offscreen ")
    for file in ("built", "tested"):
        text = (project / "build/dev" / file).read_text(encoding="utf-8")
        assert text == "offscreen\n", file


@pytest.mark.parametrize("dry_run", [False, True], ids=["real", "dry"])
def test_only_ctest_gets_the_options_of_a_sanitizer(
    dry_run: bool, tool: Tool, tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "demo", CHECKED, languages="C", files=answers(42)
    )
    checked = ("test", "-DCMAKE_C_FLAGS=-fsanitize=undefined")
    env = {**WITH_DISPLAY, "UBSAN_OPTIONS": "print_stacktrace=1"}
    result = tool(*checked, cwd=project, env=env)
    text = result.err
    if dry_run:  # it reads what the last configuring has left
        result = tool("test", "--dry-run", cwd=project, env=env)
        text = result.out
    assert result.status == 0
    assert "UBSAN_OPTIONS" not in "\n".join(cmake_lines(text))
    (line,) = ctest_lines(text)
    assert line.startswith('env UBSAN_OPTIONS=halt_on_error=1:"$UBSAN_OPTIONS" ')
    plain = write_project(tmp_path / "plain", CHECKED, languages="C", files=answers(42))
    result = tool("test", cwd=plain, env=env)
    assert "UBSAN_OPTIONS" not in result.err


# What a run finds in its folder, and what it leaves there.


def test_the_report_of_an_earlier_run_does_not_count(
    tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", TWO)
    assert tool("test", cwd=project).status == 0
    report = project / "build/dev" / REPORT
    assert report.exists()
    # A test that kills CTest, so that no report is written.
    kills = 'enable_testing()\nadd_test(NAME io COMMAND sh -c "kill -9 $PPID")\n'
    write_project(project, kills)
    result = tool("test", cwd=project)
    assert result.status == 1
    assert result.last.startswith(
        f"devflow4qt: CTest itself has failed {IN_DEV}: cannot read the report of CTest "
    )
    assert not report.exists()


def test_a_report_that_cannot_be_removed(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", TWO)
    report = project / "build/dev" / REPORT
    assert tool("test", cwd=project).status == 0
    ran(project / "build/dev")
    report.unlink()
    report.mkdir()
    result = tool("test", cwd=project)
    assert end(result) == (
        2,
        f"devflow4qt: cannot remove {report}: Is a directory; "
        "remove it yourself, or allow writing in its folder",
    )
    assert ran(project / "build/dev") == []


@not_as_root
def test_a_test_file_that_cannot_be_written(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", TWO)
    assert tool("test", cwd=project).status == 0
    file = project / "build/dev/CTestTestfile.cmake"
    file.chmod(0o444)
    result = tool("test", cwd=project)
    assert end(result) == (
        2,
        f"devflow4qt: cannot mark {file}: Permission denied; "
        "allow reading and writing it",
    )
    assert cmake_lines(result.err) == []


def test_after_configuring_has_failed(tool: Tool, tmp_path: Path) -> None:
    """The files with the tests were marked, and CMake has not written them anew."""
    project = write_project(tmp_path / "demo", TWO)
    assert tool("test", cwd=project).status == 0
    write_project(project, f"{BROKEN}{TWO}")
    result = tool("test", cwd=project)
    assert result.status == 1
    assert ctest_lines(result.err) == []
    write_project(project, TWO)
    assert end(tool("test", cwd=project)) == (0, TWO_PASSED)


def test_a_test_without_a_result(tool: Tool, tmp_path: Path) -> None:
    """A file that CTest includes can say something else in every run."""
    body = r"""
enable_testing()
file(WRITE ${CMAKE_BINARY_DIR}/more.cmake "
add_test(io true)
if(NOT EXISTS \"${CMAKE_BINARY_DIR}/asked\")
    file(TOUCH \"${CMAKE_BINARY_DIR}/asked\")
    add_test(net true)
endif()
")
set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES ${CMAKE_BINARY_DIR}/more.cmake)
"""
    project = write_project(tmp_path / "demo", body)
    result = tool("test", cwd=project)
    assert "100% tests passed" in result.out
    assert result.status == 1


def test_only_tests_that_do_not_pass(tool: Tool, tmp_path: Path) -> None:
    body = f"{NOTED_TESTS}noted_test(io DISABLED TRUE)\n"
    project = write_project(tmp_path / "demo", body)
    result = tool("test", cwd=project)
    assert result.status == 1
    assert ran(project / "build/dev") == []


# A dry run.


def test_a_dry_run_changes_nothing_and_asks_nothing(
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = write_project(tmp_path / "demo", TWO)
    new = tool("test", "--dry-run", cwd=project, env=WITH_DISPLAY)
    assert not (project / "build").exists()
    assert tool("test", cwd=project).status == 0
    before = snapshot(project)
    asked: list[Command] = []
    monkeypatch.setattr(ctest, "ask", lambda command, **_: asked.append(command))
    old = tool("test", "nowhere", "--dry-run", cwd=project, env=WITH_DISPLAY)
    assert (snapshot(project), asked) == (before, [])
    foretold = (
        "devflow4qt: a real run would configure build/dev, build it and run its "
        "tests; this dry run has changed nothing"
    )
    options = (
        f"--test-dir build/dev -C Debug --output-on-failure --output-junit {REPORT}"
    )
    for result, more in ((new, ""), (old, " -R '^(nowhere)$'")):
        assert end(result) == (0, foretold)
        lines = result.out.splitlines()
        assert len(lines) == 3
        assert lines[2] == ctest_line(programs, options + more)


@pytest.mark.parametrize(
    ("options", "build_type"),
    [([], ""), (["-DCMAKE_BUILD_TYPE=Release"], "-C Release ")],
)
def test_a_dry_run_without_cmake(
    options: list[str], build_type: str, tool: Tool, tmp_path: Path
) -> None:
    """Nobody knows the folder of the preset then."""
    project = write_project(tmp_path / "demo", TWO)
    write_presets(project, {"name": "mine", "binaryDir": "${sourceDir}/out"})
    env = {**WITH_DISPLAY, "XDG_DATA_HOME": str(tmp_path / "data")}
    run = ("test", "--preset", "mine", "--dry-run", "io", *options)
    result = tool(*run, cwd=project, env=env)
    assert result.status == 0
    assert ctest_lines(result.out) == []
    (notice,) = [text for text in notices(result.err) if "FOLDER" in text]
    ctest_of_the_tool = tmp_path / "data/devflow4qt/programs/cmake-4.4.5"
    assert notice.endswith(
        f" && {ctest_of_the_tool}/cmake/data/bin/ctest --test-dir FOLDER {build_type}"
        f"--output-on-failure --output-junit {REPORT} -R '^(io)$'"
    )

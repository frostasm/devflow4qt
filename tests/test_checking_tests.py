"""The steps `test` and `asan` of `check`."""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import read_cache
from devflow4qt.programs import Program
from tests.samples_check import (
    CHECKS,
    MAIN,
    PLAIN,
    TIDY_SETTINGS,
    command_below,
    line_of,
    run_in,
)
from tests.samples_format import NOTHING_CHANGED, Tool
from tests.support import (
    cmake_lines,
    contents,
    ctest_lines,
    end,
    git_project,
    notices,
    write_presets,
    write_project,
)

STRICT: Final = "build/check/strict-gcc"
ASAN: Final = "build/check/asan"
DRY: Final = "--dry-run"
ADDRESS: Final = "-fsanitize=address"
# What stands above the commands after an error of the compiler, and after failed tests.
GO_ON: Final = "devflow4qt: after you have corrected that, this goes on building:"
AGAIN: Final = (
    "devflow4qt: after you have corrected that, this builds and runs the failed tests "
    "again:"
)

FAILS: Final = "int main() { return 1; }\n"
# It passes, and nothing points to the memory any more.
LOSES: Final = """\
#include <cstdlib>
int main() {
    void *volatile lost = std::malloc(7);
    lost = nullptr;
    return lost != nullptr;
}
"""
APP: Final = """\
enable_testing()
add_executable(app main.cpp)
add_test(NAME runs COMMAND app)
"""


def write(project: Path, name: str, text: str) -> None:
    (project / name).write_text(text, encoding="utf-8")


def cxx(
    folder: Path, body: str = APP, files: Mapping[str, str] = {}, languages: str = "CXX"
) -> Path:
    """Write a project in C++ with a program, outside of a repository."""
    return write_project(
        folder, body, languages=languages, files={"main.cpp": MAIN, **files}
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A program that is its own test, which passes."""
    return cxx(tmp_path / "demo")


def objects(folder: Path) -> list[Path]:
    """Return what a compiler has made in a build folder for the project."""
    return [
        path for path in folder.rglob("*.o") if "CompilerId" not in str(path.parent)
    ]


# --- Which tests there are


@pytest.mark.scenario("check", "Project without tests")
def test_a_project_without_tests(tool: Tool, tmp_path: Path) -> None:
    project = cxx(tmp_path / "demo", "add_executable(app main.cpp)\n")
    result = tool("check", cwd=project)
    assert result.status == 0, result.err
    assert line_of(result, "build").startswith("build passed: ")
    assert line_of(result, "test") == (
        f"test was left out: there is no test for the build type Release in {STRICT}; "
        "the CMakeLists.txt of the project folder has to call enable_testing(), and an "
        "option of the project can switch its tests off"
    )
    assert line_of(result, "asan") == (
        f"asan was left out: there is no test for the build type Debug in {ASAN}"
    )
    assert objects(project / STRICT)
    assert objects(project / ASAN) == []
    assert result.last == (
        "devflow4qt: 1 step passed; format, test, asan and clang-tidy were left out"
    )


DEBUG_ONLY: Final = APP.replace("COMMAND app", "COMMAND app CONFIGURATIONS Debug")


@pytest.mark.scenario("check", "Tests of one build type")
def test_the_tests_of_one_build_type(tool: Tool, tmp_path: Path) -> None:
    project = cxx(tmp_path / "demo", DEBUG_ONLY)
    result = tool("check", cwd=project)
    assert result.status == 0, result.err
    assert line_of(result, "test").startswith(
        "test was left out: there is no test for "
    )
    assert line_of(result, "asan").startswith(f"asan passed: 1 test passed in {ASAN} ")


@pytest.mark.scenario("check", "Named step without tests")
def test_a_named_step_without_tests(tool: Tool, tmp_path: Path) -> None:
    project = cxx(tmp_path / "demo", DEBUG_ONLY)
    result = tool("check", "test", "asan", cwd=project)
    assert result.status == 1
    assert line_of(result, "build").startswith("build passed: ")
    assert line_of(result, "asan").startswith("asan passed: ")
    line = line_of(result, "test")
    assert line.startswith(
        "test failed: there is no test for the build type Release in "
    )
    assert "enable_testing()" in line


OPTIONAL: Final = """\
include(CTest)
add_executable(app main.cpp)
if(BUILD_TESTING)
    add_test(NAME runs COMMAND app)
endif()
"""


@pytest.mark.parametrize("names", [("test",), ("test", "asan")])
def test_a_named_step_with_testing_off(
    names: tuple[str, ...], tool: Tool, tmp_path: Path
) -> None:
    """The line of the step has the command that helps; the same run would fail again."""
    project = cxx(tmp_path / "demo", OPTIONAL)
    result = tool("check", "-DBUILD_TESTING=OFF", *names, cwd=project)
    builds = {
        "test": f"for the build type Release in {STRICT}",
        "asan": f"for the build type Debug in {ASAN}",
    }
    command = f"devflow4qt check -DBUILD_TESTING=ON {' '.join(names)}"
    for name in names:
        line = line_of(result, name)
        assert line.startswith(f"{name} failed: there is no test {builds[name]}; ")
        assert line.endswith(
            f"BUILD_TESTING, which is off there, switch it on: {command}"
        )
    if names == ("test",):
        last = (
            "test failed; 1 step passed; only build and test were checked; test: there is "
            f"no test {builds['test']}; what helps stands above, in what test says"
        )
    else:
        last = (
            "test and asan failed; 1 step passed; only build, test and asan were checked; "
            "what helps stands above, in what test and asan say"
        )
    assert end(result) == (1, f"devflow4qt: {last}")


@pytest.mark.scenario("check", "Tests that CTest cannot list")
def test_tests_that_ctest_cannot_list(tool: Tool, tmp_path: Path) -> None:
    include = "set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES ${CMAKE_SOURCE_DIR}/x.cmake)\n"
    project = cxx(tmp_path / "demo", APP + include, {"x.cmake": "no_such_command()\n"})
    result = tool("check", cwd=project)
    assert result.status == 1
    for step in ("test", "asan"):
        assert line_of(result, step).startswith(f"{step} failed: "), result.err
    assert line_of(result, "build").startswith("build passed: ")
    assert "no_such_command" in result.err


# --- The step test


# As Q_ASSERT() of Qt.
IN_ASSERT: Final = """\
#if defined(QT_NO_DEBUG)
#define Q_ASSERT(condition) static_cast<void>(false && (condition))
#else
#define Q_ASSERT(condition) ((condition) ? static_cast<void>(0) : __builtin_abort())
#endif
static int calls = 0;
static bool prepare() { return ++calls == 1; }
int main() {
    Q_ASSERT(prepare());
    return calls == 1 ? 0 : 1;
}
"""
QT_NO_DEBUG: Final = (
    "target_compile_definitions(app PRIVATE $<$<NOT:$<CONFIG:Debug>>:QT_NO_DEBUG>)\n"
)


@pytest.mark.scenario("check", "Test that only passes in Debug")
def test_a_test_that_only_passes_in_debug(tool: Tool, tmp_path: Path) -> None:
    project = cxx(tmp_path / "demo", APP + QT_NO_DEBUG, {"main.cpp": IN_ASSERT})
    result = tool("check", cwd=project)
    assert result.status == 1
    assert line_of(result, "test") == (
        f"test failed: 1 test failed in {STRICT}: 'runs'; correct what is reported above"
    )
    assert line_of(result, "asan").startswith("asan passed: ")


@pytest.mark.scenario("check", "After failed tests")
def test_after_failed_tests(
    tool: Tool, project: Path, programs_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = "int main() {\n#ifdef NDEBUG\n    return 1;\n#endif\n}\n"
    write(project, "main.cpp", source)
    result = tool("check", cwd=project)
    assert result.status == 1
    assert result.last.startswith("devflow4qt: test failed; 2 steps passed; ")
    line = result.last.rpartition(": ")[2]
    assert line == "devflow4qt check test"
    write(project, "main.cpp", MAIN)
    again = run_in(project, line, {"XDG_DATA_HOME": str(programs_home)})
    assert again.status == 0, again.err
    steps = re.findall(r"^devflow4qt: (\S+) begins$", again.err, re.MULTILINE)
    assert steps == ["build", "test"]


ENDS: Final = """\
enable_testing()
function(ends name status)
    add_test(NAME "${name}" COMMAND sh -c "exit ${status}")
    set_tests_properties("${name}" PROPERTIES SKIP_RETURN_CODE 77 ${ARGN})
endfunction()
"""


@pytest.mark.parametrize(
    ("tests", "line"),
    [
        ("ends(a 0)\nends(b 0)\n", "test passed: 2 tests passed in {}"),
        (
            "ends(a 0)\nends(b 77)\nends(c 0 DISABLED TRUE)\n",
            "test passed: 1 test passed, 1 skipped, 1 switched off in {}",
        ),
        (
            "ends(a 0)\nends(b 1)\nends(c 1)\n",
            "test failed: 2 tests failed, 1 passed in {}: 'b' and 'c'; correct what is "
            "reported above",
        ),
        (
            "ends(a 77)\n",
            "test failed: no test has passed in {}: 1 skipped; --verbose shows why a test "
            "is skipped",
        ),
        (
            "ends(a 0 DISABLED TRUE)\n",
            "test failed: no test has passed in {}: 1 switched off; remove the property "
            "DISABLED of a test to run it",
        ),
        (
            "add_test(NAME a COMMAND nowhere-1)\n",
            "test failed: 1 test failed in {}: 'a'; CTest has not found the program "
            "nowhere-1: check the command of the test, and whether the default target "
            "builds the program (EXCLUDE_FROM_ALL keeps it out)",
        ),
    ],
)
def test_the_line_about_the_tests(
    tests: str, line: str, tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", ENDS + tests)
    result = tool("check", "test", cwd=project)
    assert line_of(result, "test") == line.format(STRICT), result.err
    assert result.status == (0 if " passed: " in line else 1)


def test_the_tests_run_in_the_way_of_the_command_test(
    tool: Tool, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same command, but for its folder, build type and the variables of `check`."""
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    options = ("-j", "2")
    of_test = tool("test", *options, "--preset", "release", cwd=project)
    (line,) = ctest_lines(of_test.err)
    result = tool("check", "test", *options, cwd=project)
    (checked,) = ctest_lines(result.err)
    line = line.replace("build/release", STRICT)
    assert checked == line.replace("env ", "env CCACHE_DISABLE=1 ")


# --- The step asan


@pytest.mark.scenario("check", "Memory that is lost")
def test_memory_that_is_lost(tool: Tool, tmp_path: Path) -> None:
    project = cxx(tmp_path / "demo", files={"main.cpp": LOSES})
    result = tool("check", cwd=project)
    assert result.status == 1
    assert line_of(result, "test").startswith("test passed: ")
    assert line_of(result, "asan").startswith(
        f"asan failed: 1 test failed in {ASAN}: 'runs'; "
    )
    assert "ERROR: LeakSanitizer: detected memory leaks" in result.out


@pytest.mark.scenario("check", "Preset without sanitizers")
def test_a_preset_without_sanitizers(tool: Tool, project: Path) -> None:
    values = {"CMAKE_BUILD_TYPE": "Debug"}
    write_presets(project, {"name": "asan", "cacheVariables": values})
    result = tool("check", "asan", cwd=project)
    assert result.status == 1
    assert line_of(result, "asan") == (
        f"asan failed: no target of {ASAN} is compiled with {ADDRESS}, so no error in "
        "memory would be found; let the preset 'asan' set it, such as in CMAKE_C_FLAGS "
        "and CMAKE_CXX_FLAGS"
    )
    assert objects(project / ASAN) == []
    assert len(cmake_lines(result.err)) == 1


def test_no_tests_come_before_no_sanitizers(tool: Tool, tmp_path: Path) -> None:
    """Without a test nobody misses the sanitizer."""
    project = cxx(tmp_path / "demo", "add_executable(app main.cpp)\n")
    write_presets(project, {"name": "asan"})
    result = tool("check", cwd=project)
    assert (result.status, "asan was left out: " in result.err) == (0, True)


def test_a_build_of_asan_that_fails(tool: Tool, project: Path) -> None:
    write(project, "main.cpp", f"#ifndef NDEBUG\n#error only here\n#endif\n{MAIN}")
    result = tool("check", cwd=project)
    assert result.status == 1
    assert line_of(result, "test").startswith("test passed: ")
    assert line_of(result, "asan") == (
        f"asan failed: building {ASAN} with CMake failed; correct what is reported "
        "above"
    )
    assert f" --build {ASAN} " in command_below(result, GO_ON)


REPLACES: Final = 'set(CMAKE_CXX_FLAGS "-Wall")\n'


@pytest.mark.scenario("check", "Flags of the project")
def test_the_flags_of_the_project(tool: Tool, tmp_path: Path) -> None:
    project = cxx(tmp_path / "demo", REPLACES + APP)
    result = tool("check", "asan", cwd=project)
    assert result.status == 1
    helps = (
        "so no error in memory would be found; when the project or -D sets CMAKE_C_FLAGS "
        "and CMAKE_CXX_FLAGS, the flags of the tool are lost; add_compile_options() adds "
        "others and keeps them"
    )
    assert line_of(result, "asan") == (
        f"asan failed: no target of {ASAN} is compiled with {ADDRESS}, {helps}"
    )
    # A library in C keeps the flags, and no test starts it.
    body = f"{REPLACES}add_library(part STATIC part.c)\n{APP}"
    both = cxx(tmp_path / "both", body, {"part.c": "int part = 1;\n"}, "C CXX")
    result = tool("check", "asan", cwd=both)
    assert result.status == 1
    assert line_of(result, "asan") == (
        f"asan failed: the tests of {ASAN} start app, and none of these programs is "
        f"compiled with {ADDRESS}, {helps}"
    )
    assert ctest_lines(result.err) == []


@pytest.mark.scenario("check", "Library without sanitizers")
def test_a_library_without_sanitizers(tool: Tool, tmp_path: Path) -> None:
    body = f"""{APP}\
add_library(part STATIC part.cpp)
target_compile_options(part PRIVATE -fno-sanitize=all)
target_link_libraries(app PRIVATE part)
"""
    project = cxx(tmp_path / "demo", body, {"part.cpp": "int part = 1;\n"})
    result = tool("check", "asan", cwd=project)
    assert result.status == 0, result.err
    line = line_of(result, "asan")
    assert line.startswith(
        f"asan passed: 1 test passed in {ASAN} (Debug) without Qt 6, "
    )
    assert line.endswith(f"; no {ADDRESS},undefined in part")


def test_a_preset_without_the_sanitizer_for_undefined_behavior(
    tool: Tool, project: Path
) -> None:
    values = {"CMAKE_BUILD_TYPE": "Debug", "CMAKE_CXX_FLAGS": ADDRESS}
    write_presets(project, {"name": "asan", "cacheVariables": values})
    result = tool("check", "asan", cwd=project)
    assert result.status == 0, result.err
    assert line_of(result, "asan").endswith("; no -fsanitize=undefined in app")


def test_a_test_that_starts_no_program_of_the_build(tool: Tool, tmp_path: Path) -> None:
    """A script can start one, and nobody knows it."""
    project = cxx(tmp_path / "demo", APP.replace("COMMAND app", "COMMAND sh -c true"))
    assert tool("check", "asan", cwd=project).status == 0


def test_a_program_that_is_switched_off(tool: Tool, tmp_path: Path) -> None:
    """The only program with the sanitizer does not run."""
    body = f"""{APP}\
add_executable(plain main.cpp)
target_compile_options(plain PRIVATE -fno-sanitize=all)
add_test(NAME other COMMAND plain)
set_tests_properties(runs PROPERTIES DISABLED TRUE)
"""
    project = cxx(tmp_path / "demo", body)
    result = tool("check", "asan", cwd=project)
    assert (result.status, " start plain, and none " in line_of(result, "asan")) == (
        1,
        True,
    )


def test_a_program_without_sources_of_its_own(tool: Tool, tmp_path: Path) -> None:
    """How it is compiled, nobody can say, so that is no reason to fail."""
    body = """\
enable_testing()
add_library(part OBJECT main.cpp)
add_executable(app $<TARGET_OBJECTS:part>)
add_test(NAME runs COMMAND app)
"""
    result = tool("check", "asan", cwd=cxx(tmp_path / "demo", body))
    assert result.status == 0, result.err


@pytest.mark.scenario("check", "Leaks that are switched off")
def test_leaks_that_are_switched_off(tool: Tool, tmp_path: Path) -> None:
    project = cxx(tmp_path / "demo", files={"main.cpp": LOSES})
    preset = {
        "name": "asan",
        "cacheVariables": {"CMAKE_BUILD_TYPE": "Debug", "CMAKE_CXX_FLAGS": ADDRESS},
        "environment": {"ASAN_OPTIONS": "$penv{ASAN_OPTIONS}"},
    }
    write_presets(project, preset)
    env = {"ASAN_OPTIONS": "detect_leaks=0"}
    assert tool("test", "--preset", "asan", cwd=project, env=env).status == 0
    result = tool("check", "asan", cwd=project, env=env)
    assert result.status == 1
    assert "LeakSanitizer" in result.out
    assert "ASAN_OPTIONS of the caller" in result.err


@pytest.mark.scenario("check", "One test")
def test_one_test(tool: Tool, tmp_path: Path) -> None:
    body = """\
enable_testing()
foreach(name IN ITEMS one two three)
    add_executable(${name} ${name}.cpp)
    add_test(NAME ${name} COMMAND ${name})
endforeach()
"""
    files = {"one.cpp": MAIN, "two.cpp": LOSES, "three.cpp": MAIN}
    project = cxx(tmp_path / "demo", body, files)
    env = {"ASAN_OPTIONS": "detect_leaks=0"}  # as it is still set in the shell
    result = tool("check", "asan", cwd=project, env=env)
    assert result.status == 1
    line = command_below(result, AGAIN)
    wrong = run_in(project, line, env)
    assert (wrong.status != 0, "LeakSanitizer" in wrong.out) == (True, True)
    before = (project / ASAN / "one").stat().st_mtime_ns
    write(project, "two.cpp", MAIN)
    right = run_in(project, line, env)
    assert right.status == 0, right.out
    assert re.findall(r"Test +#\d+: (\S+)", right.out) == ["two"]
    assert (project / ASAN / "one").stat().st_mtime_ns == before


# The variables of the caller that a test reads, and that do not count.
READ_BY_TESTS: Final = (
    *("ASAN_OPTIONS", "LSAN_OPTIONS", "UBSAN_OPTIONS", "GTEST_FILTER"),
    *("GTEST_REPEAT", "GTEST_TOTAL_SHARDS", "GTEST_SHARD_INDEX"),
    "TESTBRIDGE_TEST_ONLY",
)
# It passes only when one of them has a value.
SEES: Final = (
    'enable_testing()\nadd_test(NAME sees COMMAND sh -c "test -n \\"'
    + "".join(f"${name}" for name in READ_BY_TESTS)
    + '\\"")\n'
)


def test_the_command_for_failed_tests_in_another_shell(
    tool: Tool, tmp_path: Path
) -> None:
    """A variable that only the shell has, where the line is pasted, does not count."""
    project = write_project(tmp_path / "demo", SEES)
    result = tool("check", "test", cwd=project)
    assert result.status == 1
    line = command_below(result, AGAIN)
    ended = {name: run_in(project, line, {name: "1"}).status for name in READ_BY_TESTS}
    assert ended == dict.fromkeys(READ_BY_TESTS, 8)  # CTest says that a test failed


def test_a_variable_of_a_preset_stays_in_the_command_for_failed_tests(
    tool: Tool,
    tmp_path: Path,
    programs: Mapping[str, Program],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    project = write_project(tmp_path / "demo", f"{ENDS}ends(a 1)\n")
    preset = {"name": "strict-gcc", "environment": {"GTEST_FILTER": "x"}}
    write_presets(project, preset)
    result = tool("check", "test", cwd=project)
    assert result.status == 1
    ctest = programs["cmake"].path.with_name("ctest")
    assert command_below(result, AGAIN).partition(" && ")[2] == (
        "env -u ASAN_OPTIONS -u LSAN_OPTIONS -u UBSAN_OPTIONS -u GTEST_REPEAT "
        "-u GTEST_TOTAL_SHARDS -u GTEST_SHARD_INDEX -u TESTBRIDGE_TEST_ONLY "
        "CCACHE_DISABLE=1 GTEST_FILTER=x "
        f"QT_QPA_PLATFORM=offscreen {ctest} --test-dir {STRICT} -C Release "
        "--output-on-failure --output-junit Testing/Temporary/devflow4qt.xml "
        "-R '^(a)$' --no-tests=error"
    )


def test_the_command_for_failed_tests_from_another_folder(
    tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", f"{ENDS}ends(a 1)\n")
    (project / "sub").mkdir()
    result = tool("check", "test", cwd=project / "sub")
    assert result.status == 1
    title = f"{AGAIN.removesuffix(':')}, in the folder {project}:"
    again = run_in(project, command_below(result, title))
    assert again.status == 8, again.out


def test_no_command_without_a_name_that_fits(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", f'{ENDS}ends("a\nb" 1)\n')
    result = tool("check", "test", cwd=project)
    assert result.status == 1
    assert AGAIN not in result.err


# --- Both


@pytest.mark.scenario("check", "Option of the project")
def test_an_option_of_the_project(tool: Tool, tmp_path: Path) -> None:
    body = (
        'option(WITH_TESTS "")\nif(WITH_TESTS)\n    enable_testing()\nendif()\n'
        "add_executable(app main.cpp)\nadd_test(NAME runs COMMAND app)\n"
    )
    project = cxx(tmp_path / "demo", body)
    result = tool("check", "-DWITH_TESTS=ON", cwd=project)
    assert result.status == 0, result.err
    for build in (STRICT, ASAN):
        assert read_cache(project / build)["WITH_TESTS"] == "ON"
    for step in ("test", "asan"):
        assert line_of(result, step).startswith(f"{step} passed: 1 test passed in ")


@pytest.mark.parametrize("name", ["", "test", "asan"], ids=["all", "test", "asan"])
def test_a_dry_run(name: str, tool: Tool, project: Path) -> None:
    """It prints the commands that the real run then starts, in the same order."""
    names = [name] if name else []
    before = contents(project)
    dry = tool("check", *names, DRY, cwd=project)
    assert dry.status == 0, dry.err
    assert contents(project) == before
    result = tool("check", *names, cwd=project)
    assert result.status == 0, result.err

    def started(text: str) -> list[str]:
        lines = {*cmake_lines(text), *ctest_lines(text)}
        return [line for line in text.splitlines() if line in lines]

    assert started(dry.out) == started(result.err)
    said = [text for text in notices(dry.err) if "whether there are any tests" in text]
    assert len(said) == 1  # it holds for both builds


def test_a_dry_run_with_presets_before_cmake_is_installed(
    tool: Tool, project: Path, tmp_path: Path
) -> None:
    """The notice about each build has the command of its tests too."""
    write_presets(project, {"name": "strict-gcc"}, {"name": "asan"})
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    dry = tool("check", DRY, cwd=project, env=env)
    assert dry.status == 0, dry.err
    told = [text for text in notices(dry.err) if "has a preset" in text]
    assert [
        f" --test-dir {folder} " in text
        for folder, text in zip((STRICT, ASAN), told, strict=True)
    ] == [True, True]
    assert end(dry) == (
        0,
        "devflow4qt: build, test and asan would run; format and clang-tidy would be "
        f"left out; {NOTHING_CHANGED}",
    )
    only_build = tool("check", "build", DRY, cwd=project, env=env)
    assert "--test-dir" not in only_build.err


def test_what_asan_lacks_does_not_change_the_others(tool: Tool, tmp_path: Path) -> None:
    """An error of one build is no error of the other one."""
    project = git_project(tmp_path / "demo", {**PLAIN, TIDY_SETTINGS: CHECKS})
    write_presets(project, {"name": "asan"})
    result = tool("check", cwd=project)
    assert result.status == 1
    assert result.last.startswith(
        "devflow4qt: asan failed; 3 steps passed; format was left out; asan: "
    )

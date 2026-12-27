"""The settings of the builds of the tool, and the sanitizers of `asan`.

Where the commands are compared, `--verbose` is given: without it the tool asks CMake and
Ninja to print less when nobody watches.
"""

import fcntl
import os
import shlex
import signal
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.build_choice import Build
from devflow4qt.cmake import Model, read_cache
from devflow4qt.output import Output
from devflow4qt.programs import Program
from devflow4qt.sanitizers import report_lacking_checks
from tests.processes import wait_until
from tests.support import (
    BROKEN,
    NEW,
    STEP,
    Result,
    cmake_lines,
    configure_line,
    notices,
    paste,
    plain_cmake,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

SANITIZE: Final = "-fsanitize=address,undefined -fno-omit-frame-pointer"
SANITIZE_CXX: Final = f"{SANITIZE} -D_GLIBCXX_ASSERTIONS"
FLAGS: Final = (
    f"CFLAGS='{SANITIZE}' CXXFLAGS='{SANITIZE_CXX}' LDFLAGS='{SANITIZE}'"  # as printed
)
GCC: Final = "CC=gcc CXX=g++"
NEW_ASAN: Final = NEW.replace("build/dev", "build/asan")
BUILT_ASAN: Final = "devflow4qt: built build/asan (Debug) without Qt 6"
# One target for each of the languages whose flags count.
PROGRAMS_OF_BOTH: Final = "add_executable(demo main.cpp part.c)\n"
BOTH: Final = {"main.cpp": "int main() { return 0; }\n", "part.c": "int part = 1;\n"}
ALL_CHECKS: Final = "-fsanitize=address,undefined and -D_GLIBCXX_ASSERTIONS"


def lacks(target: str, missing: str) -> str:
    """Return the notice for a target of `build/asan` without some of its checks."""
    return (
        f"build/asan lacks checks of asan: target {target} has files compiled without "
        f"{missing}; only a new build folder gets them, and not where the project "
        "replaces the compiler flags"
    )


def other_type(folder: str, found: str, name: str, wanted: str) -> str:
    """Return the notice for a build of the tool that has another build type."""
    return (
        f"{folder} {found}, but {name} is a {wanted} build; -DCMAKE_BUILD_TYPE={wanted} "
        "sets it, unless the project sets its own"
    )


def asan_line(
    programs: Mapping[str, Program], changes: str, options: str = NEW_ASAN
) -> str:
    """Return the line that configures `asan` with changed variables."""
    return f"env {changes} {configure_line(programs, options)}"


@pytest.mark.scenario("build", "Sanitizers")
def test_the_sanitizers_report_each_error(tool: Tool, tmp_path: Path) -> None:
    files = {
        "overflow.c": """\
#include <stdlib.h>
int main(void) {
    volatile int end = 4;
    int *numbers = malloc(4 * sizeof *numbers);
    numbers[end] = 1;
    free(numbers);
    return 0;
}
""",
        "leak.c": """\
#include <stdlib.h>
static void *volatile kept;
int main(void) {
    kept = malloc(100);
    kept = 0;
    return 0;
}
""",
        "number.c": """\
#include <limits.h>
int main(void) {
    volatile int number = INT_MAX;
    number = number + 1;
    return 0;
}
""",
        "vector.cpp": """\
#include <vector>
int main() {
    std::vector<int> numbers;
    numbers.reserve(4);
    numbers.push_back(1);
    return numbers[numbers.size()];
}
""",
    }
    body = "".join(
        f"add_executable({name.partition('.')[0]} {name})\n" for name in files
    )
    project = write_project(tmp_path / "demo", body, languages="C CXX", files=files)
    result = tool("build", "--preset", "asan", cwd=project)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    assert notices(result.err) == []
    expected = {
        "overflow": (1, "ERROR: AddressSanitizer: heap-buffer-overflow"),
        "leak": (1, "ERROR: LeakSanitizer: detected memory leaks"),
        "number": (0, "runtime error: signed integer overflow"),
        "vector": (-6, "Assertion '__n < this->size()' failed."),
    }
    for name, (status, report) in expected.items():
        # Without the options of the sanitizers that the caller may have.
        ran = subprocess.run(
            [project / "build/asan" / name],
            env={},
            capture_output=True,
            text=True,
            check=False,
        )
        assert (ran.returncode, report in ran.stderr) == (status, True), ran.stderr


@pytest.mark.scenario("build", "Folder of the tool")
def test_a_folder_of_the_tool(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "demo", PROGRAMS_OF_BOTH, languages="C CXX", files=BOTH
    )
    for configuring in (
        asan_line(programs, f"{GCC} {FLAGS}"),
        configure_line(programs, "-B build/asan"),
    ):
        result = tool("build", "--preset", "asan", "--verbose", cwd=project)
        assert (result.status, result.last) == (0, BUILT_ASAN)
        assert cmake_lines(result.err)[0] == configuring
        assert notices(result.err) == []
    cache = read_cache(project / "build/asan")
    assert (
        cache["CMAKE_C_FLAGS"],
        cache["CMAKE_CXX_FLAGS"],
        cache["CMAKE_EXE_LINKER_FLAGS"],
    ) == (SANITIZE, SANITIZE_CXX, SANITIZE)


def test_a_folder_of_the_tool_without_a_cache(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "demo", PROGRAMS_OF_BOTH, languages="C CXX", files=BOTH
    )
    assert tool("build", "--preset", "asan", cwd=project).status == 0
    (project / "build/asan/CMakeCache.txt").unlink()
    result = tool("build", "--preset", "asan", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    assert cmake_lines(result.err)[0] == asan_line(programs, f"{GCC} {FLAGS}")
    assert notices(result.err) == []


@pytest.mark.parametrize("name", ["dev", "release"])
def test_only_asan_has_sanitizers(name: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo", PROGRAMS_OF_BOTH, languages="C CXX", files=BOTH
    )
    result = tool("build", "--preset", name, cwd=project)
    assert (result.status, notices(result.err)) == (0, [])
    assert not cmake_lines(result.err)[0].startswith("env ")
    assert read_cache(project / f"build/{name}")["CMAKE_CXX_FLAGS"] == ""


@pytest.mark.scenario("build", "Folder of plain CMake")
def test_a_folder_of_plain_cmake(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "demo", PROGRAMS_OF_BOTH, languages="C CXX", files=BOTH
    )
    made = plain_cmake(
        programs,
        project,
        "-G",
        "Ninja",
        "-DCMAKE_BUILD_TYPE=Debug",
        folder="build/asan",
    )
    assert made.returncode == 0
    for _ in range(2):  # the notice is there in every run
        result = tool("build", "--preset", "asan", "--verbose", cwd=project)
        assert (result.status, result.last) == (0, BUILT_ASAN)
        assert cmake_lines(result.err)[0] == configure_line(programs, "-B build/asan")
        assert notices(result.err) == [lacks("demo", ALL_CHECKS)]
    assert read_cache(project / "build/asan")["CMAKE_CXX_FLAGS"] == ""


@pytest.mark.scenario("build", "Flags of the project")
def test_flags_of_the_project(tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo",
        "set(CMAKE_CXX_FLAGS -Wall)\nadd_executable(demo main.cpp)\n",
        languages="CXX",
        files=BOTH,
    )
    result = tool("build", "--preset", "asan", cwd=project)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    assert notices(result.err) == [lacks("demo", ALL_CHECKS)]
    assert (project / "build/asan/demo").exists()


@pytest.mark.scenario("build", "Correction after a failure")
def test_a_correction_after_a_failure(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "demo", PROGRAMS_OF_BOTH + BROKEN, languages="C CXX", files=BOTH
    )
    assert tool("build", "--preset", "asan", "-DDEMO=ON", cwd=project).status == 1
    write_project(project, PROGRAMS_OF_BOTH, languages="C CXX")
    result = tool("build", "--preset", "asan", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    assert cmake_lines(result.err)[0] == asan_line(
        programs, f"{GCC} {FLAGS}", f"--fresh {NEW_ASAN} -DDEMO=ON"
    )
    assert notices(result.err) == [
        "the run before did not finish configuring, so its -DDEMO=ON counts again"
    ]
    cache = read_cache(project / "build/asan")
    assert (cache["DEMO"], cache["CMAKE_CXX_FLAGS"]) == ("ON", SANITIZE_CXX)


@pytest.mark.parametrize("fails", ["early", "late"])
def test_a_failure_after_the_cache_was_removed(
    fails: str, tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Otherwise the cache of the failure would look like that of an accepted folder."""
    project = write_project(
        tmp_path / "demo", PROGRAMS_OF_BOTH, languages="C CXX", files=BOTH
    )
    assert tool("build", "--preset", "asan", cwd=project).status == 0
    folder = project / "build/asan"
    (folder / "CMakeCache.txt").unlink()
    late = PROGRAMS_OF_BOTH + BROKEN
    head = "cmake_minimum_required(VERSION 3.21)\n"
    early = {"CMakeLists.txt": f"{head}{BROKEN}project(demo LANGUAGES C CXX)\n"}
    write_project(
        project, late, languages="C CXX", files=early if fails == "early" else {}
    )
    # The second one shows that the options of the first one stay.
    for options in (["-DDEMO=ON", "-DX=1"], ["-DX=2"]):
        result = tool("build", "--preset", "asan", *options, cwd=project)
        assert result.status == 1
        assert not (folder / "CMakeCache.txt").exists()
    write_project(project, PROGRAMS_OF_BOTH, languages="C CXX")
    result = tool("build", "--preset", "asan", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    assert cmake_lines(result.err)[0] == asan_line(
        programs, f"{GCC} {FLAGS}", f"{NEW_ASAN} -DDEMO=ON -DX=2"
    )
    assert notices(result.err) == [
        "the run before did not finish configuring, so its -DDEMO=ON and -DX=2 "
        "count again"
    ]
    assert notices(tool("build", "--preset", "asan", cwd=project).err) == []


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGKILL])
def test_a_stop_after_the_cache_was_removed(
    *,
    number: signal.Signals,
    start: Callable[..., subprocess.Popen[bytes]],
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """Nothing but the record can know the option, also when the tool was killed."""
    options = ("build", "--preset", "asan")
    project = write_project(tmp_path / "demo", STEP, languages="CXX")
    assert tool(*options, cwd=project).status == 0
    folder = project / "build/asan"
    (folder / "CMakeCache.txt").unlink()
    write_project(
        project,
        'message(NOTICE "waiting")\nexecute_process(COMMAND sleep 60)\n',
        languages="CXX",
    )
    process = start(*options, "-DDEMO=ON", cwd=project, stderr=subprocess.PIPE)
    assert process.stderr
    assert b"waiting\n" in iter(process.stderr.readline, b"")
    process.send_signal(number)
    process.stderr.read()  # until CMake has ended too
    process.wait()
    write_project(project, STEP, languages="CXX")
    wait_until(lambda: is_free(folder))
    result = tool(*options, "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    assert cmake_lines(result.err)[0] == asan_line(
        programs, f"{GCC} {FLAGS}", f"{NEW_ASAN} -DDEMO=ON"
    )
    assert notices(result.err) == [
        "the run before did not finish configuring, so its -DDEMO=ON counts again"
    ]


def is_free(folder: Path) -> bool:
    """Whether no run has the lock of a build folder."""
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(descriptor)
    return True


@pytest.mark.parametrize(
    ("before_project", "expected"),
    [(True, []), (False, [lacks("demo", ALL_CHECKS)])],
    ids=["no flags in the cache", "empty flags in the cache"],
)
def test_after_a_failure_of_plain_cmake(
    before_project: bool,
    expected: list[str],
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """The folder is new, but CMake takes the variables only for what the cache lacks."""
    # Without any call of project() CMake would add one of its own at the start.
    head = "cmake_minimum_required(VERSION 3.21)\n"
    lines = [BROKEN, "project(demo)\n"]
    broken = head + "".join(lines if before_project else reversed(lines))
    project = write_project(tmp_path / "demo", files={**BOTH, "CMakeLists.txt": broken})
    failed = plain_cmake(programs, project, "-G", "Ninja", folder="build/asan")
    assert failed.returncode == 1
    write_project(project, PROGRAMS_OF_BOTH, languages="C CXX")
    result = tool("build", "--preset", "asan", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    assert cmake_lines(result.err)[0].startswith(f"env {GCC} {FLAGS} ")
    assert notices(result.err) == expected


def test_flags_of_the_caller_stay(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    source = "int main() { return CALLER[1] == ' ' ? C_PART : 9; }\n"
    project = write_project(
        tmp_path / "demo",
        "add_executable(demo main.cpp part.c)\n",
        languages="C CXX",
        files={
            "main.cpp": f'extern "C" int c_part(void);\n#define C_PART c_part()\n{source}',
            "part.c": "int c_part(void) { return FROM_C; }\n",
        },
    )
    env = {
        "CFLAGS": "-DFROM_C=0",
        "CXXFLAGS": """-DCALLER='"a b"'""",
        "LDFLAGS": f"-L'{tmp_path}/more libraries'",
    }
    result = tool("build", "--preset", "asan", "--verbose", cwd=project, env=env)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    changes = (
        f"""{GCC} CFLAGS="$CFLAGS"' {SANITIZE}' """
        f"""CXXFLAGS="$CXXFLAGS"' {SANITIZE_CXX}' """
        f"""LDFLAGS="$LDFLAGS"' {SANITIZE}'"""
    )
    assert cmake_lines(result.err)[0] == asan_line(programs, changes)
    assert notices(result.err) == []
    folder = project / "build/asan"
    flags = (
        "CMAKE_C_FLAGS",
        "CMAKE_CXX_FLAGS",
        "CMAKE_EXE_LINKER_FLAGS",
    )
    cache = read_cache(folder)
    assert [cache[name] for name in flags] == [
        f"-DFROM_C=0 {SANITIZE}",
        f"""-DCALLER='"a b"' {SANITIZE_CXX}""",
        f"-L'{tmp_path}/more libraries' {SANITIZE}",
    ]
    assert subprocess.run([folder / "demo"], env={}, check=False).returncode == 0
    folder.rename(tmp_path / "first")
    paste(cmake_lines(result.err), project, env)
    assert read_cache(folder) == cache


@pytest.mark.parametrize(
    ("variables", "on_the_computer", "compilers"),
    [
        ({}, ("gcc", "g++"), f"{GCC} "),
        ({"CC": "", "CXX": "", "CFLAGS": ""}, ("gcc", "g++"), f"{GCC} "),
        ({"CC": "mine"}, ("gcc", "g++"), ""),
        ({"CXX": "mine"}, ("gcc", "g++"), ""),
        ({}, ("gcc",), ""),
        ({}, ("g++",), ""),
    ],
    ids=["none", "empty", "CC", "CXX", "no g++", "no gcc"],
)
def test_compiler_of_the_caller(
    variables: dict[str, str],
    on_the_computer: tuple[str, ...],
    compilers: str,
    *,
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """Without a language CMake needs no compiler, so these are only names."""
    path = tmp_path / "bin"
    path.mkdir()
    for name in on_the_computer:
        (path / name).symlink_to("/bin/true")
    project = write_project(tmp_path / "demo", STEP)
    env = {**variables, "PATH": str(path)}
    result = tool("build", "--preset", "asan", "--verbose", cwd=project, env=env)
    assert (result.status, result.last) == (0, BUILT_ASAN)
    assert cmake_lines(result.err)[0] == asan_line(programs, f"{compilers}{FLAGS}")
    assert notices(result.err) == []


@pytest.mark.parametrize(
    "option",
    [
        "-DCMAKE_C_COMPILER=mine",
        "-DCMAKE_CXX_COMPILER:FILEPATH=mine",
        "-DCMAKE_TOOLCHAIN_FILE=mine.cmake",
    ],
)
def test_compiler_of_an_option(
    option: str, tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Two compilers in one program would mix two versions of the sanitizers."""
    project = write_project(tmp_path / "demo", BROKEN, files={"mine.cmake": ""})
    lines = (f"{NEW_ASAN} {option}", f"--fresh {NEW_ASAN} {option}")
    for options, line in zip(([option], []), lines, strict=True):
        result = tool("build", "--preset", "asan", *options, "--verbose", cwd=project)
        assert result.status == 1
        assert cmake_lines(result.err) == [asan_line(programs, FLAGS, line)]


@pytest.mark.parametrize(
    ("properties", "missing"),
    [
        ("COMPILE_OPTIONS -fno-sanitize=all", "-fsanitize=address,undefined"),
        ("COMPILE_OPTIONS -fno-sanitize=address", "-fsanitize=address"),
        ('COMPILE_FLAGS "-fno-sanitize=undefined"', "-fsanitize=undefined"),
        (
            'COMPILE_FLAGS "-fno-sanitize=address,undefined"',
            "-fsanitize=address,undefined",
        ),
    ],
)
def test_one_file_without_the_sanitizer(
    properties: str, missing: str, tool: Tool, tmp_path: Path
) -> None:
    body = f"""\
add_executable(demo main.cpp other.cpp)
set_source_files_properties(other.cpp PROPERTIES {properties})
"""
    files = {**BOTH, "other.cpp": "int other = 1;\n"}
    project = write_project(tmp_path / "demo", body, languages="CXX", files=files)
    result = tool("build", "--preset", "asan", cwd=project)
    assert (result.status, notices(result.err)) == (0, [lacks("demo", missing)])


@pytest.mark.parametrize(
    ("languages", "body", "missing"),
    [
        (
            "CXX",
            'set(CMAKE_CXX_FLAGS "-fsanitize=address -D_GLIBCXX_ASSERTIONS")\n',
            "-fsanitize=undefined",
        ),
        (
            "CXX",
            'set(CMAKE_CXX_FLAGS "-fsanitize=undefined -D_GLIBCXX_ASSERTIONS")\n',
            "-fsanitize=address",
        ),
        (
            "CXX",
            "set(CMAKE_CXX_FLAGS -fsanitize=address,undefined)\n",
            "-D_GLIBCXX_ASSERTIONS",
        ),
        (
            "CXX",
            'set(CMAKE_CXX_FLAGS "-fsanitize=address -fsanitize=undefined '
            '-D_GLIBCXX_ASSERTIONS=1")\n',
            "",
        ),
        (
            "CXX",
            "set(CMAKE_CXX_FLAGS -fsanitize=address,undefined)\n"
            "add_compile_definitions(_GLIBCXX_ASSERTIONS)\n",
            "",
        ),
        (
            "CXX",
            "add_compile_options(-U_GLIBCXX_ASSERTIONS)\n",
            "-D_GLIBCXX_ASSERTIONS",
        ),
        (
            "CXX",
            "set(CMAKE_CXX_FLAGS -fsanitize=address,undefined)\n"
            "add_compile_definitions(_GLIBCXX_ASSERTIONS)\n"
            'add_compile_options("SHELL:-U _GLIBCXX_ASSERTIONS")\n',
            "-D_GLIBCXX_ASSERTIONS",
        ),
        (
            "CXX",
            "add_compile_options(-fno-sanitize=vptr -fno-sanitize-recover=undefined)\n",
            "",
        ),
        (
            "CXX",
            "add_compile_options(-fno-sanitize=all -fsanitize=address)\n",
            "-fsanitize=undefined",
        ),
        ("C", "set(CMAKE_C_FLAGS -fsanitize=address,undefined)\n", ""),
        ("C", "set(CMAKE_C_FLAGS -g)\n", "-fsanitize=address,undefined"),
        ("C ASM", "", ""),
    ],
    ids=[
        "no undefined",
        "no address",
        "no assertions",
        "two options and a value",
        "assertions as a definition",
        "assertions are removed again",
        "an option removes a definition",
        "single checks of undefined",
        "the later option counts",
        "C needs no assertions",
        "C without sanitizers",
        "assembler does not count",
    ],
)
def test_what_is_missing_is_named(
    languages: str, body: str, missing: str, tool: Tool, tmp_path: Path
) -> None:
    sources = {"CXX": "main.cpp", "C": "main.c", "C ASM": "main.c empty.s"}[languages]
    files = {**BOTH, "main.c": "int main(void) { return 0; }\n", "empty.s": ""}
    project = write_project(
        tmp_path / "demo",
        f"{body}add_executable(demo {sources})\n",
        languages=languages,
        files=files,
    )
    result = tool("build", "--preset", "asan", cwd=project)
    expected = [lacks("demo", missing)] if missing else []
    assert (result.status, notices(result.err)) == (0, expected)


@pytest.mark.parametrize(
    ("flags", "are_there"),
    [
        ("-D_GLIBCXX_ASSERTIONS -O2", True),
        ("-O2 -D _GLIBCXX_ASSERTIONS", True),
        ("-D_GLIBCXX_ASSERTIONS -U_GLIBCXX_ASSERTIONS", False),
        ("-D_GLIBCXX_ASSERTIONS -U _GLIBCXX_ASSERTIONS", False),
        ("-U_GLIBCXX_ASSERTIONS -D_GLIBCXX_ASSERTIONS=1", True),
        ("-U _GLIBCXX_ASSERTIONS -D _GLIBCXX_ASSERTIONS=1", True),
        # The library only looks whether it is defined, also with this value.
        ("-D_GLIBCXX_ASSERTIONS=0", True),
        ("-D_GLIBCXX_ASSERTIONS -U_GLIBCXX_ASSERTIONS_OF_MINE", True),
        ("-D _GLIBCXX_ASSERTIONS -U NDEBUG", True),
        ("-D_GLIBCXX_ASSERTIONS_OF_MINE", False),
        ("-I _GLIBCXX_ASSERTIONS -D", False),
        ("-D_GLIBCXX_ASSERTIONS -I _GLIBCXX_ASSERTIONS", True),
    ],
)
def test_the_last_word_about_the_assertions_counts(
    flags: str,
    are_there: bool,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """As GCC 13 takes it."""
    text = f"-fsanitize=address,undefined {flags}"
    model = Model(
        "Debug", "Ninja", several=False, flags={("demo", "CXX"): (text,)}, files=()
    )
    asan = Build(tmp_path, Path("build/asan"), tool_build="asan")
    report_lacking_checks(asan, model, Output())
    expected = [] if are_there else [lacks("demo", "-D_GLIBCXX_ASSERTIONS")]
    assert notices(capsys.readouterr().err) == expected


@pytest.mark.parametrize(
    ("groups", "missing"),
    [
        pytest.param(
            ["-fsanitize-recover=address,undefined"],
            "-fsanitize=address,undefined",
            id="an option that only begins alike",
        ),
        pytest.param(
            ["-fsanitize=address,undefined -DKIND=all -fno-sanitize-recover=all"],
            "",
            id="options with all that switch nothing off",
        ),
        pytest.param(
            ["-fsanitize=address,undefined,leak"], "", id="more than the checks"
        ),
        pytest.param(
            ["-fsanitize=undefined", "-fsanitize=address,undefined"],
            "-fsanitize=address",
            id="only some files of a language",
        ),
    ],
)
def test_which_flags_bring_the_sanitizers(
    groups: list[str],
    missing: str,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    texts = tuple(f"{text} -D_GLIBCXX_ASSERTIONS" for text in groups)
    model = Model(
        "Debug", "Ninja", several=False, flags={("demo", "CXX"): texts}, files=()
    )
    asan = Build(tmp_path, Path("build/asan"), tool_build="asan")
    report_lacking_checks(asan, model, Output())
    expected = [lacks("demo", missing)] if missing else []
    assert notices(capsys.readouterr().err) == expected


def test_one_target_is_named_with_what_it_lacks(tool: Tool, tmp_path: Path) -> None:
    body = """\
add_library(complete STATIC part.c)
add_library(first STATIC part.c)
target_compile_options(first PRIVATE -fno-sanitize=address)
add_library(second STATIC part.c)
target_compile_options(second PRIVATE -fno-sanitize=undefined)
"""
    project = write_project(tmp_path / "demo", body, languages="C", files=BOTH)
    result = tool("build", "--preset", "asan", cwd=project)
    expected = [lacks("first", "-fsanitize=address")]
    assert (result.status, notices(result.err)) == (0, expected)


def test_what_the_languages_of_a_target_lack(tool: Tool, tmp_path: Path) -> None:
    body = """\
set(CMAKE_C_FLAGS "-fsanitize=address")
set(CMAKE_CXX_FLAGS "-fsanitize=undefined")
"""
    project = write_project(
        tmp_path / "demo", body + PROGRAMS_OF_BOTH, languages="C CXX", files=BOTH
    )
    result = tool("build", "--preset", "asan", cwd=project)
    expected = [lacks("demo", ALL_CHECKS)]
    assert (result.status, notices(result.err)) == (0, expected)


@pytest.mark.parametrize(
    ("name", "body", "options", "found", "wanted"),
    [
        ("dev", "", ["-DCMAKE_BUILD_TYPE=Release"], "is a Release build", "Debug"),
        (
            "release",
            "set(CMAKE_BUILD_TYPE Debug)\n",
            [],
            "is a Debug build",
            "Release",
        ),
        (
            "asan",
            "set(CMAKE_BUILD_TYPE RelWithDebInfo)\n",
            [],
            "is a RelWithDebInfo build",
            "Debug",
        ),
    ],
)
def test_another_build_type_is_reported(
    name: str,
    body: str,
    options: list[str],
    found: str,
    wanted: str,
    *,
    tool: Tool,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", body + STEP)
    result = tool("build", "--preset", name, *options, cwd=project)
    expected = [other_type(f"build/{name}", found, name, wanted)]
    assert (result.status, notices(result.err)) == (0, expected)


def test_a_folder_without_a_build_type_is_reported(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    assert plain_cmake(programs, project, "-G", "Ninja").returncode == 0
    result = tool("build", cwd=project)
    expected = [other_type("build/dev", "has no build type", "dev", "Debug")]
    assert (result.status, notices(result.err)) == (0, expected)


def test_the_case_of_a_build_type_does_not_count(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "-DCMAKE_BUILD_TYPE=debug", cwd=project)
    assert (result.status, notices(result.err)) == (0, [])


@pytest.mark.parametrize("name", ["dev", "asan"])
def test_a_preset_counts_as_it_is(name: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo", PROGRAMS_OF_BOTH, languages="C CXX", files=BOTH
    )
    write_presets(
        project,
        {"name": name, "cacheVariables": {"CMAKE_BUILD_TYPE": "Release"}},
    )
    result = tool("build", "--preset", name, cwd=project)
    assert (result.status, notices(result.err)) == (0, [])
    assert "FLAGS" not in cmake_lines(result.err)[0]
    assert read_cache(project / f"build/{name}")["CMAKE_CXX_FLAGS"] == ""


def test_the_help_says_what_asan_finds(tool: Tool, tmp_path: Path) -> None:
    text = tool("build", "--help", cwd=tmp_path).out
    words = " ".join(text.split())
    assert (
        "asan (a Debug build that finds memory errors, leaks and undefined behavior)"
        in words
    )
    assert (
        "The build asan of the tool is for finding errors: a program that it has built "
        "reports memory errors, leaks, undefined behavior and wrong use of the standard "
        "library while it runs." in words
    )
    assert "devflow4qt build --preset asan" in [
        shlex.join(line.split()) for line in text.splitlines()
    ]

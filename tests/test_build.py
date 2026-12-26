"""The command `build` for the builds of the tool, started as a user starts it.

Where the commands are compared, `--verbose` is given: without it the tool asks CMake and
Ninja to print less when nobody watches.
"""

import os
import shlex
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.build import suggest
from devflow4qt.cli import build_parser
from devflow4qt.cmake import read_cache
from devflow4qt.folder import RECORD, Record, locked, read_record
from devflow4qt.output import Output
from devflow4qt.process import Command, run
from devflow4qt.programs import Program
from devflow4qt.qt import Qt
from tests.support import ISOLATED, Result, cmake_lines, fake_qt, write_project

type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

# A build step that leaves the file `built` in the build folder.
STEP: Final = "add_custom_target(step ALL COMMAND ${CMAKE_COMMAND} -E touch built)\n"
BROKEN: Final = "no_such_command()\n"
WITH_QT: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"
CONFIGURING_FAILED: Final = (
    "devflow4qt: configuring build/dev with CMake failed; "
    "correct what is reported above and run the command again"
)
BUILDING_FAILED: Final = (
    "devflow4qt: building build/dev with CMake failed; "
    "correct what is reported above and run the command again"
)
BUILT: Final = "devflow4qt: built build/dev (Debug) without Qt 6"

# Ten jobs that can run at the same time. Each one waits until as many as EXPECTED have
# started, and writes down how many are running.
JOBS: Final = {
    "CMakeLists.txt": """\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES NONE)
foreach(number RANGE 1 10)
    add_custom_target(job${number} ALL
        COMMAND sh ${CMAKE_SOURCE_DIR}/job.sh ${number})
endforeach()
""",
    "job.sh": """\
mkdir -p started running
touch "started/$1" "running/$1"
tries=0
while [ "$(ls started | wc -l)" -lt "$EXPECTED" ] && [ "$tries" -lt 200 ]; do
    sleep 0.01
    tries=$((tries + 1))
done
ls running | wc -l >> counts
sleep 0.05
rm "running/$1"
""",
}


def configure_line(programs: Mapping[str, Program], options: str) -> str:
    """Return the line that configures with these options; {ninja} is that of the tool."""
    options = options.format(ninja=programs["ninja"].path)
    return f"{programs['cmake'].path} {options}"


def plain_cmake(
    programs: Mapping[str, Program], project: Path, *options: str
) -> subprocess.CompletedProcess[str]:
    """Configure `build/dev` as a developer does without the tool."""
    return subprocess.run(
        [programs["cmake"].path, "-B", "build/dev", *options],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )


def paste(lines: list[str], project: Path, env: Mapping[str, str] = {}) -> None:
    """Run printed lines in a shell in the folder of the project."""
    subprocess.run(
        ["sh", "-e"],
        input="\n".join(lines),
        cwd=project,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=True,
    )


def most_jobs(folder: Path) -> int:
    """Return how many jobs of `JOBS` were running at the same time."""
    return max(map(int, (folder / "counts").read_text(encoding="utf-8").split()))


@pytest.mark.scenario("build", "First build")
def test_first_build(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", WITH_QT)
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    result = tool("build", cwd=project, env={"CMAKE_PREFIX_PATH": str(qt)})
    assert (result.status, result.last) == (
        0,
        f"devflow4qt: built build/dev (Debug) with Qt 6.8.3 in {qt}",
    )
    assert read_cache(project / "build/dev")["CMAKE_BUILD_TYPE"] == "Debug"
    assert (project / "build/dev/built").exists()
    assert read_record(project / "build/dev") == Record(
        project, accepted=True, qt=Qt(qt / "lib/cmake/Qt6", "6.8.3")
    )


@pytest.mark.scenario("build", "Build of the tool")
def test_a_build_of_the_tool(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "--preset", "release", cwd=project)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/release (Release) without Qt 6",
    )
    assert (project / "build/release/built").exists()
    assert [folder.name for folder in (project / "build").iterdir()] == ["release"]


def test_an_unknown_build(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "--preset", "no\nname", cwd=project)
    assert (result.status, result.last) == (
        2,
        "devflow4qt: there is no build 'no\\nname'; choose one of dev, release",
    )
    assert not (project / "build").exists()


@pytest.mark.scenario("build", "Nothing has changed")
def test_nothing_has_changed(tool: Tool, tmp_path: Path) -> None:
    body = """\
file(APPEND ${CMAKE_BINARY_DIR}/configured x)
add_executable(demo main.c)
"""
    project = write_project(
        tmp_path / "demo",
        body,
        languages="C",
        files={"main.c": "int main(void) { return 0; }\n"},
    )
    assert tool("build", cwd=project).status == 0
    compiled = project / "build/dev/CMakeFiles/demo.dir/main.c.o"
    before = compiled.stat().st_mtime_ns
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert (project / "build/dev/configured").read_text(encoding="utf-8") == "xx"
    assert compiled.stat().st_mtime_ns == before


@pytest.mark.scenario("build", "Changing between both ways")
def test_changing_between_both_ways(tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo",
        "add_executable(demo main.c answer.c)\n",
        languages="C",
        files={
            "main.c": "int answer(void);\nint main(void) { return answer(); }\n",
            "answer.c": "int answer(void) { return 1; }\n",
        },
    )
    first = tool("build", cwd=project)
    assert first.status == 0
    objects = project / "build/dev/CMakeFiles/demo.dir"

    def times() -> list[int]:
        names = ("main.c.o", "answer.c.o")
        return [(objects / name).stat().st_mtime_ns for name in names]

    built = times()
    paste(cmake_lines(first.err), project)
    assert times() == built
    (project / "answer.c").write_text(
        "int answer(void) { return 7; }\n", encoding="utf-8"
    )
    assert tool("build", cwd=project).status == 0
    main, answer = times()
    assert main == built[0]
    assert answer != built[1]
    demo = subprocess.run([project / "build/dev/demo"], check=False)
    assert demo.returncode == 7


@pytest.mark.scenario("build", "Error in CMakeLists.txt")
def test_an_error_in_cmakelists(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP + BROKEN)
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (1, CONFIGURING_FAILED)
    assert 'Unknown CMake command "no_such_command".' in result.err
    assert len(cmake_lines(result.err)) == 1  # nothing was built
    assert not (project / "build/dev/built").exists()


@pytest.mark.scenario("build", "Option of a project")
def test_an_option_of_a_project(tool: Tool, tmp_path: Path) -> None:
    body = f"""\
option(DEMO_BUILD_EXAMPLES "Build the example")
if(DEMO_BUILD_EXAMPLES)
    {STEP}
endif()
"""
    project = write_project(tmp_path / "demo", body)
    example = project / "build/dev/built"
    assert tool("build", "-DDEMO_BUILD_EXAMPLES=ON", cwd=project).status == 0
    example.unlink()
    assert tool("build", cwd=project).status == 0
    assert example.exists()


@pytest.mark.parametrize(
    "options",
    [
        ["-DA=1", "-D", "B:BOOL=ON", '-DC=x y="z";\'', "-DD="],
        ["-DA=0", "-DA=1", "-DB:BOOL=ON", "-DB=ON", '-DC=x y="z";\'', "-DD="],
    ],
    ids=["once", "the later one counts"],
)
def test_variables_are_handed_over(
    options: list[str], tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    assert tool("build", *options, cwd=project).status == 0
    cache = read_cache(project / "build/dev")
    assert {name: cache[name] for name in "ABCD"} == {
        "A": "1",
        "B": "ON",
        "C": 'x y="z";\'',
        "D": "",
    }


@pytest.mark.scenario("build", "Misspelled option")
def test_a_misspelled_option(tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo", f'option(DEMO_BUILD_EXAMPLES "Build the example")\n{STEP}'
    )
    result = tool("build", "-DDEMO_BUILD_EXAMPLE=ON", cwd=project)
    assert result.status == 0
    lines = result.err.splitlines()
    warning = lines.index(
        "  Manually-specified variables were not used by the project:"
    )
    assert "    DEMO_BUILD_EXAMPLE" in lines[warning:]


@pytest.mark.parametrize("value", ["DEMO", "", "=ON", ":BOOL=ON"])
@pytest.mark.scenario("build", "Not a variable")
def test_not_a_variable(value: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "-D", value, cwd=project)
    assert (result.status, result.last) == (
        2,
        f"devflow4qt: argument -D: it has to be NAME=VALUE, not {value!r}; "
        "see devflow4qt build --help",
    )
    assert not (project / "build").exists()


@pytest.mark.parametrize(
    "search", ["find_package(Qt6 QUIET)", "find_package(QT NAMES Qt6 Qt5 REQUIRED)"]
)
@pytest.mark.scenario("build", "Built without Qt 6")
def test_built_without_qt_6(search: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", f"{ISOLATED}{search}\n{STEP}")
    write_project(
        tmp_path / "qt5",
        files={
            "lib/cmake/Qt5/Qt5Config.cmake": "",
            "lib/cmake/Qt5/Qt5ConfigVersion.cmake": 'set(PACKAGE_VERSION "5.15.13")\n',
        },
    )
    result = tool(
        "build", cwd=project, env={"CMAKE_PREFIX_PATH": str(tmp_path / "qt5")}
    )
    assert (result.status, result.last) == (0, BUILT)
    assert (project / "build/dev/built").exists()
    assert read_record(project / "build/dev") == Record(project, accepted=True)


@pytest.mark.scenario("build", "Build type of the project")
def test_the_build_type_of_the_project(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    own = write_project(tmp_path / "own", f"set(CMAKE_BUILD_TYPE Release)\n{STEP}")
    result = tool("build", cwd=own)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/dev (Release) without Qt 6",
    )
    none = write_project(tmp_path / "none", STEP)
    assert plain_cmake(programs, none, "-G", "Ninja").returncode == 0
    result = tool("build", cwd=none)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/dev (no build type) without Qt 6",
    )


@pytest.mark.scenario("cli", "Unknown command")
def test_an_unknown_command(tool: Tool, tmp_path: Path) -> None:
    result = tool("compile", cwd=tmp_path)
    assert result.status == 2
    # Python 3.14 names the choices without quotes.
    assert result.last.replace("'", "") == (
        "devflow4qt: argument COMMAND: invalid choice: compile (choose from build); "
        "see devflow4qt --help"
    )


@pytest.mark.scenario("cli", "Shortened option")
def test_a_shortened_option(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "--dry", cwd=project)
    assert (result.status, result.last) == (
        2,
        "devflow4qt: unrecognized arguments: --dry (did you mean --dry-run?); "
        "see devflow4qt build --help",
    )
    assert not (project / "build").exists()


@pytest.mark.scenario("cli", "Error in the code")
@pytest.mark.scenario("cli", "Failed program")
def test_an_error_in_the_code(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    source = "int main(void) { return no_such_name; }\n"
    project = write_project(
        tmp_path / "demo",
        "add_executable(demo main.c)\n",
        languages="C",
        files={"main.c": source},
    )
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (1, BUILDING_FAILED)
    assert source.strip() in result.out  # the compiler shows the line
    # The folder was accepted before the build, so it is not set up again.
    lines = cmake_lines(tool("build", "--verbose", cwd=project).err)
    assert lines[0] == configure_line(programs, "-B build/dev")


@pytest.mark.parametrize(("options", "most"), [(["-j", "2"], 2), ([], 8)])
@pytest.mark.scenario("cli", "Option and variable")
def test_the_option_for_jobs_wins_over_the_variable(
    options: list[str], most: int, tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", files=JOBS)
    env = {"CMAKE_BUILD_PARALLEL_LEVEL": "8", "EXPECTED": str(most)}
    assert tool("build", *options, cwd=project, env=env).status == 0
    assert most_jobs(project / "build/dev") == most


@pytest.mark.scenario("cli", "Wrong number")
def test_a_wrong_number_of_jobs(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "--jobs", "0", cwd=project)
    assert (result.status, result.last) == (
        2,
        "devflow4qt: argument -j/--jobs: N has to be a number of 1 or more, not '0'; "
        "see devflow4qt build --help",
    )
    assert not (project / "build").exists()


@pytest.mark.scenario("cli", "Copying a command")
def test_copying_the_commands(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", files=JOBS)
    folder = project / "build/dev"
    env = {"EXPECTED": "2"}
    result = tool("build", "--jobs", "2", "-DA=x 'y'", cwd=project, env=env)
    assert result.status == 0
    cache = read_cache(folder)
    assert (cache["A"], most_jobs(folder)) == ("x 'y'", 2)
    folder.rename(tmp_path / "first")
    paste(cmake_lines(result.err), project, env)
    assert read_cache(folder) == cache  # also the path of each program
    assert most_jobs(folder) == 2


@pytest.mark.scenario("cli", "Reading through a pipe")
def test_reading_through_a_pipe(start: Start, tmp_path: Path) -> None:
    body = """\
message(NOTICE "configuring")
add_custom_target(step ALL COMMAND ${CMAKE_COMMAND} -E echo building)
"""
    project = write_project(tmp_path / "demo", body)
    process = start(
        "build", cwd=project, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    output = process.communicate(timeout=30)[0].decode()
    assert process.returncode == 0
    configure, build = cmake_lines(output)
    expected = [configure, "configuring", build, "building", BUILT]
    assert [line for line in output.splitlines() if line in expected] == expected


NEW: Final = (
    "-B build/dev -G Ninja -DCMAKE_MAKE_PROGRAM={ninja} "
    "-DCMAKE_BUILD_TYPE=Debug -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON"
)


def test_the_commands_of_a_new_folder(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "-DA=1", "-D", "B=x y", "-j", "3", "--verbose", cwd=project)
    assert cmake_lines(result.err) == [
        configure_line(programs, f"{NEW} -DA=1 '-DB=x y'"),
        f"{programs['cmake'].path} --build build/dev -j 3",
    ]


def test_the_commands_of_an_existing_folder(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    assert tool("build", "-DA=1", cwd=project).status == 0
    for option in ([], ["-DB=2"]):
        result = tool("build", *option, "--verbose", cwd=project)
        assert result.status == 0
        assert cmake_lines(result.err) == [
            configure_line(programs, " ".join(["-B build/dev", *option])),
            f"{programs['cmake'].path} --build build/dev",
        ]


@pytest.mark.parametrize(
    ("given", "settings"),
    [
        ("-DCMAKE_BUILD_TYPE=", NEW),
        (
            "-DCMAKE_BUILD_TYPE:STRING=Release",
            NEW.replace(" -DCMAKE_BUILD_TYPE=Debug", ""),
        ),
        (
            "-DCMAKE_INSTALL_RPATH_USE_LINK_PATH=OFF",
            NEW.replace(" -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON", ""),
        ),
        (
            "-DCMAKE_MAKE_PROGRAM={ninja}",
            NEW.replace(" -DCMAKE_MAKE_PROGRAM={ninja}", ""),
        ),
        ("-DCMAKE_GENERATOR=Ninja", NEW.replace(" -G Ninja", "")),
        (
            "'-DCMAKE_GENERATOR=Unix Makefiles'",
            NEW.replace(" -G Ninja -DCMAKE_MAKE_PROGRAM={ninja}", ""),
        ),
    ],
)
def test_a_setting_of_the_user_replaces_that_of_the_tool(
    given: str,
    settings: str,
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    option = shlex.split(given.format(ninja=programs["ninja"].path))
    result = tool("build", *option, "--verbose", cwd=project)
    assert result.status == 0
    assert cmake_lines(result.err)[0] == configure_line(programs, f"{settings} {given}")


def test_settings_that_are_there_stay(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    options = ("-DCMAKE_BUILD_TYPE=Release", "-DA=1", "-DB=x=1")
    assert tool("build", *options, cwd=project).status == 1
    settings = NEW.replace(" -DCMAKE_BUILD_TYPE=Debug", "")
    retry = configure_line(
        programs, f"--fresh {settings} -DCMAKE_BUILD_TYPE=Release -DA=1 -DB:STRING=2"
    )
    result = tool("build", "-DB:STRING=2", "--verbose", cwd=project)
    assert (result.status, cmake_lines(result.err)) == (1, [retry])
    folder = project / "build/dev"
    assert read_record(folder) == Record(
        project,
        accepted=False,
        defines=("CMAKE_BUILD_TYPE=Release", "A=1", "B:STRING=2"),
        cache_time=(folder / "CMakeCache.txt").stat().st_mtime_ns,
    )
    write_project(project, STEP)
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/dev (Release) without Qt 6",
    )
    assert cmake_lines(result.err)[0] == retry
    assert read_record(folder) == Record(project, accepted=True)


def test_a_retry_forgets_the_cache(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", f"set(FOUND old CACHE PATH x)\n{BROKEN}")
    assert tool("build", cwd=project).status == 1
    write_project(project, f"set(FOUND new CACHE PATH x)\n{STEP}")
    assert tool("build", cwd=project).status == 0
    assert read_cache(project / "build/dev")["FOUND"] == "new"


def test_a_retry_after_the_cache_was_removed(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    assert tool("build", "-DA=1", cwd=project).status == 1
    (project / "build/dev/CMakeCache.txt").unlink()
    write_project(project, STEP)
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert cmake_lines(result.err)[0] == configure_line(
        programs, f"--fresh {NEW} -DA=1"
    )


def test_the_record_while_cmake_runs(tool: Tool, tmp_path: Path) -> None:
    """A run that is killed leaves this record, so the next one can use the folder."""
    project = tmp_path / "demo"
    record = project / "build/dev" / RECORD
    seen = project / "seen"
    copy = f'file(COPY_FILE "${{CMAKE_BINARY_DIR}}/{RECORD}" "{seen}")\n'
    write_project(project, f'{copy}execute_process(COMMAND sh -c "kill -9 $PPID")\n')
    result = tool("build", "-DA=1", cwd=project)
    assert (result.status, result.last) == (1, CONFIGURING_FAILED)
    # CMake has left no cache.
    assert read_record(record.parent) == Record(
        project, accepted=False, defines=("A=1",)
    )
    assert seen.read_bytes() == record.read_bytes()
    write_project(project, BROKEN)
    assert tool("build", cwd=project).status == 1
    after_a_failure = record.read_bytes()
    write_project(project, copy + STEP)
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert seen.read_bytes() == after_a_failure
    assert read_cache(record.parent)["A"] == "1"


def test_an_accepted_folder_without_a_cache(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    assert tool("build", cwd=project).status == 0
    (project / "build/dev/CMakeCache.txt").unlink()
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert cmake_lines(result.err)[0] == configure_line(programs, NEW)


def test_an_accepted_folder_stays_accepted_after_a_failure(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    assert tool("build", cwd=project).status == 0
    write_project(project, BROKEN)
    assert tool("build", "-DA=1", cwd=project).status == 1
    assert read_record(project / "build/dev") == Record(project, accepted=True)
    write_project(project, STEP)
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert cmake_lines(result.err)[0] == configure_line(programs, "-B build/dev")
    assert read_cache(project / "build/dev")["A"] == "1"


def test_a_folder_of_plain_cmake(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    options = ("-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release")
    assert plain_cmake(programs, project, *options).returncode == 0
    write_project(project, BROKEN)
    assert tool("build", cwd=project).status == 1
    assert read_record(project / "build/dev") is None
    write_project(project, STEP)
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/dev (Release) without Qt 6",
    )
    assert cmake_lines(result.err)[0] == configure_line(programs, "-B build/dev")
    assert read_record(project / "build/dev") == Record(project, accepted=True)


def test_after_a_failure_of_plain_cmake(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """With a language, CMake writes an empty build type into the cache."""
    project = write_project(tmp_path / "demo", BROKEN, languages="CXX")
    failed = plain_cmake(programs, project, "-G", "Unix Makefiles", "-DX=1")
    assert failed.returncode == 1
    assert read_cache(project / "build/dev")["CMAKE_BUILD_TYPE"] == ""
    write_project(project, STEP, languages="CXX")
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert cmake_lines(result.err)[0] == configure_line(
        programs,
        "-B build/dev -DCMAKE_BUILD_TYPE=Debug -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON",
    )
    cache = read_cache(project / "build/dev")
    assert (cache["CMAKE_GENERATOR"], cache["X"]) == ("Unix Makefiles", "1")


def test_plain_cmake_between_two_failures(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    folder = project / "build/dev"
    assert tool("build", "-DA=1", "-DB=1", cwd=project).status == 1
    after_the_first = (folder / "CMakeCache.txt").stat().st_mtime_ns
    assert plain_cmake(programs, project, "-DB=2", "-DX=1").returncode == 1
    assert tool("build", "-DC=1", cwd=project).status == 1
    # The time of the last cache would tell the next run that nobody has changed it.
    assert read_record(folder) == Record(
        project,
        accepted=False,
        defines=("A=1", "B=1", "C=1"),
        cache_time=after_the_first,
    )
    write_project(project, STEP)
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert cmake_lines(result.err)[0] == configure_line(programs, "-B build/dev")
    cache = read_cache(folder)
    assert [cache[name] for name in "ABCX"] == ["1", "2", "1", "1"]


@pytest.mark.parametrize("fails_first", [False, True])
def test_a_ninja_that_is_gone(
    fails_first: bool,  # so the folder is new in the second run
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", BROKEN if fails_first else STEP)
    ninja = tmp_path / "ninja"
    ninja.symlink_to(programs["ninja"].path)
    options = ("-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}", "-DX=1")
    assert plain_cmake(programs, project, *options).returncode == int(fails_first)
    write_project(project, STEP)
    assert tool("build", cwd=project).status == 0
    assert read_cache(project / "build/dev")["CMAKE_MAKE_PROGRAM"] == str(ninja)
    ninja.unlink()
    that_of_the_tool = f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}"
    for given in ([], [that_of_the_tool]):
        plain_cmake(programs, project, f"-DCMAKE_MAKE_PROGRAM={ninja}")
        result = tool("build", *given, "--verbose", cwd=project)
        assert result.status == 0
        assert cmake_lines(result.err)[0] == configure_line(
            programs, f"-B build/dev {that_of_the_tool}"
        )


def test_a_folder_in_use(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    with locked(project / "build/dev", Output()):
        result = tool("build", cwd=project)
    assert result.status == 1
    assert f"the folder {project / 'build/dev'} is in use by another run" in result.last
    assert list((project / "build/dev").iterdir()) == []


def test_every_program_gets_the_lock(
    tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Only so the folder stays in use when the tool is killed and they still run."""
    project = write_project(tmp_path / "demo", STEP)
    locked_folders = []

    def watched_run(command: Command, output: Output, *, lock: int) -> int:
        locked_folders.append(Path(f"/proc/self/fd/{lock}").readlink())
        return run(command, output, lock=lock)

    monkeypatch.setattr("devflow4qt.build.run", watched_run)
    assert tool("build", cwd=project).status == 0
    assert locked_folders == [project / "build/dev"] * 2


@pytest.mark.parametrize(
    ("given", "changes", "text"),
    [
        ([], {}, ""),
        (["--preset", "dev", "--dry-run"], {}, ""),
        (
            [
                *("--project", "../a b", "--preset", "release", "-j2", "--verbose"),
                *("-D", "A=x y", "-DB:BOOL=ON"),
            ],
            {},
            " --project '../a b' --preset release '-DA=x y' -DB:BOOL=ON --jobs 2"
            " --verbose",
        ),
        (["--preset", "release", "-j2"], {"preset": "dev", "jobs": 3}, " --jobs 3"),
    ],
)
def test_a_suggested_command(
    given: list[str], changes: dict[str, object], text: str
) -> None:
    arguments = build_parser().parse_args(["build", *given])
    assert suggest(arguments, **changes) == f"devflow4qt build{text}"


def test_the_help_has_the_command_and_its_options(tool: Tool, tmp_path: Path) -> None:
    overview = tool("--help", cwd=tmp_path)
    assert "    build     configure the project and build it\n" in overview.out
    of_the_command = tool("build", "--help", cwd=tmp_path)
    assert "\n  --preset NAME " in of_the_command.out
    assert "\n  -D NAME=VALUE " in of_the_command.out
    assert "\n  --project FOLDER " in of_the_command.out

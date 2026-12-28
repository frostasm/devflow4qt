"""Projects, stand-ins for Qt and runs of CMake for the tests."""

import json
import os
import platform
import re
import select
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Generator, Mapping, Sequence
from io import FileIO
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from devflow4qt.cmake import is_not_found, read_cache
from devflow4qt.output import COMMAND
from devflow4qt.programs import CLANG_TIDY, Program
from tests.processes import LIMIT_S

# For a test that takes a permission away: root has it all the same.
not_as_root: Final = pytest.mark.skipif(
    os.geteuid() == 0, reason="root reads every file"
)
# The clang++ of this computer; empty without one.
CLANG: Final = next(
    filter(None, map(shutil.which, ("clang++", "clang++-20", "clang++-18"))), ""
)

# A build step that leaves the file `built` in the build folder.
STEP: Final = "add_custom_target(step ALL COMMAND ${CMAKE_COMMAND} -E touch built)\n"
# Makes its standard input the controlling terminal, as a terminal window does for what
# it starts, and runs a program in it.
ON_TERMINAL: Final = (
    sys.executable,
    "-c",
    "import os, sys\nos.login_tty(0)\nos.execvp(sys.argv[1], sys.argv[1:])",
)
CTRL_C: Final = b"\x03"
# A line at which configuring fails.
BROKEN: Final = "no_such_command()\n"
# Somebody puts a folder with a file into the place of the build folder while CMake runs.
EXCHANGE: Final = """\
file(RENAME "${CMAKE_BINARY_DIR}" "${CMAKE_SOURCE_DIR}/moved")
file(WRITE "${CMAKE_BINARY_DIR}/notes.txt" "mine")
"""
# The options that configure `build/dev` when it is new; {ninja} is that of the tool.
NEW: Final = (
    "-B build/dev -G Ninja -DCMAKE_MAKE_PROGRAM={ninja} "
    "-DCMAKE_BUILD_TYPE=Debug -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON"
)
# The last line after `dev` of a project without Qt.
BUILT: Final = "devflow4qt: built build/dev (Debug) without Qt 6"

# The folder of a version in ~/Qt for this computer.
KIT: Final = "gcc_arm64" if platform.machine() in ("aarch64", "arm64") else "gcc_64"
# The variable with the folders where CMake looks for packages.
PREFIXES: Final = "CMAKE_PREFIX_PATH"

# CMake code in front of find_package() that hides the Qt of this computer.
ISOLATED: Final = """\
set(CMAKE_FIND_USE_CMAKE_SYSTEM_PATH FALSE)
set(CMAKE_FIND_USE_SYSTEM_ENVIRONMENT_PATH FALSE)
"""

# The files of a stand-in for Qt. The version is compared as the real one does it.
_VERSION_IMPL: Final = """\
set(PACKAGE_VERSION "@VERSION@")
if(PACKAGE_VERSION VERSION_LESS PACKAGE_FIND_VERSION)
    set(PACKAGE_VERSION_COMPATIBLE FALSE)
else()
    set(PACKAGE_VERSION_COMPATIBLE TRUE)
    if(PACKAGE_FIND_VERSION STREQUAL PACKAGE_VERSION)
        set(PACKAGE_VERSION_EXACT TRUE)
    endif()
endif()
"""
_VERSION_FILE: Final = (
    'include("${CMAKE_CURRENT_LIST_DIR}/@PACKAGE@ConfigVersionImpl.cmake")\n'
)
# It reads Qt6_FIND_COMPONENTS, as the real one does: in find_package(QT NAMES ...)
# the components are in QT_FIND_COMPONENTS, so they are not looked for there.
_QT_CONFIG: Final = """\
get_filename_component(_qt_cmake_dir "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
set(_qt_quiet "")
if(Qt6_FIND_QUIETLY)
    set(_qt_quiet QUIET)
endif()
foreach(module ${Qt6_FIND_COMPONENTS})
    if(NOT Qt6${module}_FOUND)
        find_package(Qt6${module} ${Qt6_FIND_VERSION} ${_qt_quiet}
            PATHS ${_qt_cmake_dir} NO_DEFAULT_PATH)
    endif()
    if(NOT Qt6${module}_FOUND)
        if(Qt6_FIND_REQUIRED_${module})
            set(Qt6_FOUND FALSE)
            set(Qt6_NOT_FOUND_MESSAGE
                "Failed to find required Qt component \\"${module}\\".")
            break()
        elseif(NOT Qt6_FIND_QUIETLY)
            message(WARNING "Failed to find optional Qt component \\"${module}\\".")
        endif()
    endif()
endforeach()
"""
# What a module with tools has: like the real one it looks for them in the folder of its
# Qt only after all the places that CMake knows.
_TOOLS_SEARCH: Final = """\
find_package(@PACKAGE@Tools @VERSION@ REQUIRED PATHS "${CMAKE_CURRENT_LIST_DIR}/..")
"""
# A printed command that starts CMake, with or without changed variables.
_CMAKE_LINE: Final = re.compile(r"(?:env .* )?\S+/cmake .*")
_CTEST_LINE: Final = re.compile(r"(?:env .* )?\S+/ctest .*")

# CMake code for `noted_test(NAME [PROPERTY VALUE]...)`: a test that passes and writes down
# that it has run, for `ran()`.
NOTED_TESTS: Final = r"""
enable_testing()
function(noted_test name)
    add_test(NAME "${name}" COMMAND sh -c "printf '%s\\n' \"$1\" >>ran" sh "${name}"
        WORKING_DIRECTORY "${CMAKE_BINARY_DIR}")
    if(ARGN)
        set_tests_properties("${name}" PROPERTIES ${ARGN})
    endif()
endfunction()
"""

# The source of a program for a project that tells how it was started, for `told_start()`.
TELLS: Final = (
    Path(__file__)
    .with_name("data")
    .joinpath("tell_start.c")
    .read_text(encoding="utf-8")
)


class Result(NamedTuple):
    """How a run of the tool has ended and what it has printed."""

    status: int
    out: str
    err: str

    @property
    def last(self) -> str:
        """The last line on standard error."""
        return self.err.splitlines()[-1]


class Start(NamedTuple):
    """How `tests/data/tell_start.c` was started. Bytes that are no text are escaped."""

    process: int
    arguments: list[str]  # with the program itself
    variables: dict[str, str]
    folder: str
    files: dict[int, str]  # what each open file leads to, by its number
    terminals: list[int]  # the numbers of the standard streams that are one
    ignored: set[int]  # signals, as the other two
    blocked: set[int]
    caught: set[int]


def told_start(text: str) -> Start:
    """Read what `tests/data/tell_start.c` has printed."""

    def read(letters: str) -> str:
        return os.fsdecode(letters.encode("latin-1"))

    told = json.loads(text)
    state = dict(line.split(":\t", 1) for line in told["state"].splitlines())

    def signals(name: str) -> set[int]:
        mask = int(state[name], 16)
        return {number for number in range(1, 65) if mask >> (number - 1) & 1}

    return Start(
        process=told["process"],
        arguments=read(told["arguments"]).split("\0")[:-1],
        variables=dict(
            entry.split("=", 1) for entry in read(told["variables"]).split("\0")[:-1]
        ),
        folder=read(told["folder"]),
        files={int(number): read(path) for number, path in told["files"].items()},
        terminals=told["terminals"],
        ignored=signals("SigIgn"),
        blocked=signals("SigBlk"),
        caught=signals("SigCgt"),
    )


def end(result: Result) -> tuple[int, str]:
    """Return the status and the last line of a run."""
    return result.status, result.last


def built(qt: Path, version: str = "6.8.3") -> tuple[int, str]:
    """Return the end of a run that has built `dev` with this Qt."""
    return 0, f"devflow4qt: built build/dev (Debug) with Qt {version} in {qt}"


def removes(folder: Path | str = "build/dev") -> str:
    """Return what every message says about the line that removes a build folder."""
    return f"which removes everything in {folder}, also the variables set there"


def cmake_lines(text: str) -> list[str]:
    """Return the lines of an output with which the tool has started CMake."""
    return [line for line in text.splitlines() if _CMAKE_LINE.fullmatch(line)]


def ctest_lines(text: str) -> list[str]:
    """Return the lines of an output with which the tool has started CTest."""
    return [line for line in text.splitlines() if _CTEST_LINE.fullmatch(line)]


def ran(folder: Path) -> list[str]:
    """Return the names of the tests of `NOTED_TESTS` that have run, and forget them.

    Args:
        folder: The build folder.
    """
    notes = folder / "ran"
    names = notes.read_text(encoding="utf-8").splitlines() if notes.exists() else []
    notes.unlink(missing_ok=True)
    return sorted(names)


def read_terminal(reader: int) -> Generator[bytes]:
    """Yield what a pseudo terminal gets, until its last program has ended."""
    while True:
        try:
            data = os.read(reader, 4096)
        except OSError:  # the other end is closed
            return
        yield data


def read_to_end(terminal: FileIO) -> str:
    """Return what a terminal shows until no program has it open any more."""
    shown = b""
    deadline = time.monotonic() + LIMIT_S
    while select.select([terminal], [], [], max(0, deadline - time.monotonic()))[0]:
        try:
            shown += os.read(terminal.fileno(), 65536)
        except OSError:  # EIO: the last program has closed it
            return shown.decode(errors="replace")
    raise AssertionError("a program still has the terminal open")


def notices(text: str) -> list[str]:
    """Return the notices of an output, without their mark."""
    mark = "devflow4qt: notice: "
    return [
        line.removeprefix(mark) for line in text.splitlines() if line.startswith(mark)
    ]


def configure_line(programs: Mapping[str, Program], options: str) -> str:
    """Return the line that configures with these options; {ninja} is that of the tool."""
    options = options.format(ninja=programs["ninja"].path)
    return f"{programs['cmake'].path} {options}"


def plain_cmake(
    programs: Mapping[str, Program],
    project: Path,
    *options: str,
    env: Mapping[str, str] = {},
    folder: str = "build/dev",
) -> subprocess.CompletedProcess[str]:
    """Configure a build folder as a developer does without the tool.

    The developer has a Ninja too, when this computer has none that of the tool.
    """
    env = {**os.environ, **env}
    path = f"{env['PATH']}{os.pathsep}{programs['ninja'].path.parent}"
    return subprocess.run(
        [programs["cmake"].path, "-B", folder, *options],
        cwd=project,
        env={**env, "PATH": path},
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


def run_as_user(
    line: str, folder: Path, programs_home: Path, env: Mapping[str, str] = {}
) -> None:
    """Run a line that the tool suggests in a shell, as a user pastes it."""
    paste([line], folder, {"XDG_DATA_HOME": str(programs_home), **env})


def write_pyproject(folder: Path, dev: str, more: str = "") -> None:
    """Write a `pyproject.toml` with these entries in the group `dev`."""
    _write(
        folder / "pyproject.toml",
        f'[project]\nname = "{folder.name}"\nversion = "1"\n'
        f'requires-python = ">=3.12"\n[dependency-groups]\ndev = [{dev}]\n{more}',
    )


def lock(folder: Path) -> None:
    """Make the `uv.lock`; without the network when the cache of uv is enough."""
    uv = os.environ.get("UV", "uv")
    command = [uv, "lock", "--quiet", "--python", sys.executable]
    offline = subprocess.run(
        [*command, "--offline"], cwd=folder, capture_output=True, check=False
    )
    if offline.returncode:
        subprocess.run(command, cwd=folder, check=True)


# What git refuses beside `--literal-pathspecs`, when the caller sets it.
PATHSPEC_VARIABLES: Final = ("GIT_GLOB_PATHSPECS", "GIT_ICASE_PATHSPECS")


def git(folder: Path, *arguments: str) -> None:
    """Run git without what a hook or the settings of the caller would add.

    Git tells its hooks the repository in variables, and `pre-push` runs the tests. With
    these, a test would change the index of the developer.
    """
    env = {
        name: value for name, value in os.environ.items() if not name.startswith("GIT_")
    }
    identity = ("-c", "user.name=test", "-c", "user.email=test@example.com")
    # After a commit a newer git tidies up in the background, where a look at all files of
    # the project would meet its lock.
    quiet = ("-c", "maintenance.auto=false", "-c", "gc.auto=0")
    subprocess.run(
        ["git", *identity, *quiet, *arguments],
        cwd=folder,
        env={**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        capture_output=True,
        check=True,
    )


def git_project(folder: Path, files: Mapping[str, str] = {}, body: str = "") -> Path:
    """Write a project of CMake in a git repository, all of it in the first commit.

    It needs no settings of the user and takes none, as `git()` does, which changes the
    repository further.

    Args:
        folder: The folder of the project, which is the root of the repository.
        files: As for `write_project()`.
        body: As for `write_project()`.

    Returns:
        The folder of the project.
    """
    write_project(folder, body, files=files)
    git(folder, "init", "--quiet")
    git(folder, "add", "--all")
    git(folder, "commit", "--quiet", "--message", "first")
    return folder


def contents(folder: Path) -> dict[str, bytes]:
    """Return every file and folder below a folder, each file with its content."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else b""
        for path in folder.rglob("*")
    }


def packages(project: Path) -> set[Path]:
    """Return the folders with the packages from which CMake has taken a Qt 6."""
    return {
        Path(value).parent
        for name, value in read_cache(project / "build/dev").items()
        # A part that Qt does without, such as a private module, is not there.
        if re.fullmatch(r"QT_DIR|Qt6\w*_DIR", name) and not is_not_found(value)
    }


def snapshot(root: Path) -> dict[str, tuple[int, bytes]]:
    """Return a folder and all below it, each with its time of change and its content."""
    found = {}
    for path in (root, *root.rglob("*")):
        if path.is_symlink():
            content = os.fsencode(path.readlink())
        else:
            content = path.read_bytes() if path.is_file() else b""
        found[str(path.relative_to(root))] = (path.lstat().st_mtime_ns, content)
    return found


def write_project(
    folder: Path,
    body: str = "",
    *,
    languages: str = "NONE",
    files: Mapping[str, str] = {},
) -> Path:
    """Write a project of CMake.

    Args:
        folder: The folder of the project; made when it is not there.
        body: The CMake code that follows `project()`.
        languages: The languages of `project()`.
        files: More files by their path in the project; one of them can replace
            `CMakeLists.txt`.

    Returns:
        The folder of the project.
    """
    head = (
        f"cmake_minimum_required(VERSION 3.21)\nproject(demo LANGUAGES {languages})\n"
    )
    for name, text in {"CMakeLists.txt": head + body, **files}.items():
        _write(folder / name, text)
    return folder


def write_presets(
    folder: Path,
    *presets: Mapping[str, object],
    file: str = "CMakePresets.json",
    include: Sequence[str] = (),
) -> None:
    """Write configure presets into a file, which replaces an older one.

    Args:
        folder: The folder of the project.
        presets: Each preset as it stands in the file.
        file: The path of the file in the project.
        include: The files that this one includes.
    """
    content = {"version": 6, "include": include, "configurePresets": presets}
    _write(folder / file, json.dumps(content))


def fake_qt(
    folder: Path,
    version: str,
    modules: Sequence[str] = ("Core",),
    *,
    libraries: str = "lib",
) -> Path:
    """Write a stand-in for a Qt 6 that `find_package()` takes like a real one.

    Args:
        folder: The folder of the Qt, as a user names it.
        version: The version of the Qt and of its modules.
        modules: The names of its modules, without `Qt6`. Beside `Core`, `CoreTools` is
            the package with its tools, which it needs.
        libraries: The folder in it that holds `cmake/`.

    Returns:
        The folder of the Qt.
    """
    for module in ("", *modules):
        package = f"Qt6{module}"
        config = _TOOLS_SEARCH if f"{module}Tools" in modules else ""
        config = config.replace("@PACKAGE@", package).replace("@VERSION@", version)
        files = {
            "Config.cmake": config if module else _QT_CONFIG,
            "ConfigVersion.cmake": _VERSION_FILE.replace("@PACKAGE@", package),
            "ConfigVersionImpl.cmake": _VERSION_IMPL.replace("@VERSION@", version),
        }
        for name, content in files.items():
            _write(folder / libraries / "cmake" / package / f"{package}{name}", content)
    return folder


def configure(
    programs: Mapping[str, Program], project: Path, *options: str
) -> subprocess.CompletedProcess[str]:
    """Configure a project in `build/` with the programs of the tool.

    No variable of the caller counts but `PATH`, in which the Ninja of the tool is first.
    """
    cmake, ninja = programs["cmake"].path, programs["ninja"].path
    return subprocess.run(
        [cmake, "-S", str(project), "-B", str(project / "build"), *options],
        env={"PATH": f"{ninja.parent}:{os.environ['PATH']}", "HOME": str(project)},
        capture_output=True,
        text=True,
        check=False,
    )


def with_other_tidy(home: Path, folder: Path, tidy: Program, script: str) -> Path:
    """Make a copy of the programs of the tool with a stand-in for clang-tidy.

    The stand-in answers questions about settings and options as the real one does.

    Args:
        home: The `XDG_DATA_HOME` with all programs; it stays as it is.
        folder: The new `XDG_DATA_HOME`.
        tidy: The real clang-tidy.
        script: What the stand-in does in a shell when it gets a source. `$name` is the
            name of its file, `$file` its path, and `real` looks at it with the real one.

    Returns:
        The new `XDG_DATA_HOME`.
    """
    programs = folder / COMMAND / "programs"
    programs.mkdir(parents=True)
    for program in (home / COMMAND / "programs").iterdir():
        if not program.name.startswith(f"{CLANG_TIDY}-"):
            (programs / program.name).symlink_to(program)
    path = programs / tidy.path.relative_to(home / COMMAND / "programs")
    _write(
        path,
        "#!/bin/sh\n"
        f'real() {{ {shlex.quote(str(tidy.path))} "$@"; }}\n'
        'if [ "$1" != -p ]; then real "$@"; exit; fi\n'
        'for file; do :; done\nname="${file##*/}"\n'
        f"{script}\n",
    )
    path.chmod(0o755)
    return folder


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")

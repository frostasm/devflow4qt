"""Projects, stand-ins for Qt and runs of CMake for the tests."""

import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from devflow4qt.programs import Program

# For a test that takes a permission away: root has it all the same.
not_as_root: Final = pytest.mark.skipif(
    os.geteuid() == 0, reason="root reads every file"
)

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
# A printed command that starts CMake, with or without changed variables.
_CMAKE_LINE: Final = re.compile(r"(?:env .* )?\S+/cmake .*")


class Result(NamedTuple):
    """How a run of the tool has ended and what it has printed."""

    status: int
    out: str
    err: str

    @property
    def last(self) -> str:
        """The last line on standard error."""
        return self.err.splitlines()[-1]


def cmake_lines(text: str) -> list[str]:
    """Return the lines of an output with which the tool has started CMake."""
    return [line for line in text.splitlines() if _CMAKE_LINE.fullmatch(line)]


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


def fake_qt(folder: Path, version: str, modules: Sequence[str] = ("Core",)) -> Path:
    """Write a stand-in for a Qt 6 that `find_package()` takes like a real one.

    Args:
        folder: The folder of the Qt, as a user names it.
        version: The version of the Qt and of its modules.
        modules: The names of its modules, without `Qt6`.

    Returns:
        The folder of the Qt.
    """
    for module in ("", *modules):
        package = f"Qt6{module}"
        files = {
            "Config.cmake": "" if module else _QT_CONFIG,
            "ConfigVersion.cmake": _VERSION_FILE.replace("@PACKAGE@", package),
            "ConfigVersionImpl.cmake": _VERSION_IMPL.replace("@VERSION@", version),
        }
        for name, content in files.items():
            _write(folder / "lib/cmake" / package / f"{package}{name}", content)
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


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")

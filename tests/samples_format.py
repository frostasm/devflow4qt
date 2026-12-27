"""Samples of projects for `format`, and what more than one file of its tests uses."""

import os
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

from devflow4qt.programs import CLANG_FORMAT, GERSEMI, Program, gersemi_command
from tests.support import Result, snapshot

# The fixtures `tool` and `start` of `conftest.py`, as a test takes them.
type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

# The settings that `format` looks for, one file for each formatter.
CLANG_SETTINGS: Final = "BasedOnStyle: LLVM\n"
ONLY_CLANG: Final = {".clang-format": CLANG_SETTINGS}
ONLY_GERSEMI: Final = {".gersemirc": ""}
SETTINGS: Final = {**ONLY_CLANG, **ONLY_GERSEMI}
# A file of each kind that its formatter changes, and what it makes of it.
CPP: Final = "int  a ;\n"
CPP_DONE: Final = "int a;\n"
CMAKE: Final = "SET( A   1 )\n"
CMAKE_DONE: Final = "set(A 1)\n"
# The beginning of a `CMakeLists.txt` of a project, which is formatted already.
HEAD: Final = "cmake_minimum_required(VERSION 3.21)\nproject(demo LANGUAGES NONE)\n"
LISTS: Final = HEAD + CMAKE
LISTS_DONE: Final = HEAD + CMAKE_DONE
# A root of a repository that is not a project itself.
NO_PROJECT: Final = "# The project is in a folder below.\n"

# What a user reads.
OTHER_KIND: Final = "neither C, C++ nor CMake by the name"
NOTHING_CHANGED: Final = "this dry run has changed nothing"


def write(folder: Path, files: Mapping[str, str | bytes]) -> None:
    for name, content in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        data = content.encode() if isinstance(content, str) else content
        (folder / name).write_bytes(data)


def read(folder: Path, *names: str) -> dict[str, str]:
    """Return the content of each file, with its line ends as they are."""
    return {name: (folder / name).read_bytes().decode() for name in names}


def work_tree(folder: Path) -> dict[str, tuple[int, bytes]]:
    """Return what `snapshot()` returns, without the folder of git."""
    return {
        name: found
        for name, found in snapshot(folder).items()
        if Path(name).parts[:1] != (".git",)
    }


def of_files(changed: int, looked_at: int) -> str:
    """Return `N of M files`, as a last line has it."""
    noun = "file" if looked_at == 1 else "files"
    return f"{changed} of {looked_at} {noun}"


def formatted(changed: int, looked_at: int) -> str:
    """Return the last line of a run without a failure."""
    rest = looked_at - changed
    others = f"; {rest} {'was' if rest == 1 else 'were'} formatted already"
    return (
        f"devflow4qt: formatted {of_files(changed, looked_at)}{others if rest else ''}"
    )


def refused(settings: Path, program: Program) -> str:
    """Return the last line for settings that a formatter does not accept."""
    name = program.name
    return (
        f"devflow4qt: {name} {program.version} does not accept {settings}; correct "
        "what is reported above, or choose another version: name "
        f"{name} in the group dev of pyproject.toml, and run uv lock"
    )


def not_installed(kind: str, name: str) -> str:
    """Return the notice of a dry run about a formatter that is not there."""
    return (
        f"only a real run can find out which {kind} files {name} would change, because "
        "it is not installed yet"
    )


def with_only(program: Program, folder: Path) -> dict[str, str]:
    """Return the variable for a folder of data in which one program is installed."""
    source = next(f for f in program.path.parents if f.parent.name == "programs")
    place = folder / "devflow4qt/programs" / source.name
    place.parent.mkdir(parents=True)
    place.symlink_to(source)
    return {"XDG_DATA_HOME": str(folder)}


def clang_formatted(programs: Mapping[str, Program], file: Path) -> bytes:
    """Return what clang-format itself makes of a file."""
    return subprocess.run(
        [programs[CLANG_FORMAT].path, "--", str(file)], capture_output=True, check=True
    ).stdout


def run_gersemi(
    programs: Mapping[str, Program], folder: Path, *arguments: str, text: str = ""
) -> subprocess.CompletedProcess[str]:
    """Run gersemi itself, to see what a test has prepared."""
    command = gersemi_command(programs[GERSEMI], arguments, folder)
    return subprocess.run(
        command.args,
        cwd=folder,
        env=command.environment(os.environ),
        input=text,
        capture_output=True,
        text=True,
        check=False,
    )

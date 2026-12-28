"""The build of the hook for a push: its folder, what sources need, and the second try.

The builds are real, in C++, and without Qt wherever that is enough. The code that is tested
here empties folders, so every project is below `tmp_path`, which has the current folder too.
"""

import os
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import check_folders, hook_build
from devflow4qt.check_folders import FINISHED
from devflow4qt.cmake import read_cache
from devflow4qt.compile_commands import COPY_FOLDER, Entry, for_question
from devflow4qt.hook_build import HookBuild, Made, NotMadeError, uses_module
from devflow4qt.output import (
    LostOutputError,
    Output,
    PassingError,
    Status,
    Stopped,
    ToolError,
)
from devflow4qt.process import Command, ask_bytes, run
from devflow4qt.programs import Program
from devflow4qt.suggest import Arguments
from tests.processes import (
    LIMIT_S,
    marked,
    started,
    unique_mark,
    wait_until,
)
from tests.support import (
    CLANG,
    EXCHANGE,
    ISOLATED,
    KIT,
    PREFIXES,
    cmake_lines,
    contents,
    fake_qt,
    git,
    notices,
    paste,
    plain_cmake,
    run_as_user,
    snapshot,
    write_presets,
    write_project,
)
from tests.test_real_qt import (
    Pair,
    qts,  # noqa: F401 - a fixture
)

PLACE: Final = "build/pre-push/strict-gcc"
CACHE: Final = "CMakeCache.txt"
COMMANDS: Final = "compile_commands.json"
MARK: Final = "devflow4qt: "
EMPTIES: Final = f"{MARK}empties what the last run of the hook has left:"
ONLY: Final = "only a real run can find out "
MAKE: Final = "Unix Makefiles"
# The options that configure a folder without a preset; {ninja} is that of the tool.
FORCED: Final = (
    "-G Ninja -DCMAKE_MAKE_PROGRAM={ninja} -DCMAKE_UNITY_BUILD=OFF "
    "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON --compile-no-warning-as-error"
)
NEW: Final = (
    f"-B {PLACE} -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON "
    f"{FORCED} --log-level=NOTICE"
)
ONCE_MORE: Final = f"{MARK}{PLACE} is emptied, and all is done once more, because "
CANNOT_BE_CONFIGURED: Final = f"{ONCE_MORE}the project cannot be configured with what an earlier run has left in it"


class Hook:
    """The build of the hook in a project of a test, which is the current folder."""

    def __init__(self, project: Path, capfd: pytest.CaptureFixture[str]) -> None:
        self.project = project
        self.folder = project / PLACE
        self._capfd = capfd

    def build(
        self,
        *defines: str,
        qt_path: Path | None = None,
        jobs: int | None = None,
        project: Path | None = None,
        dry_run: bool = False,
        verbose: bool = False,
    ) -> HookBuild:
        given = Arguments(
            "hook",
            project=project,
            qt_path=qt_path,
            defines=defines,
            jobs=jobs,
            names=["pre-push"],
        )
        return HookBuild(self.project, given, Output(verbose=verbose, dry_run=dry_run))

    def run[T](
        self, step: Callable[[Made], T], *defines: str, verbose: bool = False
    ) -> T:
        """Do what a push does, with a step in the place of the look."""
        build = self.build(*defines, verbose=verbose)
        assert build.plan()
        return build.run(step)

    def write(self, name: str, text: str) -> Path:
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def printed(self) -> tuple[str, str]:
        """Return what was printed since the last time."""
        out, err = self._capfd.readouterr()
        return out, err

    @property
    def is_finished(self) -> bool:
        return (self.folder / FINISHED).exists()


@pytest.fixture
def hook(
    home: Path,
    programs_home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Hook:
    """The hook in an empty project outside of a repository."""
    monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))
    monkeypatch.setenv("CMAKE_BUILD_PARALLEL_LEVEL", "2")
    # The space shows whether something splits a path.
    project = write_project(tmp_path / "the project")
    monkeypatch.chdir(project)
    return Hook(project, capfd)


def move(hook: Hook, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the folder of the project another name, and stay in it."""
    hook.project = hook.project.rename(hook.project.with_name(name))
    hook.folder = hook.project / PLACE
    monkeypatch.chdir(hook.project)


def all_is_made(made: Made) -> Made:
    """Make what the sources of a build need, as a push that changes all of them."""
    assert made.make_for(made.entries)
    return made


def nothing_is_made(made: Made) -> Made:
    return made


def of_source(made: Made, *names: str) -> list[Entry]:
    """Return the entries of sources, by the ends of their paths."""
    return [
        entry
        for name in names
        for entry in made.entries
        if str(entry.file).endswith(f"/{name}")
    ]


def files(folder: Path) -> set[str]:
    """Return the files below a folder without those of Ninja about its own work."""
    return {
        str(path.relative_to(folder))
        for path in folder.rglob("*")
        if path.is_file() and not path.name.startswith(".ninja_")
    }


def refusal(call: Callable[[], object]) -> tuple[Status, str]:
    with pytest.raises(ToolError) as error:
        call()
    return error.value.status, str(error.value)


def noted[**P, R](
    call: Callable[P, R], notes: list[Mapping[str, object]]
) -> Callable[P, R]:
    """Return a function that also notes the named arguments of each call."""

    def noting(*arguments: P.args, **options: P.kwargs) -> R:
        notes.append(options)
        return call(*arguments, **options)

    return noting


def lines_of_tool(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(MARK)]


def write(folder: Path, files: Mapping[str, str]) -> None:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")


# --- How the project is configured


def test_a_new_folder(hook: Hook, programs: Mapping[str, Program]) -> None:
    write_project(
        hook.project,
        "add_library(both STATIC a.cpp b.cpp)\n",
        languages="CXX",
        files={"a.cpp": "int a;\n", "b.cpp": "int b;\n"},
    )
    # The project sets it after the tool, as far as it is a normal variable.
    made = hook.run(nothing_is_made, "A=1")
    cmake, ninja = programs["cmake"].path, programs["ninja"].path
    options = NEW.format(ninja=ninja).replace(" -G", " -DA=1 -G")
    assert cmake_lines(hook.printed()[1]) == [f"env CC=gcc CXX=g++ {cmake} {options}"]
    assert made.build.folder == hook.folder
    assert made.build.preset is None
    assert not made.is_used_again
    assert sorted(entry.file.name for entry in made.entries) == ["a.cpp", "b.cpp"]
    assert made.described.startswith(
        f"{PLACE} (Release) without Qt 6, compiled by GCC "
    )
    # The text for the next run has no word about what does not matter for it.
    text = (hook.folder / FINISHED).read_text(encoding="utf-8")
    assert f"{PLACE} (Release) {text}" == made.described


def test_the_preset_of_the_project(hook: Hook) -> None:
    """It counts as for `check`, but for what the hook needs."""
    write_project(
        hook.project,
        "add_library(both STATIC a.cpp b.cpp)\n",
        languages="CXX",
        files={"a.cpp": "int a = KIND;\n", "b.cpp": "int b;\n"},
    )
    preset = {
        "name": "strict-gcc",
        "generator": MAKE,
        "cacheVariables": {
            "CMAKE_UNITY_BUILD": "ON",
            "CMAKE_COMPILE_WARNING_AS_ERROR": "ON",
            "CMAKE_EXPORT_COMPILE_COMMANDS": "OFF",
            "CMAKE_CXX_FLAGS": "-DKIND=2",
        },
    }
    write_presets(hook.project, preset)
    made = hook.run(nothing_is_made)
    assert sorted(entry.file.name for entry in made.entries) == ["a.cpp", "b.cpp"]
    for entry in made.entries:
        assert "-DKIND=2" in entry.arguments
        assert "-Werror" not in entry.arguments
    assert read_cache(hook.folder)["CMAKE_GENERATOR"] == "Ninja"
    assert made.build.preset is not None


def test_a_build_without_commands(hook: Hook) -> None:
    status, text = refusal(lambda: hook.run(all_is_made))
    assert status == Status.FAILED
    assert text.startswith(
        f"{hook.folder / COMMANDS} is not there, so nobody knows how "
    )


def test_the_lock(hook: Hook, monkeypatch: pytest.MonkeyPatch) -> None:
    """It is that of all pushes of the project, and every program of the run gets it."""
    write_project(hook.project, WITH_PROGRAM, languages="CXX", files=PROGRAM_FILES)
    given: list[Mapping[str, object]] = []
    monkeypatch.setattr("devflow4qt.build.run", noted(run, given))
    monkeypatch.setattr(hook_build, "ask_bytes", noted(ask_bytes, given))

    def step(made: Made) -> int:
        all_is_made(made)
        assert made.lock is not None
        assert os.path.samestat(os.fstat(made.lock), hook.folder.parent.stat())
        second = refusal(lambda: hook.run(nothing_is_made))
        assert second == (
            Status.FAILED,
            f"the hook is running in {hook.project}; wait until it has ended, and after a "
            "run that was killed until its last program has",
        )
        return made.lock

    lock = hook.run(step)
    # Configuring, two questions to Ninja, and making.
    assert [options["lock"] for options in given] == [lock] * 4


# --- The Qt

WITH_QT: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n"
# Something that is compiled, or there would be no commands.
LIBRARY: Final = "add_library(demo STATIC a.cpp)\n"
SOURCE: Final = {"a.cpp": "int a;\n"}


def test_the_qt_of_dev(
    hook: Hook, tmp_path: Path, programs: Mapping[str, Program]
) -> None:
    """With another one than in the last run nothing in the folder is worth keeping."""
    write_project(hook.project, WITH_QT + LIBRARY, languages="CXX", files=SOURCE)
    old = fake_qt(tmp_path / "qt/6.8.3", "6.8.3")
    new = fake_qt(tmp_path / "qt/6.10.1", "6.10.1")
    env = {PREFIXES: str(new)}
    assert not plain_cmake(
        programs, hook.project, env=env, folder="build/dev"
    ).returncode
    seen = []

    def step(made: Made) -> str:
        seen.append((made.is_used_again, (hook.folder / "left").exists()))
        return made.described

    assert f" with Qt 6.10.1 in {new}, compiled by " in hook.run(step)
    write(hook.folder, {"left": ""})
    assert f" with Qt 6.10.1 in {new}, compiled by " in hook.run(step)
    shutil.rmtree(hook.project / "build/dev")
    env = {PREFIXES: str(old)}
    assert not plain_cmake(
        programs, hook.project, env=env, folder="build/dev"
    ).returncode
    hook.printed()
    assert f" with Qt 6.8.3 in {old}, compiled by " in hook.run(step)
    err = hook.printed()[1]
    assert seen == [(False, False), (True, True), (False, False)]
    (why,) = (line for line in lines_of_tool(err) if line.startswith(ONCE_MORE))
    assert f"it was made with Qt 6.10.1 in {new}, compiled by " in why
    assert f", and now it is made with Qt 6.8.3 in {old}, compiled by " in why
    assert len(cmake_lines(err)) == 2
    assert hook.run(step).endswith((hook.folder / FINISHED).read_text(encoding="utf-8"))
    assert seen[-1] == (True, False)


def test_a_qt_that_is_missing(hook: Hook, home: Path) -> None:
    """The line that helps is one of `build`: later pushes take the Qt of `build/dev`."""
    write_project(hook.project, WITH_QT + LIBRARY, languages="CXX", files=SOURCE)
    qt = fake_qt(home / "Qt/6.8.3" / KIT, "6.8.3")
    build = hook.build(project=Path("../the project"))
    assert build.plan()
    status, text = refusal(lambda: build.run(nothing_is_made))
    assert status == Status.MISSING
    assert text == (
        f"CMake has found no Qt 6 for {PLACE}; build with a Qt of ~/Qt by one of the "
        "commands above, the newest first"
    )
    err = hook.printed()[1]
    offered = f"devflow4qt build --project '../the project' --qt-path {qt}"
    assert offered in err.splitlines()
    assert len(cmake_lines(err)) == 1


def gone_qt(place: str) -> str:
    """Return the message about a Qt of `build/dev` that is gone, up to what helps."""
    return f"build/dev has Qt in {place}, which is not there any more; put it back, "


def anew(options: str) -> str:
    """Return the words that make `build/dev` anew with another Qt, with their line."""
    return (
        "or build anew with another one in the place of FOLDER, which removes "
        "everything in build/dev, also the variables set there: rm -rf build/dev && "
        f"devflow4qt build{options} --qt-path FOLDER"
    )


def test_a_qt_of_dev_that_was_removed(
    hook: Hook, tmp_path: Path, programs: Mapping[str, Program], programs_home: Path
) -> None:
    """A push has no option for another one, so the line is one that helps for good."""
    write_project(hook.project, WITH_QT + LIBRARY, languages="CXX", files=SOURCE)
    qt = fake_qt(tmp_path / "qt/6.8.3", "6.8.3")
    env = {PREFIXES: str(qt)}
    answer = plain_cmake(programs, hook.project, env=env, folder="build/dev")
    assert answer.returncode == 0, answer.stderr
    shutil.rmtree(qt)
    status, text = refusal(hook.build(project=hook.project, jobs=2).plan)
    assert (status, text) == (
        Status.WRONG,
        gone_qt(str(qt)) + anew(f" --project {shlex.quote(str(hook.project))}"),
    )
    # `--qt-path` alone would be refused, because the folder keeps its Qt.
    other = fake_qt(tmp_path / "qt/6.10.1", "6.10.1")
    line = text.partition("set there: ")[2].replace("FOLDER", shlex.quote(str(other)))
    run_as_user(line, hook.project, programs_home)
    made = hook.run(lambda made: made)
    assert f"with Qt 6.10.1 in {other}, " in made.described


def test_a_qt_of_dev_that_was_removed_from_a_folder_that_has_to_stay(
    hook: Hook, tmp_path: Path, programs: Mapping[str, Program]
) -> None:
    """No line removes a folder with a file that git knows."""
    write_project(hook.project, WITH_QT + LIBRARY, languages="CXX", files=SOURCE)
    qt = fake_qt(tmp_path / "qt/6.8.3", "6.8.3")
    env = {PREFIXES: str(qt)}
    answer = plain_cmake(programs, hook.project, env=env, folder="build/dev")
    assert answer.returncode == 0, answer.stderr
    shutil.rmtree(qt)
    git(hook.project, "init", "--quiet")
    hook.write("build/dev/mine", "text")
    git(hook.project, "add", "--force", "build/dev/mine")
    assert refusal(hook.build().plan) == (
        Status.WRONG,
        gone_qt(str(qt)) + "or move that folder away and choose another one for this "
        "build: devflow4qt build --qt-path FOLDER",
    )


# --- What sources need before they are compiled

MADE_FILES: Final = """\
set(B "${CMAKE_CURRENT_BINARY_DIR}")
set(S "${CMAKE_CURRENT_SOURCE_DIR}")
function(make_file file from)
    add_custom_command(OUTPUT "${file}"
        COMMAND ${CMAKE_COMMAND} -E copy "${S}/${from}" "${file}"
        DEPENDS "${S}/${from}" VERBATIM)
endfunction()
"""
KINDS: Final = f"""\
{MADE_FILES}
include_directories("${{B}}")

add_library(plain STATIC plain.cpp)

make_file("${{B}}/command.h" one.in)
add_library(command STATIC command.cpp "sp ace.cpp" "${{B}}/command.h")

make_file("${{B}}/depends.h" one.in)
add_library(depends STATIC depends.cpp)
set_source_files_properties(depends.cpp PROPERTIES OBJECT_DEPENDS "${{B}}/depends.h")

make_file("${{B}}/inner.h" one.in)
make_file("${{B}}/whole.cpp" whole.in)
add_library(whole STATIC "${{B}}/whole.cpp" "${{B}}/inner.h")

make_file("${{S}}/beside.cpp" beside.in)
add_library(beside STATIC "${{S}}/beside.cpp")

make_file("${{B}}/interface.h" one.in)
add_custom_target(make_interface DEPENDS "${{B}}/interface.h")
add_library(headers INTERFACE)
add_dependencies(headers make_interface)
add_library(interface STATIC interface.cpp)
target_link_libraries(interface PRIVATE headers)

make_file("${{B}}/public.h" one.in)
make_file("${{B}}/private.h" one.in)
add_library(file_set STATIC file_set.cpp "${{B}}/private.h")
target_sources(file_set PUBLIC FILE_SET HEADERS BASE_DIRS "${{B}}" FILES "${{B}}/public.h")

make_file("${{B}}/other.h" one.in)
add_library(other STATIC other.cpp "${{B}}/other.h")
add_library(linked STATIC linked.cpp)
target_link_libraries(linked PRIVATE other)

make_file("${{B}}/target.h" one.in)
add_custom_target(make_target DEPENDS "${{B}}/target.h")
add_library(target STATIC target.cpp)
add_dependencies(target make_target)

add_custom_target(make_product BYPRODUCTS "${{B}}/product.h"
    COMMAND ${{CMAKE_COMMAND}} -E copy "${{S}}/one.in" "${{B}}/product.h" VERBATIM)
add_library(product STATIC product.cpp)
add_dependencies(product make_product)

add_executable(writer writer.cpp)
add_custom_command(OUTPUT written.h COMMAND writer "${{B}}/written.h" VERBATIM)
add_library(written STATIC written.cpp "${{B}}/written.h")

make_file("${{B}}/before.h" one.in)
add_library(before STATIC before.cpp "${{B}}/before.h")
target_precompile_headers(before PRIVATE <before.h>)
make_file("${{B}}/reused.h" one.in)
add_library(owner STATIC owner.cpp "${{B}}/reused.h")
target_precompile_headers(owner PRIVATE <reused.h>)
add_library(reuses STATIC reuses.cpp)
target_precompile_headers(reuses REUSE_FROM owner)

foreach(name IN ITEMS first second)
    make_file("${{B}}/${{name}}/which.h" one.in)
    add_library(${{name}} STATIC twice.cpp "${{B}}/${{name}}/which.h")
    target_include_directories(${{name}} PRIVATE "${{B}}/${{name}}")
endforeach()

add_subdirectory(sub)
"""


# With C++20 CMake lets another program of clang look for modules in the sources. Some
# systems have it in a package of its own.
needs_scan: Final = pytest.mark.skipif(
    not CLANG or not Path(CLANG).resolve().with_name("clang-scan-deps").exists(),
    reason="this computer has no clang++ with a clang-scan-deps of the same version",
)


def uses(header: str) -> str:
    return f'#include "{header}"\nint value() {{ return ONE; }}\n'


KIND_FILES: Final = {
    "one.in": "#define ONE 1\n",
    "whole.in": uses("inner.h"),
    "beside.in": "int beside;\n",
    "plain.cpp": "int plain;\n",
    "command.cpp": uses("command.h"),
    "sp ace.cpp": uses("command.h"),
    "depends.cpp": uses("depends.h"),
    "interface.cpp": uses("interface.h"),
    "file_set.cpp": '#include "public.h"\n' + uses("private.h"),
    "other.cpp": uses("other.h"),
    "linked.cpp": uses("other.h"),
    "target.cpp": uses("target.h"),
    "product.cpp": uses("product.h"),
    "written.cpp": uses("written.h"),
    "writer.cpp": """\
#include <fstream>
int main(int, char **names) { std::ofstream(names[1]) << "#define ONE 1\\n"; }
""",
    # Only the precompiled header includes something.
    "before.cpp": "int before() { return ONE; }\n",
    "owner.cpp": "int owner() { return ONE; }\n",
    "reuses.cpp": "int reuses() { return ONE; }\n",
    "twice.cpp": uses("which.h"),
    "sub/CMakeLists.txt": """\
make_file("${CMAKE_CURRENT_BINARY_DIR}/below.h" one.in)
add_library(below STATIC below.cpp "${CMAKE_CURRENT_BINARY_DIR}/below.h")
target_include_directories(below PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
""",
    "sub/one.in": "#define ONE 1\n",
    "sub/below.cpp": uses("below.h"),
}
# The files that come when a source gets what it needs, in this order. The only object is
# that of a program that writes a header.
NEEDED: Final[Mapping[str, set[str]]] = {
    "plain.cpp": set(),
    "command.cpp": {"command.h"},
    "sp ace.cpp": set(),  # it has the same target
    "depends.cpp": {"depends.h"},
    "whole.cpp": {"inner.h", "whole.cpp"},
    "beside.cpp": {"../../../beside.cpp"},
    "interface.cpp": {"interface.h"},
    "file_set.cpp": {"public.h", "private.h"},
    "linked.cpp": {"other.h"},
    "target.cpp": {"target.h"},
    "product.cpp": {"product.h"},
    "written.cpp": {"written.h", "writer", "CMakeFiles/writer.dir/writer.cpp.o"},
    "before.cpp": {"before.h"},
    "reuses.cpp": {"reused.h"},
    "twice.cpp": {"first/which.h", "second/which.h"},
    "below.cpp": {"sub/below.h"},
}


def new_files(made: Made, entries: Sequence[Entry]) -> set[str]:
    """Make what sources need, and return the files that were not there before."""
    project, folder = made.build.project, made.build.folder
    before = files(project)
    assert made.make_for(entries)
    return {os.path.relpath(project / name, folder) for name in files(project) - before}


def can_be_read(entries: Iterable[Entry]) -> bool:
    """Whether the compiler reads a source with each of its commands."""
    return all(
        subprocess.run(
            [*for_question(entry.arguments), "-fsyntax-only"],
            cwd=entry.folder,
            capture_output=True,
            check=False,
            timeout=LIMIT_S,
        ).returncode
        == 0
        for entry in entries
    )


def test_what_each_kind_of_source_needs(hook: Hook) -> None:
    write_project(hook.project, KINDS, languages="CXX", files=KIND_FILES)

    def step(made: Made) -> tuple[list[str], dict[str, set[str]], list[str]]:
        before = [name for name in NEEDED if can_be_read(of_source(made, name))]
        came = {name: new_files(made, of_source(made, name)) for name in NEEDED}
        after = [name for name in NEEDED if can_be_read(of_source(made, name))]
        return before, came, after

    before, came, after = hook.run(step)
    assert before == ["plain.cpp"]
    assert came == NEEDED
    assert after == list(NEEDED)


def test_all_at_once(hook: Hook, programs: Mapping[str, Program]) -> None:
    """One command makes it, which can be pasted, and it names each file only once."""
    write_project(hook.project, KINDS, languages="CXX", files=KIND_FILES)
    came = hook.run(lambda made: new_files(made, of_source(made, *NEEDED)))
    assert came == set().union(*NEEDED.values())
    configuring, making = cmake_lines(hook.printed()[1])
    start = f"{programs['cmake'].path} --build {PLACE} --target "
    assert making.startswith(start)
    assert making.endswith(" -- --quiet -k 20")
    names = shlex.split(making.removeprefix(start).split(" -- ")[0])
    assert len(names) == len(set(names))
    assert not [name for name in names if "plain.cpp" in name or ".gch" in name]
    shutil.rmtree(hook.folder)
    (hook.project / "beside.cpp").unlink()
    paste([configuring, making], hook.project)
    assert came <= {
        os.path.relpath(hook.project / name, hook.folder)
        for name in files(hook.project)
    }


def test_names_that_a_command_escapes(hook: Hook) -> None:
    """The name of the object is another one for Ninja than in the command itself."""
    body = f"""{MADE_FILES}
make_file("${{B}}/one.h" one.in)
add_library(names STATIC "dol$lar.cpp" "ha#sh.cpp" "per%c st.cpp" "${{B}}/one.h")
"""
    names = ("dol$lar.cpp", "ha#sh.cpp", "per%c st.cpp")
    texts = {"one.in": "#define ONE 1\n", **dict.fromkeys(names, "int a;\n")}
    write_project(hook.project, body, languages="CXX", files=texts)

    def step(made: Made) -> list[set[str]]:
        found = []
        for name in names:
            found.append(new_files(made, of_source(made, name)))
            (hook.folder / "one.h").unlink()
        return found

    assert hook.run(step) == [{"one.h"}] * 3


WITH_MODULE: Final = f"""\
cmake_minimum_required(VERSION 3.28)
project(demo LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
{MADE_FILES}
make_file("${{B}}/one.h" one.in)
add_library(demo STATIC imports.cpp plain.cpp "${{B}}/one.h")
target_include_directories(demo PRIVATE "${{B}}")
target_sources(demo PUBLIC FILE_SET CXX_MODULES FILES module.cpp)
"""
MODULE_FILES: Final = {
    "CMakeLists.txt": WITH_MODULE,
    "one.in": "#define ONE 1\n",
    "module.cpp": "export module one;\nexport int one() { return 1; }\n",
    "imports.cpp": "import one;\nint two() { return one() + 1; }\n",
    "plain.cpp": uses("one.h"),
}


@needs_scan
def test_a_module_of_the_project(hook: Hook) -> None:
    """Its file is no target of Ninja, which names it as soon as the scan was made."""
    write_project(hook.project, files=MODULE_FILES)
    names = ("imports.cpp", "module.cpp", "plain.cpp")

    def step(made: Made) -> tuple[bool, set[str], list[bool]]:
        came = new_files(made, of_source(made, *names))
        uses = [uses_module(entry) for entry in of_source(made, *names)]
        return made.is_used_again, came, uses

    for is_used_again in (False, True):
        again, came, uses = hook.run(step, f"CMAKE_CXX_COMPILER={CLANG}")
        assert again == is_used_again
        assert ("one.h" in came) == (not is_used_again)
        assert not [name for name in came if name.endswith((".o", ".a", ".pcm"))]
        assert uses == [True, True, False]


def test_a_module_of_gcc(tmp_path: Path) -> None:
    """GCC 14 is the first one for which CMake looks for modules."""
    entry = Entry(tmp_path / "a.cpp", tmp_path, ("g++",), tmp_path / "a.o")
    assert not uses_module(entry)
    write(tmp_path, {"a.o.modmap": "$root .\n"})
    assert not uses_module(entry)
    write(tmp_path, {"a.o.modmap": "$root .\none CMakeFiles/demo.dir/one.gcm\n"})
    assert uses_module(entry)


@needs_scan
def test_a_scan_for_modules(hook: Hook) -> None:
    """With C++20 the command of a source names a file that only a scan writes."""
    write_project(
        hook.project,
        "set(CMAKE_CXX_STANDARD 20)\nadd_library(demo STATIC a.cpp)\n",
        languages="CXX",
        files={
            "CMakeLists.txt": "cmake_minimum_required(VERSION 3.28)\n"
            "project(demo LANGUAGES CXX)\nset(CMAKE_CXX_STANDARD 20)\n" + LIBRARY,
            **SOURCE,
        },
    )

    def step(made: Made) -> tuple[bool, set[str], bool]:
        entries = of_source(made, "a.cpp")
        return can_be_read(entries), new_files(made, entries), can_be_read(entries)

    could_be_read, came, can_be = hook.run(step, f"CMAKE_CXX_COMPILER={CLANG}")
    assert (could_be_read, can_be) == (False, True)
    assert "CMakeFiles/demo.dir/a.cpp.o.modmap" in came
    assert not [name for name in came if name.endswith((".o", ".a", ".pcm"))]


def test_nothing_starts_without_a_source(hook: Hook) -> None:
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    assert hook.run(lambda made: made.make_for([]))
    assert len(cmake_lines(hook.printed()[1])) == 1


# A project with files that cannot be made, beside one that can.
BAD: Final = f"""{MADE_FILES}
include_directories("${{B}}")
make_file("${{B}}/good.h" one.in)
add_library(good STATIC good.cpp "${{B}}/good.h")
foreach(name IN ITEMS bad worse)
    add_custom_command(OUTPUT ${{name}}.h COMMAND ${{CMAKE_COMMAND}} -E echo "no ${{name}}"
        COMMAND ${{CMAKE_COMMAND}} -E false VERBATIM)
    add_library(${{name}} STATIC EXCLUDE_FROM_ALL ${{name}}.cpp "${{B}}/${{name}}.h")
endforeach()
"""
BAD_FILES: Final = {
    "one.in": "#define ONE 1\n",
    **{f"{name}.cpp": uses(f"{name}.h") for name in ("good", "bad", "worse")},
}


def test_files_that_cannot_be_made(hook: Hook) -> None:
    """In a new folder nothing else helps, and all that can be made is there."""
    write_project(hook.project, BAD, languages="CXX", files=BAD_FILES)
    seen = []

    def step(made: Made) -> None:
        seen.append(made.is_used_again)
        made.make_for(of_source(made, "worse.cpp", "good.cpp", "bad.cpp"))

    with pytest.raises(NotMadeError) as error:
        hook.run(step)
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        "not all files can be made that bad.cpp, good.cpp and worse.cpp need before they "
        "are compiled; correct what is reported above"
    )
    assert seen == [False]
    out, err = hook.printed()
    assert out.count("no bad\n") == out.count("no worse\n") == 1
    assert lines_of_tool(err) == []
    assert (hook.folder / "good.h").exists()
    assert not hook.is_finished


def test_files_that_only_candidates_need(hook: Hook) -> None:
    """A failure is shown and refuses nothing, however often somebody asks."""
    write_project(hook.project, BAD, languages="CXX", files=BAD_FILES)

    def step(made: Made) -> list[bool]:
        good, bad = of_source(made, "good.cpp"), of_source(made, "bad.cpp")
        together = made.make_for(good + bad, is_needed=False)
        first = hook.printed()
        assert "no bad\n" in first[0]
        assert notices(first[1]) == [
            "not all files can be made that bad.cpp and good.cpp need before they are "
            "compiled, see above; the hook goes on without that"
        ]
        (hook.folder / "good.h").unlink()
        alone = [
            made.make_for(entries, is_needed=False) for entries in (bad, good, bad)
        ]
        out, err = hook.printed()
        assert out.count("no bad\n") == 2
        assert (
            notices(err)
            == [
                "not all files can be made that bad.cpp needs before it is compiled, see "
                "above; the hook goes on without that"
            ]
            * 2
        )
        return [together, *alone, made.make_for(good)]

    assert hook.run(step) == [False, False, True, False, True]
    assert (hook.folder / "good.h").exists()
    assert hook.is_finished


def test_ninja_is_asked_once_about_a_source(
    hook: Hook, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(hook.project, BAD, languages="CXX", files=BAD_FILES)
    asked: list[Mapping[str, object]] = []
    monkeypatch.setattr(hook_build, "ask_bytes", noted(ask_bytes, asked))

    def step(made: Made) -> None:
        entries = of_source(made, "good.cpp", "bad.cpp")
        made.make_for(entries, is_needed=False)
        for entry in entries:
            made.make_for([entry], is_needed=False)
        assert len(asked) == 2  # about both objects, and about both sources

    hook.run(step)


def test_ninja_is_asked_about_each_file_once(
    hook: Hook, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also about a source that two targets have."""
    body = "add_library(one STATIC a.cpp)\nadd_library(two STATIC a.cpp)\n"
    write_project(hook.project, body, languages="CXX", files=SOURCE)
    asked: list[tuple[str, ...]] = []

    def noting(command: Command, *, lock: int | None) -> object:
        words = command.args
        asked.append(words[words.index("query") + 1 :])
        return ask_bytes(command, lock=lock)

    monkeypatch.setattr(hook_build, "ask_bytes", noting)
    hook.run(all_is_made)
    assert [sorted(names) for names in asked] == [
        ["CMakeFiles/one.dir/a.cpp.o", "CMakeFiles/two.dir/a.cpp.o"],
        [str(hook.project / "a.cpp")],
    ]


def test_a_module_is_not_made_by_itself(hook: Hook) -> None:
    """Without a compiler for modules: the files of an object are written by hand."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    # No rule makes a module here, so asking Ninja for one would fail.
    modules = ("made/one.pcm", "made/two.gcm")
    others = ("made/a.pcm.h", "made/b.gcm.txt")

    def step(made: Made) -> None:
        with (hook.folder / "build.ninja").open("a", encoding="utf-8") as file:
            file.writelines(f"build {name}: phony\n" for name in others)
            needs = " ".join((*modules, *others))
            file.write(f"build x.o: phony {hook.project / 'a.cpp'} | {needs}\n")
        hook.printed()
        assert made.make_for([made.entries[0]._replace(object=hook.folder / "x.o")])

    hook.run(step)
    making = cmake_lines(hook.printed()[1])[0]
    assert shlex.split(making.split(" --target ")[1].split(" -- ")[0]) == list(others)


def test_more_files_than_fit_in_a_command(hook: Hook) -> None:
    """All sources of a very large project are asked about for a header."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)

    def step(made: Made) -> bool:
        names = [f"{'long' * 32}/{number}.o" for number in range(20_000)]
        with (hook.folder / "build.ninja").open("a", encoding="utf-8") as file:
            file.writelines(f"build {name}: phony\n" for name in names)
        entry = made.entries[0]
        return made.make_for(
            [entry._replace(object=hook.folder / name) for name in names]
        )

    assert hook.run(step)


def unknown_object(made: Made) -> list[Entry]:
    """Return an entry whose object Ninja does not know."""
    entry = made.entries[0]
    return [entry._replace(object=entry.folder / "no/such.o")]


@pytest.mark.parametrize("is_needed", [True, False])
def test_an_object_that_ninja_does_not_know(is_needed: bool, hook: Hook) -> None:
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)

    def step(made: Made) -> bool:
        return made.make_for(unknown_object(made), is_needed=is_needed)

    said = "Ninja does not say what a.cpp needs before it is compiled"
    if is_needed:
        with pytest.raises(NotMadeError) as error:
            hook.run(step)
        assert error.value.status == Status.FAILED
        assert str(error.value) == f"{said}; see its message above"
    else:
        assert not hook.run(step)
    err = hook.printed()[1]
    assert f"/ninja -C {PLACE} -t query no/such.o\n" in err
    assert "no/such.o" in err.split("-t query no/such.o\n")[1]
    if not is_needed:
        assert notices(err) == [f"{said}, see above; the hook goes on without that"]


ANSWER: Final = """\
CMakeFiles/a.dir/a.cpp.o:
  input: CXX_COMPILER__a
    /src/a.cpp
    | a b.h
    || cmake_object_order_depends_target_a
  outputs:
    liba.a
"""


def test_the_answers_of_ninja() -> None:
    """As its source code writes them, also what CMake does not use for an object."""
    text = f"""{ANSWER}\
/src/a.cpp:
  outputs:
    CMakeFiles/a.dir/a.cpp.o
odd: name.o:
  input: rule
    |not a mark
  validations:
    checked
  outputs:
  validation for:
    another
empty.o:
  input: phony
  outputs:
"""
    names = ("CMakeFiles/a.dir/a.cpp.o", "/src/a.cpp", "odd: name.o", "empty.o")
    assert hook_build.read_query(text, names) == {
        "CMakeFiles/a.dir/a.cpp.o": (
            ("/src/a.cpp",),
            ("a b.h", "cmake_object_order_depends_target_a"),
        ),
        "/src/a.cpp": None,
        "odd: name.o": (("|not a mark",), ()),
        "empty.o": ((), ()),
    }


@pytest.mark.parametrize(
    "text",
    [
        "",
        "nothing of this kind\n",
        ANSWER.replace("  input:", "  inputs:"),
        ANSWER.replace("  outputs:", "  dyndep: x\n  outputs:"),
        ANSWER.replace("  outputs:\n    liba.a\n", ""),
        ANSWER.replace("CMakeFiles/a.dir/a.cpp.o", "another.o"),
        ANSWER.replace("    | a b.h", "   | a b.h"),
        ANSWER + ANSWER,
        ANSWER + "one line more\n",
        "one line before\n" + ANSWER,
        ANSWER.removesuffix("\n"),
    ],
)
def test_an_answer_in_another_form(text: str) -> None:
    assert hook_build.read_query(text, ["CMakeFiles/a.dir/a.cpp.o"]) is None


@pytest.mark.parametrize(("is_used_again", "is_needed"), [(True, True), (False, False)])
def test_a_ninja_that_answers_in_another_form(
    is_used_again: bool,
    is_needed: bool,
    hook: Hook,
    monkeypatch: pytest.MonkeyPatch,
    programs: Mapping[str, Program],
) -> None:
    """No such version is known. Another folder would not help."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    if is_used_again:
        hook.run(all_is_made)

    def answer(*_: object, **__: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess((), 0, b"a.o <- a.cpp\n", b"")

    monkeypatch.setattr(hook_build, "ask_bytes", answer)
    monkeypatch.setattr(hook_build, "versions_of_the_tool", lambda: {"ninja": "9.9.9"})
    seen = []

    def step(made: Made) -> None:
        seen.append(made.is_used_again)
        made.make_for(made.entries, is_needed=is_needed)

    version = programs["ninja"].version
    assert refusal(lambda: hook.run(step)) == (
        Status.FAILED,
        f"nobody knows what a.cpp needs before it is compiled, because this tool does not "
        f"understand the answer of Ninja {version}, the version of devflow4qt; name "
        f"another one, such as 9.9.9, in the group dev of pyproject.toml and run uv "
        "lock",
    )
    assert seen == [is_used_again]


# --- Real files of Qt

QT_KINDS: Final = """\
set(CMAKE_CXX_STANDARD 17)
find_package(Qt6 REQUIRED COMPONENTS DBus Qml Widgets)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTOUIC ON)
add_library(form STATIC form.cpp form.ui)
target_link_libraries(form PRIVATE Qt6::Widgets)
add_library(moc STATIC moc.cpp)
target_link_libraries(moc PRIVATE Qt6::Core)
qt_add_dbus_interface(ping ping.xml ping)
add_library(bus STATIC bus.cpp ${ping})
target_include_directories(bus PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
target_link_libraries(bus PRIVATE Qt6::DBus)
qt_add_qml_module(ui STATIC URI Demo VERSION 1.0 OUTPUT_DIRECTORY Demo
    SOURCES number.h number.cpp)
target_link_libraries(ui PRIVATE Qt6::Qml)
"""
QT_FILES: Final = {
    "form.ui": """\
<ui version="4.0"><class>Form</class><widget class="QWidget" name="Form"/></ui>
""",
    "form.cpp": '#include "ui_form.h"\nvoid form(QWidget *w) { Ui::Form().setupUi(w); }\n',
    "moc.cpp": """\
#include <QObject>
class Thing : public QObject { Q_OBJECT };
#include "moc.moc"
""",
    "ping.xml": """\
<node><interface name="org.demo.Ping"><method name="ping"/></interface></node>
""",
    "bus.cpp": '#include "ping.h"\nusing Ping = OrgDemoPingInterface;\n',
    "number.h": """\
#pragma once
#include <QObject>
#include <qqmlregistration.h>
class Number : public QObject { Q_OBJECT QML_ELEMENT };
""",
    "number.cpp": '#include "number.h"\n',
}


@pytest.mark.qt
def test_what_a_source_with_qt_needs(
    hook: Hook,
    qts: Pair,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Qt 6.10 itself cannot make a QML module in a folder with a space in its path.
    move(hook, "demo", monkeypatch)
    write_project(hook.project, QT_KINDS, languages="CXX", files=QT_FILES)
    if str(qts.new.folder) != "/usr":
        monkeypatch.setenv(PREFIXES, str(qts.new.folder))
    names = ("form.cpp", "moc.cpp", "bus.cpp", "number.cpp")
    registered = "ui_qmltyperegistrations.cpp"

    def step(made: Made) -> tuple[list[str], list[str], set[str]]:
        before = [name for name in names if can_be_read(of_source(made, name))]
        came = new_files(made, of_source(made, *names))
        after = [name for name in names if can_be_read(of_source(made, name))]
        came |= new_files(made, of_source(made, registered))
        assert can_be_read(of_source(made, registered))
        return before, after, came

    before, after, came = hook.run(step)
    assert before == ["number.cpp"]
    assert after == list(names)
    assert {"ping.h", registered, "form_autogen/include/ui_form.h"} <= came
    assert "moc_autogen/include/moc.moc" in came
    assert not [name for name in came if name.endswith((".o", ".a"))]


# --- A folder that is used again

# A program of the project writes the header, and notes that it has run.
WITH_PROGRAM: Final = """\
add_executable(writer writer.cpp)
add_custom_command(OUTPUT written.h
    COMMAND writer "${CMAKE_CURRENT_BINARY_DIR}/written.h"
    COMMAND sh -c "echo x >>ran" DEPENDS one.in writer VERBATIM)
add_library(written STATIC a.cpp "${CMAKE_CURRENT_BINARY_DIR}/written.h")
target_include_directories(written PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
"""
PROGRAM_FILES: Final = {
    "one.in": "",
    "writer.cpp": KIND_FILES["writer.cpp"],
    "a.cpp": uses("written.h"),
}


def times(hook: Hook) -> dict[str, int]:
    """Return when the program and the header were written."""
    return {
        name: (hook.folder / name).stat().st_mtime_ns
        for name in ("writer", "written.h")
    }


def test_a_second_run(hook: Hook, programs: Mapping[str, Program]) -> None:
    """What was made stays, and is made again only when what it is made of has changed."""
    write_project(hook.project, WITH_PROGRAM, languages="CXX", files=PROGRAM_FILES)
    assert not hook.run(all_is_made).is_used_again
    before = times(hook)
    hook.printed()
    made = hook.run(all_is_made)
    assert made.is_used_again
    assert times(hook) == before
    err = hook.printed()[1]
    removed = (FINISHED, CACHE, COMMANDS, ".cmake")
    folder = f"'{hook.folder}/"
    line = " ".join(["rm -rf", *(f"{folder}{name}'" for name in removed)])
    assert err.splitlines()[0] == line
    configuring = cmake_lines(err)[0]
    options = NEW.format(ninja=programs["ninja"].path)
    assert configuring.endswith(f"{programs['cmake'].path} {options}")
    hook.write("one.in", "changed")
    hook.run(all_is_made)
    after = times(hook)
    assert after["writer"] == before["writer"]
    assert after["written.h"] > before["written.h"]
    hook.write("writer.cpp", PROGRAM_FILES["writer.cpp"].replace("ONE 1", "ONE 2"))
    hook.run(all_is_made)
    assert "ONE 2" in (hook.folder / "written.h").read_text(encoding="utf-8")
    assert (hook.folder / "ran").read_text(encoding="utf-8") == "x\n" * 3


OPTION: Final = """\
option(WITH_GUI "" OFF)
add_library(demo STATIC a.cpp)
if(WITH_GUI)
    target_sources(demo PRIVATE gui.cpp)
endif()
"""


def by_an_option(hook: Hook, programs: Mapping[str, Program]) -> None:
    hook.run(all_is_made, "WITH_GUI=ON")


def by_a_default(hook: Hook, programs: Mapping[str, Program]) -> None:
    lists = hook.project / "CMakeLists.txt"
    text = lists.read_text(encoding="utf-8")
    lists.write_text(text.replace("OFF)", "ON)"), encoding="utf-8")
    hook.run(all_is_made)
    lists.write_text(text, encoding="utf-8")


def by_plain_cmake(hook: Hook, programs: Mapping[str, Program]) -> None:
    hook.run(all_is_made)
    answer = plain_cmake(programs, hook.project, "-DWITH_GUI=ON", folder=PLACE)
    assert answer.returncode == 0, answer.stderr


@pytest.mark.parametrize("prepare", [by_an_option, by_a_default, by_plain_cmake])
def test_no_value_of_before_counts(
    prepare: Callable[[Hook, Mapping[str, Program]], None],
    hook: Hook,
    programs: Mapping[str, Program],
) -> None:
    """The build is the one of a new folder."""
    texts = {"a.cpp": "int a;\n", "gui.cpp": "int gui;\n"}
    write_project(hook.project, OPTION, languages="CXX", files=texts)
    prepare(hook, programs)
    assert read_cache(hook.folder)["WITH_GUI"] == "ON"
    again = hook.run(all_is_made)
    assert again.is_used_again
    cache = read_cache(hook.folder)
    assert cache["WITH_GUI"] == "OFF"
    shutil.rmtree(hook.folder)
    new = hook.run(all_is_made)
    assert again.entries == new.entries
    assert [entry.file.name for entry in new.entries] == ["a.cpp"]
    assert cache == read_cache(hook.folder)


def test_a_list_of_commands_that_is_not_written_any_more(hook: Hook) -> None:
    """That of the run before says nothing about this one."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    assert len(hook.run(all_is_made).entries) == 1
    write_project(hook.project, languages="CXX")
    status, text = refusal(lambda: hook.run(all_is_made))
    assert status == Status.FAILED
    assert text.startswith(f"{hook.folder / COMMANDS} is not there, ")


def test_the_copy_of_the_commands_goes(hook: Hook, tmp_path: Path) -> None:
    """The look writes it anew. Of a link only the link goes."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)

    def step(made: Made) -> None:
        (made.build.folder / COPY_FOLDER).mkdir()
        write(made.build.folder / COPY_FOLDER, {COMMANDS: "[]"})

    hook.run(step)
    hook.run(step)
    shutil.rmtree(hook.folder / COPY_FOLDER)
    write(tmp_path / "outside", {"file": "mine"})
    (hook.folder / COPY_FOLDER).symlink_to(tmp_path / "outside")
    hook.run(step)
    assert contents(tmp_path / "outside") == {"file": b"mine"}


def test_the_copy_of_the_commands_goes_before_the_second_try(hook: Hook) -> None:
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    seen = []

    def step(made: Made) -> None:
        seen.append(made.is_used_again)
        (made.build.folder / COPY_FOLDER).mkdir()
        if made.is_used_again:
            made.make_for(unknown_object(made))

    hook.run(step)
    assert seen == [True, False]


@pytest.mark.skipif(not CLANG, reason="this computer has no clang")
def test_another_compiler_behind_the_same_path(
    hook: Hook, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ninja does not notice it, and would keep the program of the old one."""
    write_project(hook.project, WITH_PROGRAM, languages="CXX", files=PROGRAM_FILES)
    (tmp_path / "bin").mkdir()
    link = tmp_path / "bin/g++"
    gcc = shutil.which("g++")
    assert gcc
    link.symlink_to(gcc)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    assert "compiled by GCC " in hook.run(all_is_made).described
    link.unlink()
    link.symlink_to(CLANG)
    hook.printed()
    made = hook.run(all_is_made)
    assert "compiled by Clang " in made.described
    assert not made.is_used_again
    assert (hook.folder / "ran").read_text(encoding="utf-8") == "x\n"
    err = hook.printed()[1]
    (why,) = (line for line in lines_of_tool(err) if line.startswith(ONCE_MORE))
    assert "it was made without Qt 6, compiled by GCC " in why
    assert ", and now it is made without Qt 6, compiled by Clang " in why


# --- What removes the files of an earlier run


def test_the_mark_goes_first(hook: Hook) -> None:
    """Neither configuring nor a command of the build finds it."""
    body = f"""\
file(GLOB found "${{CMAKE_BINARY_DIR}}/{FINISHED}")
file(APPEND "${{CMAKE_BINARY_DIR}}/seen" "configuring <${{found}}>\\n")
add_custom_command(OUTPUT made.h COMMAND sh -c "ls {FINISHED} >>seen 2>/dev/null"
    COMMAND sh -c "echo making >>seen; touch made.h" DEPENDS one.in VERBATIM)
add_library(demo STATIC a.cpp made.h)
"""
    body = body.replace(">>seen 2>/dev/null", ">>seen 2>/dev/null || true")
    texts = {**SOURCE, "one.in": ""}
    write_project(hook.project, body, languages="CXX", files=texts)
    for _ in range(2):
        hook.write("one.in", "")
        hook.run(all_is_made)
        assert hook.is_finished
    seen = (hook.folder / "seen").read_text(encoding="utf-8").splitlines()
    assert seen == ["configuring <>", "making"] * 2


def test_a_run_that_ends_while_it_removes_the_settings(
    hook: Hook, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whenever that is, the next run finds a whole folder, or one without the mark."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    remove = check_folders._remove
    left = []
    for count in range(4):
        hook.run(all_is_made)
        before = files(hook.folder)
        calls = iter(range(count))

        def stopping(
            entry: os.DirEntry[str],
            folder: int,
            path: Path,
            calls: Iterable[int] = calls,
        ) -> None:
            if path.parent == hook.folder and next(iter(calls), None) is None:
                raise KeyboardInterrupt
            remove(entry, folder, path)

        with monkeypatch.context() as patch:
            patch.setattr(check_folders, "_remove", stopping)
            with pytest.raises(KeyboardInterrupt):
                hook.run(all_is_made)
        gone = before - files(hook.folder)
        left.append({name for name in gone if not name.startswith(".cmake")})
    assert left == [
        set(),
        {FINISHED},
        {FINISHED, CACHE},
        {FINISHED, CACHE, COMMANDS},
    ]
    write(hook.folder, {"left": ""})
    assert not hook.run(all_is_made).is_used_again
    assert not (hook.folder / "left").exists()


def stopped(made: Made) -> None:
    raise Stopped(signal.SIGTERM)


def test_a_run_that_was_stopped(hook: Hook) -> None:
    """Nobody knows what it has left, so the next one empties the folder."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    with pytest.raises(Stopped):
        hook.run(stopped)
    assert not hook.is_finished
    write(hook.folder, {"left": ""})
    hook.printed()
    assert not hook.run(all_is_made).is_used_again
    assert not (hook.folder / "left").exists()
    err = hook.printed()[1]
    assert err.splitlines()[0] == EMPTIES
    assert ONCE_MORE not in err


ALONE: Final = """\
import sys
from pathlib import Path
from devflow4qt.hook_build import HookBuild
from devflow4qt.output import Output
from devflow4qt.suggest import Arguments
hook = HookBuild(Path(sys.argv[1]), Arguments("hook"), Output())
assert hook.plan()
hook.run(lambda made: made.make_for(made.entries))
"""


@pytest.mark.parametrize("when", ["configuring", "making"])
@pytest.mark.parametrize("is_used_again", [True, False])
def test_a_run_that_was_killed(when: str, is_used_again: bool, hook: Hook) -> None:
    """The header is only half written then, and looks as new as it can be."""
    body = """\
if(EXISTS "${CMAKE_SOURCE_DIR}/configuring")
    file(WRITE "${CMAKE_BINARY_DIR}/begun" "")
    execute_process(COMMAND sh "${CMAKE_SOURCE_DIR}/configuring")
endif()
add_custom_command(OUTPUT made.h
    COMMAND sh "${CMAKE_SOURCE_DIR}/make.sh" DEPENDS make.sh VERBATIM)
add_library(demo STATIC a.cpp made.h)
"""
    whole = "echo whole >made.h\n"
    texts = {**SOURCE, "make.sh": whole}
    write_project(hook.project, body, languages="CXX", files=texts)
    if is_used_again:
        hook.run(all_is_made)
    with unique_mark() as mark:
        name = {"configuring": "configuring", "making": "make.sh"}[when]
        hook.write(name, f"echo half >made.h\nsleep {mark}\n")
        with started(
            sys.executable, "-c", ALONE, str(hook.project), cwd=hook.project
        ) as run:
            wait_until(lambda: any(is_sleep(number) for number in marked(mark)))
            run.kill()
            run.communicate(timeout=LIMIT_S)
        wait_until(lambda: not marked(mark))
    assert not hook.is_finished
    hook.write("make.sh", whole)
    with suppress(FileNotFoundError):
        (hook.project / "configuring").unlink()
    wait_until(lambda: not is_locked(hook))
    made = hook.run(all_is_made)
    assert not made.is_used_again
    assert (hook.folder / "made.h").read_text(encoding="utf-8") == "whole\n"


def is_sleep(number: int) -> bool:
    with suppress(OSError):
        return Path(f"/proc/{number}/comm").read_text(encoding="utf-8") == "sleep\n"
    return False


def is_locked(hook: Hook) -> bool:
    """Whether a program of the killed run still has the lock."""
    try:
        with check_folders.held(
            hook.project, Output(), place=Path(PLACE).parent, words=check_folders.HOOK
        ):
            return False
    except ToolError:
        return True


# --- The second try


def configurings(text: str) -> int:
    return sum(" -B " in line for line in cmake_lines(text))


def test_a_folder_in_which_ninja_refuses_to_work(hook: Hook) -> None:
    write_project(hook.project, WITH_PROGRAM, languages="CXX", files=PROGRAM_FILES)
    first = hook.run(all_is_made)
    log = hook.folder / ".ninja_log"
    log.unlink()
    write(log, {"file": ""})
    hook.printed()
    again = hook.run(all_is_made)
    assert not again.is_used_again
    assert again.entries == first.entries
    assert (hook.folder / "ran").read_text(encoding="utf-8") == "x\n"
    assert hook.is_finished
    err = hook.printed()[1]
    # CMake starts Ninja too, and shows what that says.
    assert lines_of_tool(err) == [CANNOT_BE_CONFIGURED, EMPTIES]
    assert configurings(err) == 2


def test_a_damaged_file_that_cmake_writes_anew(hook: Hook) -> None:
    write_project(hook.project, WITH_PROGRAM, languages="CXX", files=PROGRAM_FILES)
    hook.run(all_is_made)
    write(hook.folder, {"build.ninja": "\0damaged"})
    hook.printed()
    assert hook.run(all_is_made).is_used_again
    assert ONCE_MORE not in hook.printed()[1]


def test_a_project_that_was_moved(hook: Hook, monkeypatch: pytest.MonkeyPatch) -> None:
    """What has its old place in it is made anew."""
    body = """\
add_custom_command(OUTPUT made.h VERBATIM
    COMMAND sh -c "echo '${CMAKE_SOURCE_DIR}' >made.h")
add_library(demo STATIC a.cpp made.h)
"""
    write_project(hook.project, body, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    move(hook, "moved", monkeypatch)
    made = hook.run(all_is_made)
    assert [entry.file for entry in made.entries] == [hook.project / "a.cpp"]
    text = (hook.folder / "made.h").read_text(encoding="utf-8")
    assert text == f"{hook.project}\n"


NOT_IN_AN_OLD_FOLDER: Final = """\
if(EXISTS "${CMAKE_BINARY_DIR}/left")
    message(FATAL_ERROR "left by an earlier run")
endif()
"""


def test_a_project_that_only_a_new_folder_takes(hook: Hook) -> None:
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    write_project(hook.project, NOT_IN_AN_OLD_FOLDER + LIBRARY, languages="CXX")
    write(hook.folder, {"left": ""})
    hook.printed()
    assert not hook.run(all_is_made, verbose=True).is_used_again
    err = hook.printed()[1]
    lines = err.splitlines()
    assert configurings(err) == 2
    # The message of CMake, why there is a second try, what it does, and then this one.
    places = [
        next(n for n, line in enumerate(lines) if text in line)
        for text in (
            "left by an earlier run",
            CANNOT_BE_CONFIGURED,
            EMPTIES,
            "find '",
        )
    ]
    assert places == sorted(places)
    assert places[-1] < max(n for n, line in enumerate(lines) if " -B " in line)
    assert (
        f"{MARK}detail: configuring {PLACE} with CMake failed; correct what is reported "
        "above"
    ) in lines
    assert hook.is_finished


def test_a_project_that_cannot_be_configured(hook: Hook) -> None:
    """It is tried twice in the folder of an earlier run, and else once."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    good = (hook.project / "CMakeLists.txt").read_text(encoding="utf-8")
    hook.write("CMakeLists.txt", f"{good}no_such_command()\n")
    end = (
        Status.FAILED,
        f"configuring {PLACE} with CMake failed; correct what is reported above",
    )
    for count in (2, 1, 1):
        hook.printed()
        assert refusal(lambda: hook.run(all_is_made)) == end
        err = hook.printed()[1]
        assert configurings(err) == count
        assert (CANNOT_BE_CONFIGURED in err) == (count == 2)
        assert not hook.is_finished
    hook.write("CMakeLists.txt", good)
    assert not hook.run(all_is_made).is_used_again


def needs_a_new_folder(made: Made) -> None:
    """Fail like a file that a source needs, as long as the folder is an old one."""
    entries = made.entries
    made.make_for(unknown_object(made) if made.is_used_again else entries)


def test_a_file_that_can_only_be_made_in_a_new_folder(hook: Hook) -> None:
    """Such as when something else has its name."""
    body = """\
add_custom_command(OUTPUT made.h VERBATIM COMMAND sh -c "echo made >made.h"
    DEPENDS "${CMAKE_SOURCE_DIR}/one.in")
add_library(demo STATIC a.cpp made.h)
"""
    texts = {**SOURCE, "one.in": ""}
    write_project(hook.project, body, languages="CXX", files=texts)
    hook.run(all_is_made)
    (hook.folder / "made.h").unlink()
    write(hook.folder / "made.h", {"file": ""})
    hook.write("one.in", "changed")
    hook.printed()
    assert not hook.run(all_is_made).is_used_again
    assert (hook.folder / "made.h").read_text(encoding="utf-8") == "made\n"
    err = hook.printed()[1]
    why = "not all files can be made that a.cpp needs before it is compiled"
    assert lines_of_tool(err) == [ONCE_MORE + why, EMPTIES]


def test_an_answer_that_ninja_only_gives_in_a_new_folder(hook: Hook) -> None:
    """The step begins anew too, with the commands of the new build."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    seen: list[Made] = []

    def step(made: Made) -> str:
        seen.append(made)
        needs_a_new_folder(made)
        return "done"

    hook.printed()
    assert hook.run(step) == "done"
    assert [made.is_used_again for made in seen] == [True, False]
    err = hook.printed()[1]
    assert (
        f"{ONCE_MORE}Ninja does not say what a.cpp needs before it is compiled" in err
    )
    assert configurings(err) == 2
    assert hook.is_finished
    assert hook.run(all_is_made).is_used_again


def test_a_file_that_can_never_be_made(hook: Hook) -> None:
    write_project(hook.project, BAD, languages="CXX", files=BAD_FILES)
    hook.run(lambda made: made.make_for(of_source(made, "good.cpp")))
    seen = []

    def step(made: Made) -> None:
        seen.append(made.is_used_again)
        made.make_for(of_source(made, "bad.cpp"))

    hook.printed()
    end = (
        Status.FAILED,
        "not all files can be made that bad.cpp needs before it is compiled; correct what "
        "is reported above",
    )
    assert refusal(lambda: hook.run(step)) == end
    assert seen == [True, False]
    out, err = hook.printed()
    assert out.count("no bad\n") == 2
    why = (
        f"{ONCE_MORE}not all files can be made that bad.cpp needs before it is compiled"
    )
    assert why in lines_of_tool(err)
    assert not hook.is_finished
    assert refusal(lambda: hook.run(step)) == end
    assert seen == [True, False, False]


def test_an_error_of_another_kind_is_no_reason(hook: Hook) -> None:
    """All that was asked for is made, so the folder is as good as after a success."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    seen = []

    def step(made: Made) -> None:
        seen.append(all_is_made(made).is_used_again)
        raise ToolError("a finding", Status.WRONG)

    for _ in range(2):
        hook.printed()
        assert refusal(lambda: hook.run(step)) == (Status.WRONG, "a finding")
        assert configurings(hook.printed()[1]) == 1
    assert seen == [True, True]


def test_an_error_stays_when_the_mark_cannot_be_written(hook: Hook) -> None:
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)

    def step(made: Made) -> None:
        made.build.folder.rename(hook.project / "elsewhere")
        raise ToolError("the first error")

    assert refusal(lambda: hook.run(step))[1] == "the first error"


def test_a_folder_that_is_exchanged_while_cmake_runs(hook: Hook) -> None:
    """The next run does not take it for one of the hook, and leaves its files alone."""
    write_project(hook.project, EXCHANGE + LIBRARY, languages="CXX", files=SOURCE)
    status, text = refusal(lambda: hook.run(all_is_made))
    assert status == Status.FAILED
    assert text.startswith(
        f"{hook.folder} was changed by something else during this run"
    )
    status, text = refusal(lambda: hook.run(all_is_made))
    assert status == Status.WRONG
    assert text.startswith(f"{hook.folder} is not empty, and no devflow4qt-info.txt ")
    notes = hook.folder / "notes.txt"
    assert notes.read_text(encoding="utf-8") == "mine"


def test_a_folder_that_is_exchanged_while_it_is_cleaned(
    hook: Hook, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removing what the last run has written down can take long.

    A folder of somebody else that comes meanwhile gets no record of the hook, so no later
    run empties it.
    """
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    remove = check_folders._remove

    def exchanging(entry: os.DirEntry[str], folder: int, path: Path) -> None:
        if path == hook.folder / ".cmake":
            monkeypatch.setattr(check_folders, "_remove", remove)
            hook.folder.rename(tmp_path / "kept")
            write(hook.folder, {"notes.txt": "mine"})
        remove(entry, folder, path)

    monkeypatch.setattr(check_folders, "_remove", exchanging)
    status, text = refusal(lambda: hook.run(all_is_made))
    assert status == Status.FAILED
    assert text.startswith(
        f"{hook.folder} was changed by something else during this run"
    )
    assert contents(hook.folder) == {"notes.txt": b"mine"}
    status, text = refusal(lambda: hook.run(all_is_made))
    assert status == Status.WRONG
    assert text.startswith(f"{hook.folder} is not empty, and no devflow4qt-info.txt ")
    assert contents(hook.folder) == {"notes.txt": b"mine"}


def test_a_folder_that_goes_during_a_look(hook: Hook) -> None:
    """Without an error of its own the look is not worth anything then."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)

    def step(made: Made) -> None:
        made.build.folder.rename(hook.project / "elsewhere")

    status, text = refusal(lambda: hook.run(step))
    assert status == Status.FAILED
    assert text.startswith(
        f"{hook.folder} was changed by something else during this run"
    )


@pytest.mark.parametrize("error", [LostOutputError("lost"), PassingError("busy")])
@pytest.mark.parametrize("name", ["configure", "build_targets"])
def test_an_error_that_says_nothing_about_the_folder(
    name: str, error: ToolError, hook: Hook, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    calls = []

    def failing(*_: object, **__: object) -> None:
        calls.append(name)
        raise error

    monkeypatch.setattr(hook_build, name, failing)
    with pytest.raises(type(error)):
        hook.run(all_is_made)
    assert calls == [name]


# --- Whose the folder is


def test_a_folder_of_somebody_else(hook: Hook) -> None:
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    write(hook.folder, {"mine": "text", FINISHED: "without Qt 6, compiled by GCC 1"})
    before = snapshot(hook.project)
    status, text = refusal(lambda: hook.run(all_is_made))
    assert status == Status.WRONG
    assert text.startswith(f"{hook.folder} is not empty, and no devflow4qt-info.txt ")
    assert snapshot(hook.project) == before
    assert refusal(hook.build(dry_run=True).plan) == (status, text)
    assert snapshot(hook.project) == before


@pytest.mark.parametrize("by", ["--qt-path", "-D", "toolchain"])
def test_a_folder_with_what_the_run_needs(by: str, hook: Hook) -> None:
    write_project(hook.project, WITH_QT + LIBRARY, languages="CXX", files=SOURCE)
    hook.run(
        all_is_made, f"Qt6_DIR={fake_qt(hook.project / 'qt', '6.8.3')}/lib/cmake/Qt6"
    )
    inside = fake_qt(hook.folder / "qt", "6.8.3")
    toolchain = hook.folder / "tools.cmake"
    toolchain.touch()
    before = snapshot(hook.project)
    build = {
        "--qt-path": lambda: hook.build(qt_path=inside),
        "-D": lambda: hook.build(f"Qt6_ROOT={inside}"),
        "toolchain": lambda: hook.build(f"CMAKE_TOOLCHAIN_FILE={toolchain}"),
    }[by]()
    assert build.plan()
    status, text = refusal(lambda: build.run(all_is_made))
    assert status == Status.WRONG
    assert text.startswith(f"{hook.folder} cannot be emptied, because this run needs ")
    assert snapshot(hook.project) == before


def test_a_file_that_git_comes_to_know_during_the_first_try(hook: Hook) -> None:
    """Before the folder is emptied after all, everything is looked at once more."""
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    git(hook.project, "init", "--quiet")
    kept = {}

    def step(made: Made) -> None:
        write(made.build.folder, {"mine": "text"})
        git(hook.project, "add", "--force", f"{PLACE}/mine")
        kept.update(contents(made.build.folder))
        needs_a_new_folder(made)

    assert refusal(lambda: hook.run(step)) == (
        Status.WRONG,
        f"{hook.folder} cannot be emptied, because git knows mine in it; move that to "
        "another place with git mv",
    )
    assert contents(hook.folder) == kept


@pytest.mark.parametrize("name", ["pre-push", "strict-gcc"])
def test_a_link_in_the_place_of_a_folder(name: str, hook: Hook, tmp_path: Path) -> None:
    write_project(hook.project, LIBRARY, languages="CXX", files=SOURCE)
    hook.run(all_is_made)
    folder = next(
        path for path in (hook.folder, hook.folder.parent) if path.name == name
    )
    folder.rename(tmp_path / "outside")
    folder.symlink_to(tmp_path / "outside")
    before = snapshot(tmp_path / "outside")
    status, text = refusal(lambda: hook.run(all_is_made))
    assert status == Status.WRONG
    assert text.startswith(f"{folder} is a link, ")
    assert snapshot(tmp_path / "outside") == before


# --- A dry run


def test_a_dry_run(hook: Hook, tmp_path: Path) -> None:
    """It prints what the real run starts until it has configured the project."""
    write_project(hook.project, WITH_PROGRAM, languages="CXX", files=PROGRAM_FILES)

    def commands(text: str) -> list[str]:
        lines = [line for line in text.splitlines() if not line.startswith(MARK)]
        ends = [n for n, line in enumerate(lines) if " -B " in line]
        return lines[: ends[0] + 1]

    def left_by_a_stop() -> None:
        with pytest.raises(Stopped):
            hook.run(stopped)

    # A new folder, one that is used again, and one that is emptied.
    for prepare in (lambda: None, lambda: hook.run(all_is_made), left_by_a_stop):
        prepare()
        hook.printed()
        before = snapshot(tmp_path)
        assert not hook.build(jobs=3, dry_run=True).plan()
        assert snapshot(tmp_path) == before
        out, err = hook.printed()
        assert notices(err)[-1] == (
            f"{ONLY}which files are made then, and through which sources clang-tidy looks "
            "at the lines, because only the configured build says it"
        )
        assert "--build" not in out + err
        hook.run(nothing_is_made)
        assert out.splitlines() == commands(hook.printed()[1])


def test_a_dry_run_for_a_preset_before_cmake_is_installed(
    hook: Hook, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It names no command that builds, because the hook builds only some files."""
    write_presets(hook.project, {"name": "strict-gcc"})
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    before = snapshot(tmp_path)
    assert not hook.build("A=1", dry_run=True).plan()
    assert snapshot(tmp_path) == before
    out, err = hook.printed()
    assert "--build" not in out + err
    assert "-k 20" not in err
    assert "--quiet" not in err
    (said,) = (text for text in notices(err) if "has a preset" in text)
    programs = data / "devflow4qt/programs"
    forced = FORCED.format(ninja=programs / "ninja-1.13.2/bin/ninja")
    assert said.endswith(
        f"{programs}/cmake-4.4.5/cmake/data/bin/cmake --preset strict-gcc -B {PLACE} "
        f"-DA=1 {forced} --log-level=NOTICE"
    )


def test_a_cmake_that_is_too_old(
    hook: Hook, monkeypatch: pytest.MonkeyPatch, programs: Mapping[str, Program]
) -> None:
    old = Program("cmake", "3.23.5", programs["cmake"].path, "uv.lock")
    found = {**programs, "cmake": old}
    monkeypatch.setattr("devflow4qt.check_builds.find_programs", lambda *_: found)
    assert refusal(hook.build().plan) == (
        Status.WRONG,
        "CMake 3.23.5, the version of uv.lock, is too old for the hook: only 3.24 and "
        "later can leave it to the hook whether a warning is an error; name a later one "
        "in the group dev of pyproject.toml and run uv lock",
    )

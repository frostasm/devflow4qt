"""What `format` makes of the files, what it says, and what a dry run tells."""

import fcntl
import os
import select
import shutil
import signal
import stat
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.programs import CLANG_FORMAT, GERSEMI, Program
from tests.processes import LIMIT_S
from tests.samples import CYRILLIC
from tests.samples_format import (
    CLANG_SETTINGS,
    CMAKE,
    CMAKE_DONE,
    CPP,
    CPP_DONE,
    HEAD,
    LISTS,
    LISTS_DONE,
    NOTHING_CHANGED,
    ONLY_CLANG,
    ONLY_GERSEMI,
    SETTINGS,
    Start,
    Tool,
    clang_formatted,
    formatted,
    not_installed,
    of_files,
    read,
    refused,
    run_gersemi,
    with_only,
    work_tree,
    write,
)
from tests.support import (
    end,
    git,
    git_project,
    not_as_root,
    notices,
    snapshot,
)

# A parenthesis is missing.
BROKEN_CMAKE: Final = "SET( A   1 \n"

# A call of 150 characters in one line, and what the definitions of Qt make of it.
QML_CALL: Final = (
    "qt_add_qml_module(appdemo URI demo.ui VERSION 1.0 QML_FILES Main.qml "
    "MainPage.qml SettingsPage.qml SideBar.qml ToolButton.qml StatusBar.qml "
    "About.qml)\n"
)
QML_DONE: Final = """\
qt_add_qml_module(
    appdemo
    URI demo.ui
    VERSION 1.0
    QML_FILES
        Main.qml
        MainPage.qml
        SettingsPage.qml
        SideBar.qml
        ToolButton.qml
        StatusBar.qml
        About.qml
)
"""
# A command that gersemi does not know, in a form that it would change if it knew it.
PLUGIN_CALL: Final = (
    "my_add_plugin(demo   SOURCES  first_source.cpp second_source.cpp "
    "third_source.cpp fourth_source.cpp FLAG)\n"
)
PLUGIN_DONE: Final = """\
my_add_plugin(
    demo
    SOURCES
        first_source.cpp
        second_source.cpp
        third_source.cpp
        fourth_source.cpp
    FLAG
)
"""
# Both are formatted already, as files of the project have to be in these tests.
PLUGIN_DEFINITION: Final = """\
function(my_add_plugin name)
    cmake_parse_arguments(A "FLAG" "" "SOURCES" ${ARGN})
endfunction()
"""
EXTRA_DEFINITION: Final = """\
function(qt_add_qml_module target)
    cmake_parse_arguments(A "" "URI;VERSION" "QML_FILES;EXTRA" ${ARGN})
endfunction()
"""


def summary(program: Program, numbers: str) -> str:
    """Return the line of a formatter, such as for `2 files, 1 changed`."""
    return f"devflow4qt: {program.name} {program.version}: {numbers}"


def cannot_format(names: str, changed: int, looked_at: int) -> str:
    return (
        f"devflow4qt: cannot format {names}; see above; "
        f"formatted {of_files(changed, looked_at)}"
    )


def would_fail(names: str, changed: int, looked_at: int) -> str:
    return (
        f"devflow4qt: a real run would fail, because it cannot format {names}; it "
        f"would format {of_files(changed, looked_at)}; {NOTHING_CHANGED}"
    )


def would_format(changed: int, looked_at: int) -> str:
    return (
        f"devflow4qt: a real run would format {of_files(changed, looked_at)}; "
        f"{NOTHING_CHANGED}"
    )


def installations(text: str) -> list[str]:
    """Return the lines with which the tool installs a program."""
    return [line for line in text.splitlines() if line.startswith("mkdir -p ")]


# --- Format, and the result


@pytest.mark.scenario("format", "Both kinds")
def test_both_kinds(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    settings = {
        ".clang-format": (
            "BasedOnStyle: LLVM\nIndentWidth: 8\n"
            "AllowShortFunctionsOnASingleLine: None\n"
        ),
        ".gersemirc": "indent: 2\n",
    }
    cpp = "int  main() {\nreturn 0;\n}\n"
    cpp_done = "int main() {\n        return 0;\n}\n"
    cmake = HEAD + "if(TRUE)\nSET( A   1 )\nendif()\n"
    cmake_done = HEAD + "if(TRUE)\n  set(A 1)\nendif()\n"
    project = git_project(
        tmp_path / "demo",
        {**settings, "src/main.cpp": cpp, "CMakeLists.txt": cmake},
    )
    assert clang_formatted(programs, project / "src/main.cpp") == cpp_done.encode()
    alone = run_gersemi(programs, project, "--config", ".gersemirc", "-", text=cmake)
    assert alone.stdout == cmake_done
    # A computer on which there is only what the tool cannot do without.
    bare = tmp_path / "bin"
    bare.mkdir()
    for name, found in (("uv", os.environ.get("UV", "uv")), ("git", "git")):
        program = shutil.which(found)
        assert program is not None
        (bare / name).symlink_to(program)
    for name in ("cmake", "cc", "c++", "gcc", "g++", "clang", "qmake", "qmake6"):
        assert shutil.which(name, path=str(bare)) is None
    result = tool("format", cwd=project, env={"PATH": str(bare)})
    assert (*end(result), result.out) == (
        0,
        formatted(2, 2),
        "CMakeLists.txt\nsrc/main.cpp\n",
    )
    assert read(project, "src/main.cpp", "CMakeLists.txt") == {
        "src/main.cpp": cpp_done,
        "CMakeLists.txt": cmake_done,
    }
    for name in (CLANG_FORMAT, GERSEMI):
        assert summary(programs[name], "1 file, 1 changed") in result.err.splitlines()


@pytest.mark.scenario("format", "Second run")
def test_the_second_run(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    files = {"CMakeLists.txt": LISTS, "src/main.cpp": CPP}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    first = tool("format", cwd=project)
    assert (*end(first), first.out) == (
        0,
        formatted(2, 2),
        "CMakeLists.txt\nsrc/main.cpp\n",
    )
    before = work_tree(project)
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (
        0,
        "devflow4qt: 2 files are formatted already",
        "",
    )
    assert work_tree(project) == before
    for name in (CLANG_FORMAT, GERSEMI):
        assert summary(programs[name], "1 file, 0 changed") in result.err.splitlines()


@pytest.mark.scenario("format", "Two of ten")
def test_two_of_ten(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    done = [f"src/{letter}.cpp" for letter in "bcdefgh"] + ["lib/done.cpp"]
    # From `src/` the second path begins with dots, and still comes second: the order
    # is that of the paths from the root of the project.
    changed = ["src/a.cpp", "tools/b.cpp"]
    files = {**dict.fromkeys(done, CPP_DONE), **dict.fromkeys(changed, CPP)}
    assert len(files) == 10
    project = git_project(tmp_path / "demo", {**ONLY_CLANG, **files})
    for name in done:
        assert clang_formatted(programs, project / name) == CPP_DONE.encode()
    before = work_tree(project)
    result = tool("format", cwd=project / "src")
    assert (*end(result), result.out) == (
        0,
        formatted(2, 10),
        "a.cpp\n../tools/b.cpp\n",
    )
    line = summary(programs[CLANG_FORMAT], "10 files, 2 changed")
    assert line in result.err.splitlines()
    after = work_tree(project)
    assert {name for name in files if after[name] != before[name]} == set(changed)
    assert read(project, *changed) == dict.fromkeys(changed, CPP_DONE)


# --- Nothing but the format


@pytest.mark.scenario("format", "Files from Windows")
def test_files_from_windows(
    alone: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    mark = b"\xef\xbb\xbf"
    comment = CYRILLIC.encode()
    head = HEAD.replace("\n", "\r\n").encode()
    cmake = mark + head + b"# " + comment + b"\r\nSET( A   1 )\r\n"
    cmake_done = mark + head + b"# " + comment + b"\r\nset(A 1)\r\n"
    cpp = mark + b"int  a ;  // " + comment + b"\r\nint  b ;\r\n"
    cpp_done = mark + b"int a; // " + comment + b"\r\nint b;\r\n"
    project = git_project(tmp_path / "demo", SETTINGS)
    write(project, {"CMakeLists.txt": cmake, "src/a.cpp": cpp})
    assert clang_formatted(programs, project / "src/a.cpp") == cpp_done
    result = alone("format", cwd=project, env={"LC_ALL": "C"})
    assert (*end(result), result.out) == (
        0,
        formatted(2, 2),
        "CMakeLists.txt\nsrc/a.cpp\n",
    )
    assert (project / "CMakeLists.txt").read_bytes() == cmake_done
    assert (project / "src/a.cpp").read_bytes() == cpp_done


@pytest.mark.scenario("format", "Comment in an old encoding")
def test_a_comment_in_an_old_encoding(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", ONLY_CLANG)
    write(project, {"src/a.cpp": b"int  a ; // \xff\n"})
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 1), "src/a.cpp\n")
    assert (project / "src/a.cpp").read_bytes() == b"int a; // \xff\n"


def test_line_ends_that_the_settings_ask_for(tool: Tool, tmp_path: Path) -> None:
    settings = {".clang-format": CLANG_SETTINGS + "LineEnding: LF\n"}
    project = git_project(tmp_path / "demo", settings)
    write(project, {"a.cpp": b"int a;\r\n"})
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 1), "a.cpp\n")
    assert (project / "a.cpp").read_bytes() == b"int a;\n"


# --- Files that cannot be formatted


@pytest.mark.scenario("format", "Error in a CMake file")
def test_an_error_in_a_cmake_file(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    # `cmake/b.cmake` has the settings of the broken file, and goes with it to gersemi.
    good = {"CMakeLists.txt": LISTS, "cmake/b.cmake": CMAKE, "src/a.cpp": CPP}
    files = {**SETTINGS, **good, "cmake/a.cmake": BROKEN_CMAKE}
    project = git_project(tmp_path / "demo", files)
    alone = run_gersemi(programs, project, "--check", "cmake/a.cmake")
    message = alone.stderr.rstrip()
    assert alone.returncode != 0
    assert "unbalanced parentheses" in message
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (
        1,
        cannot_format("cmake/a.cmake", 3, 4),
        "CMakeLists.txt\ncmake/b.cmake\nsrc/a.cpp\n",
    )
    assert f"{message}\n" in result.err
    assert read(project, "cmake/a.cmake", *good) == {
        "cmake/a.cmake": BROKEN_CMAKE,
        "CMakeLists.txt": LISTS_DONE,
        "cmake/b.cmake": CMAKE_DONE,
        "src/a.cpp": CPP_DONE,
    }


@pytest.mark.scenario("format", "The message again")
def test_the_message_again(tool: Tool, tmp_path: Path) -> None:
    files = {**ONLY_GERSEMI, "cmake/a.cmake": BROKEN_CMAKE}
    project = git_project(tmp_path / "demo", files)
    before = work_tree(project)
    result = tool("format", cwd=project)
    assert (result.status, result.out) == (1, "")
    lines = result.err.splitlines()
    first = next(n for n, line in enumerate(lines) if "unbalanced parenth" in line)
    # The message ends where the next line of the tool begins.
    after = next(
        number
        for number in range(first, len(lines))
        if lines[number].startswith("devflow4qt: ")
    )
    command = lines[first - 1]
    assert "cmake/a.cmake" in command
    again = subprocess.run(
        ["sh", "-c", command], cwd=project, capture_output=True, text=True, check=False
    )
    assert again.returncode != 0
    assert again.stderr.rstrip() == "\n".join(lines[first:after]).rstrip()
    assert work_tree(project) == before


@not_as_root
def test_a_file_that_cannot_be_read(tool: Tool, tmp_path: Path) -> None:
    files = {**ONLY_CLANG, "src/a.cpp": CPP, "src/b.cpp": CPP}
    project = git_project(tmp_path / "demo", files)
    (project / "src/b.cpp").chmod(0)
    try:
        result = tool("format", cwd=project)
    finally:
        (project / "src/b.cpp").chmod(0o644)
    assert (*end(result), result.out) == (
        1,
        cannot_format("src/b.cpp", 1, 2),
        "src/a.cpp\n",
    )
    assert "src/b.cpp cannot be formatted: Permission denied" in notices(result.err)
    assert read(project, "src/a.cpp", "src/b.cpp") == {
        "src/a.cpp": CPP_DONE,
        "src/b.cpp": CPP,
    }


def test_the_last_line_names_ten_files(tool: Tool, tmp_path: Path) -> None:
    names = [f"c{number:02}.cmake" for number in range(11)]
    files = {**ONLY_GERSEMI, **dict.fromkeys(names, BROKEN_CMAKE)}
    project = git_project(tmp_path / "demo", files)
    before = work_tree(project)
    result = tool("format", cwd=project)
    named = f"{', '.join(names[:10])} and 1 more"
    assert (*end(result), result.out) == (1, cannot_format(named, 0, 12), "")
    assert work_tree(project) == before


# --- Whole files


@pytest.mark.scenario("format", "Stopped in the middle")
@pytest.mark.parametrize("seen", [1, 25, 50, 70])
def test_killed_while_it_replaces_files(
    seen: int, start: Start, tool: Tool, tmp_path: Path
) -> None:
    """The tool is killed after it has printed this many of 100 paths.

    A small pipe that the test stops reading holds the tool back, so it cannot be done.
    """
    old = "".join(f"int  value_{number} ;\n" for number in range(200))
    new = "".join(f"int value_{number};\n" for number in range(200))
    names = [f"src/{number:03}-{'x' * 180}.cpp" for number in range(100)]
    project = git_project(
        tmp_path / "demo", {**ONLY_CLANG, **dict.fromkeys(names, old)}
    )
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    reader, writer = os.pipe()
    try:
        if fcntl.fcntl(writer, fcntl.F_SETPIPE_SZ, 4096) > 4096:
            pytest.skip("this computer has large pages, so all paths fit into a pipe")
        process = start(
            "format",
            cwd=project,
            env={"TMPDIR": str(temporary)},
            stdout=writer,
            stderr=subprocess.DEVNULL,
        )
        os.close(writer)
        writer = -1
        wanted = "".join(f"{name}\n" for name in names[:seen]).encode()
        out = b""
        while len(out) < len(wanted):
            assert select.select([reader], [], [], LIMIT_S)[0], "it prints nothing"
            data = os.read(reader, len(wanted) - len(out))
            assert data, "the tool has ended"
            out += data
        process.kill()
        assert process.wait(LIMIT_S) == -signal.SIGKILL
    finally:
        os.close(reader)
        if writer >= 0:
            os.close(writer)
    assert out == wanted
    found = read(project, *names)
    assert set(found.values()) <= {old, new}
    left = [name for name in names if found[name] == old]
    assert seen <= len(names) - len(left) < len(names)
    others = {
        path: path.read_bytes()
        for path in (project / "src").iterdir()
        if f"src/{path.name}" not in names
    }
    assert len(others) <= 1
    assert all(path.name.startswith(".devflow4qt-") for path in others)
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (
        0,
        formatted(len(left), 100),
        "".join(f"{name}\n" for name in left),
    )
    assert read(project, *names) == dict.fromkeys(names, new)
    assert {path: path.read_bytes() for path in others} == others


@pytest.mark.scenario("format", "Permissions")
def test_permissions(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**SETTINGS, "tools/setup.cmake": CMAKE})
    script = project / "tools/setup.cmake"
    script.chmod(0o751)
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 2), "tools/setup.cmake\n")
    assert read(project, "tools/setup.cmake") == {"tools/setup.cmake": CMAKE_DONE}
    assert stat.S_IMODE(script.stat().st_mode) == 0o751


@pytest.mark.scenario("format", "Write-protected files")
def test_write_protected_files(tool: Tool, tmp_path: Path) -> None:
    protected = {"src/a.cpp": CPP, "src/b.cpp": CPP_DONE}
    files = {**ONLY_CLANG, **protected, "src/c.cpp": CPP}
    project = git_project(tmp_path / "demo", files)
    for name in protected:
        (project / name).chmod(0o444)
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (
        1,
        cannot_format("src/a.cpp", 1, 3),
        "src/c.cpp\n",
    )
    assert "src/a.cpp stays as it is: it is write-protected" in notices(result.err)
    assert "src/b.cpp" not in result.err
    assert read(project, *protected, "src/c.cpp") == {
        **protected,
        "src/c.cpp": CPP_DONE,
    }
    for name in protected:
        assert stat.S_IMODE((project / name).stat().st_mode) == 0o444


def with_an_editor(real: Program, data: Path, save: str) -> Path:
    """Install a clang-format that lets somebody else work after it has read a file.

    Args:
        real: The clang-format that does the work.
        data: The folder of data that a run then gets.
        save: Commands of a shell, which run after `src/a.cpp`; its path is in `$last`.
    """
    place = f"programs/{CLANG_FORMAT}-{real.version}/clang_format/bin/clang-format"
    path = data / "devflow4qt" / place
    script = (
        "#!/bin/sh\n"
        f'"{real.path}" "$@" || exit\n'
        'case "$*" in *--dump-config*) exit 0 ;; esac\n'
        "for last; do :; done\n"
        "last=${last#--assume-filename=}\n"
        f'case "$last" in */src/a.cpp) {save} ;; esac\n'
    )
    write(path.parent, {path.name: script})
    path.chmod(0o755)
    return path


@pytest.mark.scenario("format", "Edited at the same time")
@pytest.mark.parametrize(
    "save",
    [
        "printf 'int  saved ;\\n' >\"$last\"",
        'printf \'int  saved ;\\n\' >"$last.new" && mv "$last.new" "$last"',
    ],
    ids=["in place", "by another file"],
)
def test_a_file_that_is_edited_at_the_same_time(
    save: str, tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    saved = "int  saved ;\n"
    data = tmp_path / "data"
    stand_in = with_an_editor(programs[CLANG_FORMAT], data, save)
    # It gives the result of clang-format, and only then the editor saves.
    write(tmp_path / "try", {"src/a.cpp": CPP})
    tried = tmp_path / "try/src/a.cpp"
    answer = subprocess.run(
        [stand_in, "--", tried], capture_output=True, text=True, check=True
    )
    assert (answer.stdout, tried.read_text(encoding="utf-8")) == (CPP_DONE, saved)
    files = {**ONLY_CLANG, "src/a.cpp": CPP, "src/b.cpp": CPP}
    project = git_project(tmp_path / "demo", files)
    result = tool("format", cwd=project, env={"XDG_DATA_HOME": str(data)})
    assert (*end(result), result.out) == (
        1,
        cannot_format("src/a.cpp", 1, 2),
        "src/b.cpp\n",
    )
    told = "src/a.cpp stays as it is: it has changed meanwhile; run the command again"
    assert told in notices(result.err)
    assert read(project, "src/a.cpp", "src/b.cpp") == {
        "src/a.cpp": saved,
        "src/b.cpp": CPP_DONE,
    }
    assert sorted(path.name for path in (project / "src").iterdir()) == [
        "a.cpp",
        "b.cpp",
    ]


@pytest.mark.scenario("format", "Settings that change meanwhile")
def test_a_switch_of_the_branch_at_the_same_time(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    """Both branches have the same sources, so git does not touch them."""
    files = {**SETTINGS, "CMakeLists.txt": LISTS, "src/a.cpp": CPP, "src/b.cpp": CPP}
    project = git_project(tmp_path / "demo", files)
    git(project, "switch", "--quiet", "--create", "other")
    write(project, {".clang-format": "IndentWidth: 8\n"})
    git(project, "commit", "--quiet", "--all", "--message", "other settings")
    git(project, "switch", "--quiet", "-")
    before = read(project, "CMakeLists.txt", "src/a.cpp", "src/b.cpp")
    switch = f'git -C "{project}" switch --quiet other'
    with_an_editor(programs[CLANG_FORMAT], tmp_path / "data", switch)
    # gersemi is there too, as in the folder of data of the other tests.
    gersemi = programs[GERSEMI].path.parents[1]
    link = tmp_path / "data/devflow4qt/programs" / gersemi.name
    link.symlink_to(gersemi)
    result = tool("format", cwd=project, env={"XDG_DATA_HOME": str(tmp_path / "data")})
    assert (*end(result), result.out) == (
        1,
        f"devflow4qt: {project}/.clang-format has changed meanwhile; run the command "
        "again",
        "",
    )
    assert read(project, *before) == before


# --- Commands of Qt in CMake files


@pytest.mark.scenario("format", "QML module")
def test_a_qml_module(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    assert len(QML_CALL.rstrip("\n")) == 150
    project = git_project(
        tmp_path / "demo", {**ONLY_GERSEMI, "CMakeLists.txt": HEAD + QML_CALL}
    )
    # gersemi alone does not know the command, and leaves the call as it is.
    alone = run_gersemi(programs, project, "-", text=QML_CALL)
    assert alone.stdout == QML_CALL
    assert "unknown command 'qt_add_qml_module'" in alone.stderr
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 1), "CMakeLists.txt\n")
    assert read(project, "CMakeLists.txt") == {"CMakeLists.txt": HEAD + QML_DONE}
    assert "qt_add_qml_module" not in result.err


@pytest.mark.scenario("format", "Function of the project")
def test_a_function_of_the_project(tool: Tool, tmp_path: Path) -> None:
    lists = HEAD + PLUGIN_CALL + CMAKE
    project = git_project(tmp_path / "demo", {**ONLY_GERSEMI, "CMakeLists.txt": lists})
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 1), "CMakeLists.txt\n")
    assert read(project, "CMakeLists.txt") == {
        "CMakeLists.txt": HEAD + PLUGIN_CALL + CMAKE_DONE
    }
    (notice,) = notices(result.err)
    assert "my_add_plugin" in notice
    assert "definitions" in notice


@pytest.mark.scenario("format", "Definitions of the project")
def test_definitions_of_the_project(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    lists = HEAD + QML_CALL + PLUGIN_CALL
    project = git_project(tmp_path / "demo", {**ONLY_GERSEMI, "CMakeLists.txt": lists})
    first = tool("format", cwd=project)
    assert first.status == 0, first.err
    assert read(project, "CMakeLists.txt") == {
        "CMakeLists.txt": HEAD + QML_DONE + PLUGIN_CALL
    }
    write(
        project,
        {
            ".gersemirc": "definitions: [cmake/mine.cmake]\n",
            "cmake/mine.cmake": PLUGIN_DEFINITION,
            "CMakeLists.txt": lists,
        },
    )
    alone = run_gersemi(programs, project, "-", text=PLUGIN_DEFINITION)
    assert alone.stdout == PLUGIN_DEFINITION
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 2), "CMakeLists.txt\n")
    assert read(project, "CMakeLists.txt", "cmake/mine.cmake") == {
        "CMakeLists.txt": HEAD + QML_DONE + PLUGIN_DONE,
        "cmake/mine.cmake": PLUGIN_DEFINITION,
    }
    assert notices(result.err) == []


@pytest.mark.scenario("format", "Another definition of a command of Qt")
def test_another_definition_of_a_command_of_qt(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    call = QML_CALL.replace("ToolButton.qml StatusBar.qml About.qml", "EXTRA a b")
    done = (
        "qt_add_qml_module(\n"
        "    appdemo\n"
        "    URI demo.ui\n"
        "    VERSION 1.0\n"
        "    QML_FILES Main.qml MainPage.qml SettingsPage.qml SideBar.qml\n"
        "    EXTRA a b\n"
        ")\n"
    )
    project = git_project(
        tmp_path / "demo",
        {
            ".gersemirc": "definitions: [cmake/extra.cmake]\n",
            "cmake/extra.cmake": EXTRA_DEFINITION,
            "CMakeLists.txt": HEAD + call,
        },
    )
    # With two definitions of one command gersemi says so.
    write(tmp_path, {"other.cmake": EXTRA_DEFINITION.replace(";EXTRA", "")})
    both = ("cmake/extra.cmake", str(tmp_path / "other.cmake"))
    alone = run_gersemi(programs, project, "--definitions", *both, "--", "-", text=call)
    assert "conflicting definitions for 'qt_add_qml_module'" in alone.stderr
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 2), "CMakeLists.txt\n")
    assert read(project, "CMakeLists.txt", "cmake/extra.cmake") == {
        "CMakeLists.txt": HEAD + done,
        "cmake/extra.cmake": EXTRA_DEFINITION,
    }
    assert "conflicting" not in result.err
    assert notices(result.err) == []


@pytest.mark.parametrize("warns", [True, False], ids=["warns", "switched off"])
def test_the_notice_about_unknown_commands(
    warns: bool, tool: Tool, tmp_path: Path
) -> None:
    """It names at most ten of them, and a project can switch it off."""
    names = [f"unknown_{number:02}" for number in range(11)]
    calls = "".join(f"{name}(a)\n" for name in names)
    settings = "" if warns else "warn_about_unknown_commands: false\n"
    project = git_project(
        tmp_path / "demo",
        {".gersemirc": settings, "CMakeLists.txt": HEAD + calls + CMAKE},
    )
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 1), "CMakeLists.txt\n")
    assert read(project, "CMakeLists.txt") == {
        "CMakeLists.txt": HEAD + calls + CMAKE_DONE
    }
    said = "\n".join(notices(result.err))
    assert sum(name in said for name in names) == (10 if warns else 0)
    assert ("definitions" in said) is warns


# --- Look first


@pytest.mark.scenario("format", "Preview")
def test_a_preview(tool: Tool, programs: Mapping[str, Program], tmp_path: Path) -> None:
    files = {"CMakeLists.txt": LISTS, "src/a.cpp": CPP, "src/b.cpp": CPP_DONE}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    before = work_tree(project)
    preview = tool("format", "--dry-run", cwd=project)
    paths = "CMakeLists.txt\nsrc/a.cpp\n"
    assert (*end(preview), preview.out) == (0, would_format(2, 3), paths)
    assert work_tree(project) == before
    said = preview.err.splitlines()
    assert summary(programs[CLANG_FORMAT], "2 files, 1 would change") in said
    assert summary(programs[GERSEMI], "1 file, 1 would change") in said
    real = tool("format", cwd=project)
    assert (*end(real), real.out) == (0, formatted(2, 3), paths)


@pytest.mark.scenario("format", "Preview on a new computer")
def test_a_preview_with_only_clang_format(
    alone: Tool,
    programs: Mapping[str, Program],
    tmp_path: Path,
) -> None:
    clang = programs[CLANG_FORMAT]
    folder = f"devflow4qt/programs/{CLANG_FORMAT}-{clang.version}"
    data = tmp_path / "data"
    env = with_only(clang, data)
    assert (data / folder).is_dir()
    files = {"CMakeLists.txt": LISTS, "src/a.cpp": CPP, "src/b.cpp": CPP_DONE}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    before = work_tree(project), snapshot(data)
    result = alone("format", "--dry-run", cwd=project, env=env)
    assert (result.status, result.out) == (0, "src/a.cpp\n")
    assert result.last == (
        "devflow4qt: a real run would format 1 of 2 files; only a real run can find out "
        f"which CMake files it would format; {NOTHING_CHANGED}"
    )
    (command,) = installations(result.err)
    assert f" {GERSEMI}=={programs[GERSEMI].version} pyyaml==" in command
    assert not_installed("CMake", GERSEMI) in notices(result.err)
    assert summary(clang, "2 files, 1 would change") in result.err.splitlines()
    assert (work_tree(project), snapshot(data)) == before


@pytest.mark.scenario("format", "Preview of a failure")
def test_a_preview_of_a_failure(tool: Tool, tmp_path: Path) -> None:
    files = {"cmake/a.cmake": BROKEN_CMAKE, "src/a.cpp": CPP}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    before = work_tree(project)
    result = tool("format", "--dry-run", cwd=project)
    assert (*end(result), result.out) == (
        0,
        would_fail("cmake/a.cmake", 1, 3),
        "src/a.cpp\n",
    )
    assert "unbalanced parentheses" in result.err
    assert work_tree(project) == before


def test_a_preview_of_a_file_that_cannot_be_replaced(
    tool: Tool, tmp_path: Path
) -> None:
    files = {**ONLY_CLANG, "src/a.cpp": CPP, "src/b.cpp": CPP}
    project = git_project(tmp_path / "demo", files)
    (project / "src/a.cpp").chmod(0o444)
    before = work_tree(project)
    result = tool("format", "--dry-run", cwd=project)
    assert (*end(result), result.out) == (
        0,
        would_fail("src/a.cpp", 1, 2),
        "src/b.cpp\n",
    )
    assert "src/a.cpp stays as it is: it is write-protected" in notices(result.err)
    assert work_tree(project) == before


@pytest.mark.scenario("cli", "Dry run on a new computer")
def test_a_dry_run_on_a_new_computer(
    alone: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    files = {"CMakeLists.txt": LISTS, "src/a.cpp": CPP, ".gitignore": "build/\n"}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    write(project, {"build/a.cpp": CPP})
    data = tmp_path / "data"
    before = work_tree(project)
    result = alone("format", "--dry-run", cwd=project, env={"XDG_DATA_HOME": str(data)})
    assert (*end(result), result.out) == (
        0,
        "devflow4qt: only a real run can find out which files it would format; this "
        "dry run has changed nothing",
        "",
    )
    clang, gersemi = installations(result.err)
    assert f" {CLANG_FORMAT}=={programs[CLANG_FORMAT].version} " in clang
    assert f" {GERSEMI}=={programs[GERSEMI].version} " in gersemi
    assert not_installed("C and C++", CLANG_FORMAT) in notices(result.err)
    assert not_installed("CMake", GERSEMI) in notices(result.err)
    assert work_tree(project) == before
    assert not data.exists()


@pytest.mark.scenario("cli", "Dry run with a program of the project")
def test_a_dry_run_starts_no_program_of_the_project(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**ONLY_CLANG, "src/a.cpp": CPP})
    program, mark = project / ".git/monitor", project / ".git/started"
    program.write_text(f"#!/bin/sh\ntouch '{mark}'\n", encoding="utf-8")
    program.chmod(0o755)
    git(project, "config", "core.fsmonitor", str(program))
    git(project, "status")
    assert mark.exists()  # so git would start it
    mark.unlink()
    result = tool("format", "--dry-run", cwd=project)
    assert (*end(result), result.out) == (0, would_format(1, 1), "src/a.cpp\n")
    assert not mark.exists()


@pytest.mark.scenario("cli", "Dry run with a wrong setting")
@pytest.mark.parametrize(
    ("files", "name"),
    [
        ({".clang-format": "Nonsense: 1\n"}, ".clang-format"),
        (
            {**ONLY_CLANG, ".gersemirc": "disable_formating: true\n"},
            ".gersemirc",
        ),
    ],
    ids=["clang-format", "gersemi"],
)
def test_a_dry_run_with_a_wrong_setting(
    files: Mapping[str, str],
    name: str,
    tool: Tool,
    programs: Mapping[str, Program],
    tmp_path: Path,
) -> None:
    program = {".clang-format": CLANG_FORMAT, ".gersemirc": GERSEMI}[name]
    sources = {"CMakeLists.txt": LISTS, "src/a.cpp": CPP}
    project = git_project(tmp_path / "demo", {**sources, **files})
    before = work_tree(project)
    result = tool("format", "--dry-run", cwd=project)
    assert (*end(result), result.out) == (
        2,
        refused(project / name, programs[program]),
        "",
    )
    assert work_tree(project) == before

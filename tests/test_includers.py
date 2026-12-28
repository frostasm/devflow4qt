"""Which files a source includes, as the compiler of its build says it.

Real compilers answer: GCC, and clang where there is one.
"""

import functools
import os
import shlex
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import includers
from devflow4qt.compile_commands import Entry, read_entries
from devflow4qt.includers import RefusedError, ask_includes, places_in
from devflow4qt.output import Status, ToolError
from devflow4qt.process import NoAnswerError, Value
from devflow4qt.programs import Program
from tests.support import CLANG, configure, snapshot, write_project

GCC: Final = "g++"


@pytest.fixture(autouse=True)
def _in_english(monkeypatch: pytest.MonkeyPatch) -> None:
    """Some tests read what the compiler writes; GCC can do it in other languages."""
    monkeypatch.setenv("LC_ALL", "C")


@pytest.fixture(params=[GCC, CLANG], ids=["gcc", "clang"])
def compiler(request: pytest.FixtureRequest) -> str:
    if not request.param:
        pytest.skip("clang++ is not there")
    return str(request.param)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "the project"
    (folder / "build").mkdir(parents=True)
    return folder


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def includes_of(*names: str) -> str:
    return "".join(f'#include "{name}"\n' for name in names)


def entry(compiler: str, source: Path, *options: str) -> Entry:
    """Return how a build in `build/` compiles a source, as CMake writes it."""
    build = source.parent / "build"
    arguments = (compiler, *options, "-o", "a.o", "-c", str(source))
    return Entry(source, build, arguments, build / "a.o")


@functools.cache
def read_by_itself(compiler: str) -> frozenset[Path]:
    """Return what a compiler includes before every source, such as one header of GCC."""
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "empty.cpp").resolve()
        source.touch()
        arguments = (compiler, "-c", str(source))
        each = Entry(source, source.parent, arguments, source.with_suffix(".o"))
        return ask_includes(each, {}, None) - {source}


def command_line(each: Entry, *options: str, env: str = "") -> str:
    """Return the line that asks about a source with these options of its command."""
    compiler, source = each.arguments[0], each.arguments[-1]
    ask = ("-M", "-MT", "devflow4qt", "-MF", "-", "-o", "/dev/null", "-w")
    line = shlex.join([compiler, *options, source, *ask])
    return f"(cd {shlex.quote(str(each.folder))} && {env}{line})"


def refusal(each: Entry, variables: Mapping[str, Value] = {}) -> tuple[str, list[str]]:
    """Return the line and the message of a question that the compiler refuses."""
    with pytest.raises(ToolError) as error:
        asked(each, variables)
    assert error.value.status == Status.FAILED
    line, *message = str(error.value).splitlines()
    return line, message


def asked(each: Entry, variables: Mapping[str, Value] = {}) -> frozenset[Path]:
    """Return the answer without what the compiler reads by itself."""
    answer = ask_includes(each, variables, None)
    return answer - read_by_itself(each.arguments[0])


# --- The answer


def test_what_a_source_includes(compiler: str, project: Path) -> None:
    """The source itself, headers behind headers, and names from the folder of a build."""
    write(project / "include/outer.h", includes_of("inner.h"))
    write(project / "include/inner.h")
    write(project / "near.h")
    write(project / "include/not_included.h")
    source = write(project / "a.cpp", includes_of("outer.h", "near.h"))
    assert asked(entry(compiler, source, "-I../include")) == {
        source,
        project / "include/outer.h",
        project / "include/inner.h",
        project / "near.h",
    }


@pytest.mark.parametrize(
    "name",
    [
        "sp ace.h",
        "two  spaces.h",
        "dol$lar.h",
        "$$twice.h",
        "ha#sh.h",
        "co:lon.h",
        "qu'ote.h",
        "per%c st*ar.h",
        "ta\tb.h",
        "end .h",
    ],
)
def test_names_that_a_rule_escapes(name: str, compiler: str, project: Path) -> None:
    header = write(project / "include" / name)
    source = write(project / "a.cpp", includes_of(name))
    assert asked(entry(compiler, source, "-I../include")) == {source, header}


@pytest.mark.parametrize("name", ["back\\slash.h", "bs\\ sp.h", "bs\\#sh.h"])
def test_names_with_a_backslash(name: str, project: Path) -> None:
    """Only GCC can say them: clang writes `/` in its place."""
    header = write(project / name)
    source = write(project / "a.cpp", includes_of(name))
    assert asked(entry(GCC, source)) == {source, header}


def test_a_folder_with_a_line_break(compiler: str, tmp_path: Path) -> None:
    folder = tmp_path / "a $b\n#c"
    (folder / "build").mkdir(parents=True)
    headers = [write(folder / f"{name}.h") for name in ("first", "se cond")]
    source = write(folder / "a b.cpp", includes_of(*(path.name for path in headers)))
    assert asked(entry(compiler, source)) == {source, *headers}


def test_many_long_names(compiler: str, project: Path) -> None:
    """The compiler then breaks the rule into several lines."""
    headers = [write(project / f"a long name of a header {n}.h") for n in range(20)]
    source = write(project / "a.cpp", includes_of(*(path.name for path in headers)))
    assert asked(entry(compiler, source)) == {source, *headers}


def test_a_header_that_is_not_there(compiler: str, project: Path) -> None:
    """Nobody can say what it would include, so this is no answer."""
    source = write(project / "a.cpp", includes_of("sub/made up.h"))
    each = entry(compiler, source)
    line, message = refusal(each)
    assert line == command_line(each)
    assert "sub/made up.h" in message[0]


def test_only_the_links_of_folders_are_resolved(compiler: str, project: Path) -> None:
    """A file that is a link keeps its own name, and the folder is named as well."""
    header = write(project / "real/a.h")
    (project / "linked").symlink_to("real")
    alias = project / "alias.h"
    alias.symlink_to("real/a.h")
    write(project / "a.cpp", includes_of("a.h", "alias.h"))
    link = project / "link.cpp"
    link.symlink_to("a.cpp")
    each = entry(compiler, link, "-I../linked")
    assert asked(each) == {link, header, alias, project / "linked"}


def test_links_of_folders_further_up(compiler: str, project: Path) -> None:
    """Nobody can compile the source without them."""
    header = write(project / "real/sub/a.h")
    (project / "src").mkdir()
    (project / "src/linked").symlink_to("../real")
    (project / "real/again").symlink_to("sub")
    (project / "real/not_used").symlink_to("sub")
    source = write(project / "a.cpp", includes_of("src/linked/again/a.h"))
    assert asked(entry(compiler, source)) == {
        source,
        header,
        project / "src/linked",
        project / "real/again",
    }


# --- The command


def test_nothing_is_written(compiler: str, project: Path) -> None:
    """Whatever the command of the build would write, also into the folder of the build."""
    source = write(project / "a.cpp", includes_of("a.h"))
    header = write(project / "a.h")
    write(project / "build/a.o", "an object")
    options = [
        *("-MD", "-MT", "a.o", "-MF", "a.d", "-MMD", "-MQ", "b.o", "-MP"),
        *("-MFjoined.d", "-ojoined.o", "-Wp,-MD,handed.d"),
    ]
    if compiler == GCC:
        options.append("-fdiagnostics-format=sarif-file")
    else:
        options += ["-MJ", "a.json", "-ftime-trace", "-serialize-diagnostics", "a.dia"]
    before = snapshot(project)
    assert asked(entry(compiler, source, *options)) == {source, header}
    assert snapshot(project) == before


def with_a_file(compiler: str, project: Path, options: str) -> Entry:
    """Return the entry of a source whose options stand in a file."""
    write(project / "build/options", options)
    write(project / "build/notes.txt", "mine")
    write(project / "sp ace.h")
    source = write(project / "a.cpp", includes_of("sp ace.h"))
    return entry(compiler, source, "@options")


@pytest.mark.parametrize("options", ["-Wall", "-MF notes.txt", "-MMD -MP", "-MD"])
def test_options_in_a_file(options: str, compiler: str, project: Path) -> None:
    """Nobody takes them out of the command, and some of them want to write a file."""
    each = with_a_file(compiler, project, options)
    before = snapshot(project)
    assert asked(each) == {each.file, project / "sp ace.h"}
    assert snapshot(project) == before


def test_an_answer_that_goes_elsewhere(project: Path) -> None:
    """GCC writes it into this file, also when the project is built."""
    each = with_a_file(GCC, project, "-Wp,-MD,notes.txt")
    assert refusal(each) == (
        command_line(each, "@options"),
        [
            "g++ does not say which files this source includes; an option such as "
            "-Wp,-MD in a file that the command names with @ can be the reason"
        ],
    )


def test_warnings_are_no_errors(compiler: str, project: Path) -> None:
    source = write(project / "a.cpp", "#ifdef A\n#endif A\n#warning seen\n")
    options = ("-Werror", "-Werror=cpp", "-pedantic-errors")
    assert asked(entry(compiler, source, *options)) == {source}


def test_a_header_from_the_command_line(compiler: str, project: Path) -> None:
    header = write(project / "build/first.h", includes_of("second.h"))
    second = write(project / "build/second.h")
    source = write(project / "a.cpp")
    each = entry(compiler, source, "-Winvalid-pch", "-include", str(header))
    assert asked(each) == {source, header, second}


def test_a_precompiled_header_that_was_never_built(project: Path) -> None:
    """CMake names the binary form for clang, which is not there before a build."""
    if not CLANG:
        pytest.skip("clang++ is not there")
    header = write(project / "build/pch.hxx", "#pragma once\n#include <cstddef>\n")
    source = write(project / "a.cpp")
    options = (
        *("-Winvalid-pch", "-Xclang", "-include-pch", "-Xclang", f"{header}.pch"),
        *("-Xclang", "-include", "-Xclang", str(header)),
    )
    assert {source, header} <= asked(entry(CLANG, source, *options))


def test_a_command_of_a_real_build(
    programs: Mapping[str, Program], tmp_path: Path
) -> None:
    """With a precompiled header that is not built, and a header that is made."""
    project = write_project(
        tmp_path / "the project",
        "add_custom_command(OUTPUT made.h COMMAND ${CMAKE_COMMAND} -E touch made.h)\n"
        "add_library(demo STATIC src/a.cpp ${CMAKE_BINARY_DIR}/made.h)\n"
        "target_include_directories(demo PRIVATE include ${CMAKE_BINARY_DIR})\n"
        "target_precompile_headers(demo PRIVATE include/pch.h)\n",
        languages="CXX",
        files={
            "include/pch.h": "",
            "include/a.h": "",
            "src/a.cpp": includes_of("a.h", "made.h"),
        },
    )
    build = project / "build"
    options = ("-G", "Ninja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON")
    assert configure(programs, project, *options).returncode == 0
    entries = read_entries(build, only_compiled=False)
    (found,) = [each for each in entries if each.file == project / "src/a.cpp"]
    with pytest.raises(ToolError, match=r"made\.h"):
        ask_includes(found, {}, None)
    ninja = [str(programs["ninja"].path), "-C", str(build), "made.h"]
    subprocess.run(ninja, check=True, capture_output=True)
    before = snapshot(project)
    answer = ask_includes(found, {}, None)
    assert snapshot(project) == before
    assert {path for path in answer if path.is_relative_to(project)} == {
        project / "src/a.cpp",
        project / "include/a.h",
        project / "include/pch.h",
        build / "made.h",
        *build.rglob("cmake_pch.hxx"),
    }


def test_the_variables_that_are_handed_in(compiler: str, project: Path) -> None:
    """The line of a refusal has them: without them another header is not found."""
    header = write(project / "elsewhere/a.h")
    source = write(project / "a.cpp", includes_of("a.h", "none.h"))
    each = entry(compiler, source)
    variables = {"CPATH": ("../elsewhere",)}
    line, message = refusal(each, variables)
    assert line == command_line(each, env="env CPATH=../elsewhere ")
    pasted = subprocess.run(
        ["sh", "-c", line], cwd=project, capture_output=True, text=True, check=False
    )
    assert (pasted.stdout, pasted.stderr.splitlines()) == ("", message)
    assert "none.h" in message[0]
    write(project / "elsewhere/none.h")
    assert asked(each, variables) == {source, header, header.with_name("none.h")}


def test_a_variable_that_may_not_be_shown(project: Path) -> None:
    """Its value can come from the caller, such as a password."""
    each = entry(GCC, write(project / "a.cpp", "#error no_way\n"))
    variables = {"TOKEN": ("secret",), "SHOWN": ("value",)}
    with pytest.raises(ToolError) as error:
        ask_includes(each, variables, None, untold=("TOKEN",))
    line = str(error.value).splitlines()[0]
    assert line == command_line(each, env="env SHOWN=value ")


# --- What does not work


def stand_in(project: Path, script: str) -> Entry:
    """Return the entry of a compiler that is a script of the shell."""
    path = write(project / "compiler", f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return entry(str(path), write(project / "a.cpp"))


def test_a_source_that_the_compiler_refuses(compiler: str, project: Path) -> None:
    source = write(project / "a.cpp", "#error no_way_of_this\n")
    each = entry(compiler, source)
    line, message = refusal(each)
    assert line == command_line(each)
    assert message[0].startswith(f"{source}:1:2: error:")
    assert "no_way_of_this" in message[0]


# What makes a header one that nobody can read.
UNREADABLE: Final = {
    "a header that is not there": includes_of("no_such.h"),
    "an error": "#error no_way\n",
    "a condition that stays open": "#ifndef A\n",
}


@pytest.mark.parametrize("folder", ["../in c", "{project}/in c", "../linked"])
@pytest.mark.parametrize("text", UNREADABLE.values(), ids=list(UNREADABLE))
def test_the_places_in_a_message(
    text: str, folder: str, compiler: str, project: Path
) -> None:
    """The header with the error, and all through which the compiler has come to it."""
    broken = write(project / "in c/broken.h", text)
    outer = write(project / "in c/outer.h", includes_of("broken.h"))
    write(project / "in c/good.h")
    (project / "linked").symlink_to("in c")
    source = write(project / "a.cpp", includes_of("good.h", "outer.h"))
    folder = f"-I{folder.format(project=project)}"
    options = (folder, "-fdiagnostics-color=always")
    each = entry(compiler, source, *options)
    message = "\n".join(refusal(each)[1])
    assert places_in(message, each.folder) == {source, outer, broken}


def test_only_errors_name_a_place(compiler: str, project: Path) -> None:
    """A warning about a header says nothing about why the source cannot be read."""
    write(project / "warns.h", "#warning seen\n")
    source = write(project / "a.cpp", includes_of("warns.h", "none.h"))
    each = entry(compiler, source, "-Wall")
    with pytest.raises(RefusedError) as error:
        asked(each)
    assert str(error.value) == f"{command_line(each, '-Wall')}\n{error.value.said}"
    assert places_in(error.value.said, each.folder) == {source}


@pytest.mark.parametrize("name", ["v:2/error.h", "one:234.h", "v:2/one:234.h"])
def test_a_name_that_looks_like_it_has_a_line(
    name: str, compiler: str, project: Path
) -> None:
    header = write(project / "include" / name, "#error no_way\n")
    source = write(project / "a.cpp", includes_of(name))
    each = entry(compiler, source, "-I../include")
    message = "\n".join(refusal(each)[1])
    assert places_in(message, each.folder) == {source, header}


def test_a_name_that_is_too_long_for_a_file(project: Path) -> None:
    header = write(project / "build/a.h")
    text = f"{'word ' * 100}localhost:8080: a.h:1: error"
    assert places_in(text, project / "build") == {header}


def test_places_in_any_language(project: Path) -> None:
    """Only what is a file counts, by its path from the folder of the compiler."""
    header = write(project / "in c/a b.h")
    folder = project / "build"
    texts = {
        "In Datei, eingebunden von ../in c/a b.h:3,": {header},
        f"{header}:3:1: Fehler: ../in c/a b.h:7": {header},
        "../in c/a b.h: No such file or directory": set(),
        "a b.h:1:1: error: in another folder": set(),
        "../in c:1:1: error: a folder": set(),
        "    1 | #include <x> // :1": set(),
        "": set(),
    }
    assert {text: places_in(text, folder) for text in texts} == texts


def test_a_compiler_that_fails_without_a_word(project: Path) -> None:
    each = stand_in(project, "exit 3")
    assert refusal(each) == (
        command_line(each),
        [f"{project}/compiler ended with status 3"],
    )


def test_a_compiler_that_is_not_there(project: Path) -> None:
    source = write(project / "a.cpp")
    with pytest.raises(ToolError) as error:
        asked(entry(f"{project}/none", source))
    assert str(error.value).startswith(f"cannot start {project}/none: ")


def test_a_compiler_that_does_not_answer(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(includers, "LIMIT_S", 0.5)
    with pytest.raises(NoAnswerError) as error:
        asked(stand_in(project, "exec sleep 60"))
    assert str(error.value).startswith("compiler gave no answer within 0.5 seconds; ")


def test_the_compiler_keeps_the_lock(project: Path, tmp_path: Path) -> None:
    each = stand_in(
        project,
        '[ -e "/proc/self/fd/$NUMBER" ] && is=held || is=free\n'
        'echo "devflow4qt: ../a.cpp $is"',
    )
    number = os.open(tmp_path, os.O_RDONLY)
    try:
        variables = {"NUMBER": (str(number),)}
        build = project / "build"
        assert ask_includes(each, variables, number) == {each.file, build / "held"}
        assert ask_includes(each, variables, None) == {each.file, build / "free"}
    finally:
        os.close(number)

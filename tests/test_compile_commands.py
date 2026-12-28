"""The commands of a build, and the copy of them that clang-tidy gets."""

import json
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import pytest

from devflow4qt.compile_commands import (
    COPY_FOLDER,
    Entry,
    for_question,
    hidden_in_unity,
    options_to_ask,
    read_entries,
    uses_module,
    write_copy,
)
from devflow4qt.output import ToolError
from devflow4qt.programs import CLANG_TIDY, Program
from tests.samples import CYRILLIC
from tests.support import (
    CLANG,
    configure,
    not_as_root,
    snapshot,
    write_project,
)

NAME: Final = "compile_commands.json"
# What the copy adds to each command, so that clang says nothing about its options.
SILENT: Final = (
    "-Wno-unknown-warning-option",
    "-Wno-ignored-gch",
    "-Wno-ignored-optimization-argument",
    "-Wno-unused-command-line-argument",
    "-Wno-invalid-command-line-argument",
)


@pytest.fixture
def build(tmp_path: Path) -> Path:
    # The space shows whether the commands are split as a shell does it.
    folder = tmp_path / "the project/build"
    folder.mkdir(parents=True)
    return folder


def touch(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_commands(build: Path, *entries: Mapping[str, object]) -> None:
    content = json.dumps(entries, ensure_ascii=False)
    (build / NAME).write_bytes(content.encode(errors="surrogateescape"))


def entry(*options: str, name: str = "a.cpp") -> Entry:
    """Return an entry with these options, as `read_entries()` gives it."""
    file = Path("/p/src", name)
    arguments = ("g++", *options, "-o", f"{name}.o", "-c", str(file))
    return Entry(file, Path("/p/build"), arguments, Path(f"/p/build/{name}.o"))


def copied(tmp_path: Path, *entries: Entry, refused: Sequence[str] = ()) -> list[Any]:
    """Return what the copy of these entries holds."""
    folder = tmp_path / COPY_FOLDER
    write_copy(entries, refused, folder)
    written: list[Any] = json.loads((folder / NAME).read_bytes())
    return written


def options_in_copy(
    tmp_path: Path, *options: str, refused: Sequence[str] = ()
) -> list[str]:
    """Return what the copy makes of the options of a command."""
    (written,) = copied(tmp_path, entry(*options), refused=refused)
    arguments: list[str] = written["arguments"]
    compiler, *others = arguments
    count = len(entry().arguments) - 1 + len(SILENT)
    assert compiler == "g++"
    assert tuple(others[-count:]) == (*entry().arguments[1:], *SILENT)
    return others[:-count]


# --- Entries


def test_an_entry_as_cmake_writes_it(build: Path) -> None:
    source = touch(build.parent / "src/a.cpp")
    built = touch(build / "CMakeFiles/app.dir/src/a.cpp.o")
    write_commands(
        build,
        {
            "directory": str(build),
            "command": '/usr/bin/c++ -DNAME="\\"x y\\"" -o CMakeFiles/app.dir/src/a.cpp.o '
            f'-c "{source}"',
            "file": str(source),
            "output": "CMakeFiles/app.dir/src/a.cpp.o",
        },
    )
    arguments = (
        "/usr/bin/c++",
        '-DNAME="x y"',
        "-o",
        "CMakeFiles/app.dir/src/a.cpp.o",
        "-c",
        str(source),
    )
    assert read_entries(build) == [Entry(source, build, arguments, built)]


def test_a_list_of_arguments_and_relative_paths(build: Path) -> None:
    source = touch(build.parent / "src/a.cpp")
    folder = build / "sub"
    built = touch(folder / "a.o")
    arguments = ("g++", "-c", "../../src/a.cpp", "-o", "a.o")
    write_commands(
        build,
        {"directory": str(folder), "arguments": arguments, "file": "../../src/a.cpp"},
    )
    assert read_entries(build) == [Entry(source, folder, arguments, built)]


def test_a_source_behind_a_link(build: Path) -> None:
    source = touch(build.parent / "src/a.cpp")
    touch(build / "a.o")
    link = build.parent / "link"
    link.symlink_to("src")
    arguments = ("g++", "-o", "a.o", "-c", str(link / "a.cpp"))
    write_commands(
        build,
        {"directory": str(build), "arguments": arguments, "file": arguments[-1]},
    )
    assert read_entries(build) == [Entry(source, build, arguments, build / "a.o")]


def test_a_source_in_two_targets(build: Path) -> None:
    source = touch(build.parent / "a.cpp")
    objects = [touch(build / "one.o"), touch(build / "two.o")]
    commands = [("g++", "-o", path.name, "-c", str(source)) for path in objects]
    write_commands(
        build,
        *(
            {"directory": str(build), "arguments": command, "file": str(source)}
            for command in commands
        ),
    )
    assert read_entries(build) == [
        Entry(source, build, command, path)
        for command, path in zip(commands, objects, strict=True)
    ]


def test_what_the_build_has_not_compiled(build: Path) -> None:
    """Only what has an object file was compiled, and one without `-o` has none."""
    source = touch(build.parent / "a.cpp")
    touch(build / "a.o")
    commands = (
        ("g++", "-o", "other.o", "-c", str(source)),
        ("g++", "-c", str(source)),
        ("g++", "-c", str(source), "-o"),
    )
    write_commands(
        build,
        *(
            {"directory": str(build), "arguments": command, "file": str(source)}
            for command in commands
        ),
    )
    assert read_entries(build) == []


def test_entries_whose_object_file_is_not_there(build: Path) -> None:
    """Without one a command still says how its source is compiled, when asked for."""
    source = touch(build.parent / "a.cpp")
    command = ("g++", "-o", "a.o", "-c", str(source))
    without = ("g++", "-c", str(source))  # names no object file at all
    write_commands(
        build,
        *(
            {"directory": str(build), "arguments": each, "file": str(source)}
            for each in (command, without)
        ),
    )
    assert read_entries(build) == []
    assert read_entries(build, only_compiled=False) == [
        Entry(source, build, command, build / "a.o")
    ]


@pytest.mark.parametrize("is_absolute", [False, True], ids=["relative", "absolute"])
def test_the_output_of_an_entry_names_its_object(
    build: Path, *, is_absolute: bool
) -> None:
    """CMake can write another name into the command than the file that it makes."""
    source = touch(build.parent / "a.cpp")
    real, other = build / "a$.o", build / "a$$.o"
    command = ("g++", "-o", other.name, "-c", str(source))
    write_commands(
        build,
        {
            "directory": str(build),
            "arguments": command,
            "file": str(source),
            "output": str(real) if is_absolute else real.name,
        },
    )
    expected = [Entry(source, build, command, real)]
    touch(other)
    assert read_entries(build) == []
    assert read_entries(build, only_compiled=False) == expected
    touch(real)
    assert read_entries(build) == expected


def test_the_objects_of_sources_with_odd_names(
    programs: Mapping[str, Program], tmp_path: Path
) -> None:
    names = ("dol$lar.cpp", "sp ace.cpp")
    project = write_project(
        tmp_path / "the project",
        'add_library(odd OBJECT "src/dol$lar.cpp" "src/sp ace.cpp")\n',
        languages="CXX",
        files={f"src/{name}": "" for name in names},
    )
    build = project / "build"
    options = ("-G", "Ninja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON")
    assert configure(programs, project, *options).returncode == 0
    planned = read_entries(build, only_compiled=False)
    ninja = [str(programs["ninja"].path), "-C", str(build), "-j", "2"]
    subprocess.run(ninja, check=True, capture_output=True)
    entries = read_entries(build)
    assert entries == planned
    assert sorted(entry.file for entry in entries) == [
        project / "src" / name for name in names
    ]
    assert {entry.object for entry in entries} == set(build.rglob("*.cpp.o"))


def test_names_that_are_no_text(build: Path) -> None:
    """The bytes of a name stay as they are, also in the copy."""
    name = os.fsdecode(b"\xff.cpp")
    source = touch(build.parent / f"{CYRILLIC}/{name}")
    touch(build / "a.o")
    write_commands(
        build,
        {
            "directory": str(build),
            "command": f"g++ -o a.o -c '{source}'",
            "file": str(source),
        },
    )
    (found,) = read_entries(build)
    assert found.file == source
    write_copy([found], (), build / COPY_FOLDER)
    assert os.fsencode(source) in (build / COPY_FOLDER / NAME).read_bytes()


def test_a_build_without_commands(build: Path) -> None:
    with pytest.raises(ToolError) as error:
        read_entries(build)
    assert str(error.value) == (
        f"{build / NAME} is not there, so nobody knows how the sources are compiled; "
        "leave CMAKE_EXPORT_COMPILE_COMMANDS switched on, in the project, in the preset "
        "and in -D, and build at least one source"
    )


@pytest.mark.parametrize(
    "content",
    [
        "",
        "7",
        "[7]",
        '["text"]',
        "[{}]",
        '[{"directory": "/", "file": "a.cpp"}]',
        '[{"directory": "/", "file": 7, "arguments": ["-o", "bin"]}]',
        '[{"directory": "/", "file": "a.cpp", "command": "g++ \'"}]',
    ],
)
def test_a_file_that_is_no_list_of_commands(build: Path, content: str) -> None:
    touch(build / NAME, content)
    with pytest.raises(ToolError) as error:
        read_entries(build)
    assert str(error.value) == (
        f"{build / NAME} is no list of commands of a compiler; make sure that only "
        "CMake writes this file"
    )


@not_as_root
def test_a_file_that_nobody_may_read(build: Path) -> None:
    touch(build / NAME, "[]").chmod(0)
    with pytest.raises(ToolError) as error:
        read_entries(build)
    assert str(error.value) == (
        f"cannot read {build / NAME}: Permission denied; allow reading it"
    )


# --- Unity builds


def unity(build: Path, text: str, *options: str) -> Entry:
    file = touch(build / "CMakeFiles/app.dir/Unity/unity_0_cxx.cxx", text)
    return Entry(file, build, ("g++", *options, "-c", str(file)), build / "unity.o")


def test_sources_in_a_unity_build(build: Path) -> None:
    first, second = (touch(build.parent / f"src/{name}.cpp") for name in "ab")
    text = (
        "/* generated by CMake */\n\n"
        "/* NOLINTNEXTLINE(bugprone-suspicious-include) */\n"
        f'#include "{first}"\n\n#undef X\n'
        f'#include "{build.parent}/src/../src/b.cpp"\n\n'
    )
    ordinary = entry()
    assert hidden_in_unity([ordinary, unity(build, text)]) == {first, second}


def test_a_unity_build_that_can_be_moved(build: Path) -> None:
    """CMake names a file by a folder of `-I`, and what it has made by that of the file."""
    source = touch(build.parent / "src/a.cpp")
    made = touch(build / "made.cpp")
    text = '#include "src/a.cpp"\n#include "../../../made.cpp"\n#include "none.cpp"\n'
    options = ("-I/none", f"-I{build.parent}")
    assert hidden_in_unity([unity(build, text, *options)]) == {source, made}


def test_a_unity_build_that_is_gone(build: Path) -> None:
    gone = unity(build, "")
    gone.file.unlink()
    with pytest.raises(ToolError) as error:
        hidden_in_unity([gone])
    assert str(error.value) == (
        f"cannot read {gone.file}: No such file or directory; allow reading it"
    )


def test_a_source_with_a_name_like_a_unity_build(build: Path) -> None:
    named = touch(build.parent / "Unity/unity_0.cpp", '#include "a.cpp"\n')
    touch(named.with_name("a.cpp"))
    found = Entry(named, build, ("g++", "-c", str(named)), build / "a.o")
    assert hidden_in_unity([found]) == set()


# --- Modules


@pytest.mark.parametrize(
    "option", ["-fmodule-mapper=a.o.modmap", "@a.o.modmap"], ids=["gcc", "clang"]
)
def test_a_source_that_the_scan_has_found_modules_in(
    option: str, tmp_path: Path
) -> None:
    """GCC 14 is the first one for which CMake looks for modules."""
    named = Entry(tmp_path / "a.cpp", tmp_path, ("g++", option), tmp_path / "a.o")
    assert not uses_module(named)
    touch(tmp_path / "a.o.modmap", "$root .\n")
    assert not uses_module(named)
    touch(tmp_path / "a.o.modmap", "$root .\none CMakeFiles/demo.dir/one.gcm\n")
    assert uses_module(named)
    # An earlier run can have left the file, and the build scans no more.
    unnamed = named._replace(arguments=("g++", "@options", "a.o.modmap"))
    assert not uses_module(unnamed)


# --- Options that clang may refuse


def test_the_options_to_ask_about() -> None:
    first = entry(
        "-fno-gcse", "-O2", "-DX", "-Wall", "-mavx", "-g", "-gctf", "-std=c++20"
    )
    second = entry("-mavx", "-fmodule-mapper=b.modmap", name="b.cpp")
    assert options_to_ask([first, second]) == [
        "-fno-gcse",
        "-mavx",
        "-g",
        "-gctf",
        "-fmodule-mapper=b.modmap",
    ]


def test_an_option_that_is_handed_on_is_no_question() -> None:
    """clang refuses `-fno-pch-timestamp` itself, but takes it behind `-Xclang`."""
    handed_on = ("-Xclang", "-fno-pch-timestamp", "-Xassembler", "-gz")
    assert options_to_ask([entry(*handed_on, "-fPIC")]) == ["-fPIC"]


# --- The copy


def test_the_entries_of_the_copy(tmp_path: Path) -> None:
    first, second = entry("-DX=a b"), entry("-O2", name="b.cpp")
    assert copied(tmp_path, first, second) == [
        {
            "directory": "/p/build",
            "file": "/p/src/a.cpp",
            "arguments": [*first.arguments, *SILENT],
            "output": "/p/build/a.cpp.o",
        },
        {
            "directory": "/p/build",
            "file": "/p/src/b.cpp",
            "arguments": [*second.arguments, *SILENT],
            "output": "/p/build/b.cpp.o",
        },
    ]


def test_warnings_are_no_errors_in_the_copy(tmp_path: Path) -> None:
    options = (
        *(
            "-Werror",
            "-Wall",
            "-Werror=format",
            "-Wno-error=format",
            "-pedantic-errors",
        ),
        *("-Xclang", "-Werror", "-Werrors-of-a-name", "-Wfatal-errors"),
    )
    assert options_in_copy(tmp_path, *options) == [
        *("-Wall", "-Wno-error=format", "-pedantic"),
        *("-Werrors-of-a-name", "-Wfatal-errors"),
    ]


def test_no_option_of_the_copy_switches_all_warnings_off(tmp_path: Path) -> None:
    """With it clang-tidy leaves out what `clang-diagnostic-*` finds."""
    options = ("-Wall", "-w", "-Wno-format", "-Xclang", "-w", "-O2")
    assert options_in_copy(tmp_path, *options) == ["-Wall", "-Wno-format", "-O2"]


def test_refused_options_are_not_in_the_copy(tmp_path: Path) -> None:
    options = ("-fno-gcse", "-gctf", "-O2", "-fno-gcse-las", "-Xclang", "-gctf")
    assert options_in_copy(tmp_path, *options, refused=["-fno-gcse", "-gctf"]) == [
        *("-O2", "-fno-gcse-las", "-Xclang", "-gctf")
    ]


def test_a_precompiled_header_of_clang(tmp_path: Path) -> None:
    """The text of the header follows its binary form, and is enough."""
    options = (
        *("-Winvalid-pch", "-Xclang", "-include-pch", "-Xclang", "/p/pch.hxx.pch"),
        *("-Xclang", "-include", "-Xclang", "/p/pch.hxx", "-O2"),
    )
    assert options_in_copy(tmp_path, *options) == [
        *("-Winvalid-pch", "-Xclang", "-include", "-Xclang", "/p/pch.hxx", "-O2")
    ]


# What CMake writes for a precompiled header, with the line of GCC or of clang.
PRECOMPILED: Final = """\
/* generated by CMake */

{pragma}
#ifdef __cplusplus
#include "{header}"
#include <vector>
#endif // __cplusplus
"""
OF_GCC: Final = "#pragma GCC system_header"
OF_CLANG: Final = "#pragma clang system_header"


def precompiled(
    build: Path,
    target: str,
    *,
    name: str = "cmake_pch.hxx",
    pragma: str = OF_GCC,
    header: str = "/p/a.h",
) -> tuple[Path, bytes]:
    """Write such a file, and return it with the text that its copy has."""
    path = build / f"CMakeFiles/{target}.dir/{name}"
    touch(path, PRECOMPILED.format(pragma=pragma, header=header))
    return path, PRECOMPILED.format(pragma="", header=header).encode()


def headers_in(folder: Path) -> dict[str, bytes]:
    """Return what is beside the commands of a copy, by its path."""
    return {
        str(path): path.read_bytes() for path in folder.iterdir() if path.name != NAME
    }


@pytest.mark.parametrize(
    ("pragma", "handed_on"), [(OF_GCC, ()), (OF_CLANG, ("-Xclang",))]
)
def test_the_text_of_a_precompiled_header(
    pragma: str, handed_on: Sequence[str], build: Path, tmp_path: Path
) -> None:
    """With the line of CMake clang takes all that it includes for the system."""
    header, text = precompiled(build, "app", pragma=pragma)
    before = snapshot(build)
    include = [*handed_on, "-include", *handed_on]
    options = options_in_copy(tmp_path, *include, str(header), "-O2")
    copy = str(tmp_path / COPY_FOLDER / "0-cmake_pch.hxx")
    assert options == [*include, copy, "-O2"]
    assert headers_in(tmp_path / COPY_FOLDER) == {copy: text}
    assert snapshot(build) == before


def test_the_precompiled_headers_of_several_targets(
    build: Path, tmp_path: Path
) -> None:
    """Each target has one for each language, and can take that of another target."""
    texts = {
        "one": precompiled(build, "one", header="/p/one.h"),
        "two": precompiled(build, "two", header="/p/two.h"),
        "c of two": precompiled(build, "two", name="cmake_pch.h", header="/p/c.h"),
    }
    taken = ("one", "two", "one", "c of two")
    entries = [entry("-include", str(texts[each][0])) for each in taken]
    commands = copied(tmp_path, *entries)
    found = headers_in(tmp_path / COPY_FOLDER)
    copies = [each["arguments"][2] for each in commands]
    assert [found[copy] for copy in copies] == [texts[each][1] for each in taken]
    assert len(found) == len(texts)


@pytest.mark.parametrize(
    ("name", "pragma"),
    [
        ("pch/cmake_pch.hxx", OF_GCC),
        ("CMakeFiles/app.dir/pch.hxx", OF_GCC),
        ("CMakeFiles/app.dir/cmake_pch.hxx", "// no line of CMake"),
        ("CMakeFiles/app.dir/cmake_pch.hxx", None),
    ],
    ids=["another place", "another name", "without the line", "not there"],
)
def test_a_header_that_cmake_has_not_written(
    name: str, pragma: str | None, build: Path, tmp_path: Path
) -> None:
    """The project itself can want its headers to be silent."""
    path = build / name
    if pragma is not None:
        touch(path, PRECOMPILED.format(pragma=pragma, header="/p/a.h"))
    options = ("-include", str(path))
    assert options_in_copy(tmp_path, *options) == list(options)
    assert headers_in(tmp_path / COPY_FOLDER) == {}


@not_as_root
def test_a_precompiled_header_that_nobody_may_read(build: Path) -> None:
    header, _ = precompiled(build, "app")
    header.chmod(0)
    with pytest.raises(ToolError) as error:
        write_copy([entry("-include", str(header))], (), build / COPY_FOLDER)
    assert (
        str(error.value) == f"cannot read {header}: Permission denied; allow reading it"
    )


@pytest.mark.parametrize("name", ["../../config.h", "near \\1 by.h"])
def test_a_relative_include_in_a_precompiled_header(
    name: str, build: Path, tmp_path: Path
) -> None:
    """The compiler looks for it first beside the file, and the copy is elsewhere."""
    header, _ = precompiled(build, "app", header=name)
    found = touch(header.parent / name)
    commands = copied(tmp_path, entry("-include", str(header)))
    copy = Path(commands[0]["arguments"][2]).read_text(encoding="utf-8")
    assert copy == PRECOMPILED.format(pragma="", header=header.parent / name)
    assert Path(copy.split('"')[1]).samefile(found)


def test_an_include_that_is_not_beside_a_precompiled_header(
    build: Path, tmp_path: Path
) -> None:
    """The compiler finds it by the folders of the command, also from the copy."""
    header, text = precompiled(build, "app", header="elsewhere.h")
    copied(tmp_path, entry("-include", str(header)))
    assert list(headers_in(tmp_path / COPY_FOLDER).values()) == [text]


def test_an_option_that_hands_on_nothing(tmp_path: Path) -> None:
    file = entry().file
    broken = Entry(
        file, Path("/p"), ("g++", "-c", str(file), "-Xclang"), Path("/p/a.o")
    )
    (written,) = copied(tmp_path, broken)
    assert written["arguments"] == [*broken.arguments, *SILENT]


@not_as_root
def test_a_copy_that_cannot_be_written(build: Path) -> None:
    build.chmod(0o500)
    with pytest.raises(ToolError) as error:
        write_copy([entry()], (), build / COPY_FOLDER)
    build.chmod(0o700)
    assert str(error.value) == (
        f"cannot write {build / COPY_FOLDER}: Permission denied; make room, or allow writing "
        "there"
    )


def in_the_way(path: Path) -> str:
    return (
        f"{path} is there already, but only this command may make it; let the project "
        "use another name"
    )


@pytest.mark.parametrize(
    "what", ["a folder", "a file", "a link to a folder", "a link to nothing"]
)
def test_a_place_of_the_copy_that_is_taken(
    what: str, build: Path, tmp_path: Path
) -> None:
    """The build can have made it, and a link could lead to files of the user."""
    outside = touch(tmp_path / "outside" / NAME, "mine")
    folder = build / COPY_FOLDER
    if what == "a folder":
        folder.mkdir()
    elif what == "a file":
        touch(folder)
    elif what == "a link to a folder":
        folder.symlink_to(outside.parent)
    else:
        folder.symlink_to(tmp_path / "nothing")
    before = snapshot(tmp_path)
    with pytest.raises(ToolError) as error:
        write_copy([entry()], (), folder)
    assert str(error.value) == in_the_way(folder)
    assert snapshot(tmp_path) == before


def test_a_link_that_comes_into_the_folder_of_the_copy(
    build: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Something else can write into the new folder before the tool does."""
    outside = touch(tmp_path / "outside", "mine")
    copy = build / COPY_FOLDER / NAME
    make = Path.mkdir

    def and_link(folder: Path) -> None:
        make(folder)
        copy.symlink_to(outside)

    monkeypatch.setattr(Path, "mkdir", and_link)
    with pytest.raises(ToolError) as error:
        write_copy([entry()], (), copy.parent)
    assert str(error.value) == in_the_way(copy)
    assert outside.read_text(encoding="utf-8") == "mine"


# --- The command for a question to the compiler of the build


@pytest.mark.parametrize(
    "options",
    [
        ("-c", "-o", "a.o"),
        ("-oa.o",),
        ("-MD", "-MMD", "-MP", "-MG", "-M", "-MM"),
        ("-MF", "a.d", "-MT", "a.o", "-MQ", "a.o", "-MJ", "a.json"),
        ("-MFa.d", "-MTa.o", "-MQa.o", "-MJa.json"),
        ("-Wp,-MD,a.d", "-Wp,-MMD,a.d"),
        ("-ftime-trace", "-ftime-trace=traces"),
        ("-serialize-diagnostics", "a.dia", "--serialize-diagnostics", "b.dia"),
        ("-fdiagnostics-format=sarif-file",),
        ("-Werror", "-Werror=format", "-pedantic-errors", "-Xclang", "-Werror"),
        ("-Xclang", "-include-pch", "-Xclang", "/p/pch.hxx.pch"),
    ],
)
def test_options_that_the_question_is_asked_without(options: tuple[str, ...]) -> None:
    """They write a file, make a warning an error, or name what need not be there."""
    command = ("g++", "-I../include", *options, "/p/a.cpp")
    assert for_question(command) == ["g++", "-I../include", "/p/a.cpp"]


def test_options_that_the_question_keeps() -> None:
    command = (
        *("g++", "-DX=-o", "-std=c++20", "-include", "/p/a.h", "-isystem", "/p/s"),
        *("-Winvalid-pch", "-w", "-Wall", "-Wno-error=format", "-Werrors-of-a-name"),
        *("-Xclang", "-include", "-Xclang", "/p/pch.hxx", "-Wp,-D_X"),
        *("-ftime-report", "-x", "c++", "-Xclang"),
    )
    assert for_question(command) == list(command)


def test_an_option_without_its_value() -> None:
    assert for_question(("g++", "a.cpp", "-o")) == ["g++", "a.cpp"]


# --- What CMake really writes


def test_the_commands_of_a_real_build(
    programs: Mapping[str, Program], tmp_path: Path
) -> None:
    project = write_project(
        tmp_path / "the project",
        "add_library(plain STATIC src/a.cpp src/c.c)\n"
        "add_library(together STATIC src/a.cpp src/b.cpp)\n"
        "set_target_properties(together PROPERTIES UNITY_BUILD ON)\n"
        "add_library(moved STATIC src/d.cpp src/e.cpp)\n"
        "set_target_properties(moved PROPERTIES\n"
        "    UNITY_BUILD ON UNITY_BUILD_RELOCATABLE ON)\n"
        "add_library(later EXCLUDE_FROM_ALL src/later.cpp)\n",
        languages="C CXX",
        files={
            f"src/{name}": f"int {name[0]}_of_test;\n"
            for name in ("a.cpp", "b.cpp", "c.c", "d.cpp", "e.cpp", "later.cpp")
        },
    )
    build, source = project / "build", project / "src"
    options = ("-G", "Ninja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON")
    assert configure(programs, project, *options).returncode == 0
    assert read_entries(build) == []
    ninja = [str(programs["ninja"].path), "-C", str(build), "-j", "2"]
    subprocess.run(ninja, check=True, capture_output=True)
    entries = read_entries(build)
    names = {each.file for each in entries if each.file.is_relative_to(source)}
    assert names == {source / "a.cpp", source / "c.c"}
    hidden = {source / f"{name}.cpp" for name in "abde"}
    assert hidden_in_unity(entries) == hidden


@pytest.mark.parametrize("compiler", ["g++", CLANG], ids=["gcc", "clang"])
def test_findings_in_what_a_real_build_precompiles(
    compiler: str, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    """Those in headers of the project, and none in headers of others."""
    if not compiler:
        pytest.skip("clang++ is not there")
    finding = "inline int *{}() {{ return 0; }}\n"
    names = ("own", "by_name", "of_others", "of_others_by_path")
    project = write_project(
        tmp_path / "the project",
        "include_directories(include)\n"
        "include_directories(SYSTEM others)\n"
        "add_library(demo STATIC src/a.cpp)\n"
        "target_precompile_headers(demo PRIVATE include/own.h <by_name.h> <vector>\n"
        '    <of_others.h> others/of_others_by_path.h [["last.h"]])\n'
        "add_library(second STATIC src/b.cpp)\n"
        "target_precompile_headers(second REUSE_FROM demo)\n",
        languages="CXX",
        files={
            **{
                f"{'others' if 'others' in name else 'include'}/{name}.h": (
                    finding.format(name)
                )
                for name in names
            },
            "include/last.h": finding.format("last"),
            "src/a.cpp": "std::vector<int> a;\n",
            "src/b.cpp": "std::vector<int> b;\n",
        },
    )
    options = ("-G", "Ninja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON")
    answer = configure(programs, project, *options, f"-DCMAKE_CXX_COMPILER={compiler}")
    assert answer.returncode == 0, answer.stderr
    sources = [project / "src/a.cpp", project / "src/b.cpp"]
    entries = [
        each
        for each in read_entries(project / "build", only_compiled=False)
        if each.file in sources
    ]
    folder = project / "build" / COPY_FOLDER
    write_copy(entries, (), folder)
    for source in sources:
        looked = subprocess.run(
            [
                *(programs[CLANG_TIDY].path, "--checks=-*,modernize-use-nullptr"),
                *("--header-filter=.*", "-p", folder, source),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert looked.returncode == 0, looked.stdout
        places = re.findall(r"^(.+):1:\d+: warning: ", looked.stdout, re.MULTILINE)
        assert places == [
            str(project / f"include/{name}.h") for name in ("by_name", "last", "own")
        ]

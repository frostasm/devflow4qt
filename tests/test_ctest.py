"""What CTest says about a build folder, with the real CTest."""

# The module is imported as a whole: pytest would take its `Test` and `test_files`
# for tests.
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import ctest
from devflow4qt.cmake import Executable
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import Command, Value
from devflow4qt.programs import Program
from tests.processes import LIMIT_S, marked, started, unique_mark, wait_until
from tests.support import configure, not_as_root, write_project

TEST_FILE: Final = "CTestTestfile.cmake"

# Everything that makes CMake write a test file in another form: names and arguments
# with signs, both kinds of `add_test()`, properties, configurations, folders whose
# names need brackets, and a folder outside of the build folder.
EVERY_FORM: Final = r"""
add_subdirectory(early)
enable_testing()
add_subdirectory("sub dir")
add_subdirectory(dollar "${CMAKE_BINARY_DIR}/d$e")
add_subdirectory(quote "${CMAKE_BINARY_DIR}/a\"b$c ]] (d);e")
add_subdirectory(outer "${CMAKE_BINARY_DIR}/../outside")
add_test(NAME plain COMMAND true)
add_test(NAME [==[we"ird\ $x (y) [z] ]] #;]==]
    COMMAND true "" [==[a"b\c]==] "tab	x" "br]=]" "a$b")
add_test(NAME cfg COMMAND true CONFIGURATIONS Release Debug)
add_test(NAME odd COMMAND true CONFIGURATIONS "My (odd)+ Config.1")
add_test(NAME built COMMAND echo $<CONFIG>)
add_test(old true "a b" "c\"d")
add_test(NAME "two
lines" COMMAND echo "#[[ no comment
subdirs([[early]]) )" "\"
\\")
set_tests_properties(plain PROPERTIES
    LABELS "a;b" ENVIRONMENT "X=1;Y=\"q\"" WILL_FAIL TRUE)
set_directory_properties(PROPERTIES LABELS dirlabel)
"""
EVERY_FOLDER: Final = {
    "early/CMakeLists.txt": "",
    "sub dir/CMakeLists.txt": "add_test(NAME in_sub COMMAND true)\n",
    "dollar/CMakeLists.txt": "add_test(NAME in_dollar COMMAND true)\n",
    "quote/CMakeLists.txt": "add_test(NAME in_quote COMMAND true)\n",
    "outer/CMakeLists.txt": "add_test(NAME outside COMMAND true)\n",
}
# Its two lists of tests can be switched off on their own.
SWITCHES: Final = """
option(ROOT_TESTS "" ON)
add_subdirectory(child)
if(ROOT_TESTS)
    enable_testing()
    add_test(NAME root COMMAND true)
endif()
"""
CHILD: Final = """
option(CHILD_TESTS "" ON)
if(CHILD_TESTS)
    enable_testing()
    add_test(NAME child COMMAND true)
endif()
"""
CONFIGURATION: Final = 'CTEST_CONFIGURATION_TYPE MATCHES "^([Dd][Ee][Bb][Uu][Gg])$"'


def configured(programs: Mapping[str, Program], project: Path, *options: str) -> Path:
    """Configure a project and return its build folder."""
    run = configure(programs, project, *options)
    assert run.returncode == 0, run.stderr
    return project / "build"


def written(folder: Path, text: str) -> Path:
    """Write a test file by hand and return its folder."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / TEST_FILE).write_text(text, encoding="utf-8")
    return folder


def identity(file: Path) -> tuple[int, int]:
    status = file.stat()
    return status.st_ino, status.st_mtime_ns


def is_certain(folder: Path) -> bool:
    return ctest.is_decided(ctest.test_files(folder))


# --- The test files


@pytest.mark.parametrize("generator", ["Ninja", "Ninja Multi-Config"])
def test_what_cmake_writes_is_certain(
    generator: str, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "project", EVERY_FORM, files=EVERY_FOLDER)
    build = configured(programs, project, "-G", generator)
    files = ctest.test_files(build)
    folders = [
        *(build, build / "sub dir", build / "d$e"),
        *(build / 'a"b$c ]] (d);e', project / "outside"),
    ]
    assert files == {
        folder / TEST_FILE: identity(folder / TEST_FILE) for folder in folders
    }
    assert next(iter(files)) == build / TEST_FILE
    assert ctest.is_decided(files)


@pytest.mark.parametrize("folder", ["build", "nowhere"])
def test_a_folder_without_a_test_file_has_none(folder: str, tmp_path: Path) -> None:
    (tmp_path / "build").mkdir()
    assert ctest.test_files(tmp_path / folder) == {}
    assert ctest.is_decided({})


@pytest.mark.parametrize("fresh", [(), ("--fresh",)], ids=["again", "fresh"])
def test_an_old_file_keeps_its_identity(
    fresh: tuple[str, ...], programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path, SWITCHES, files={"child/CMakeLists.txt": CHILD})
    build = configured(programs, project)
    root, child = build / TEST_FILE, build / "child" / TEST_FILE
    first = ctest.test_files(build)
    # Only the folder below is switched off: CMake leaves its file alone.
    configured(programs, project, *fresh, "-DCHILD_TESTS=OFF", "-DROOT_TESTS=ON")
    second = ctest.test_files(build)
    assert list(second) == [root, child]
    assert second[root] != first[root]
    assert second[child] == first[child]
    # Now the build folder itself has an old file, and the one below is new.
    configured(programs, project, *fresh, "-DCHILD_TESTS=ON", "-DROOT_TESTS=OFF")
    third = ctest.test_files(build)
    assert third[root] == second[root]
    assert third[child] != second[child]


def test_a_folder_that_is_named_twice_is_read_once(tmp_path: Path) -> None:
    written(tmp_path, 'subdirs("a")\nsubdirs("a")\nsubdirs(".")\n')
    written(tmp_path / "a", 'subdirs("..")\nsubdirs("../a")\n')
    assert list(ctest.test_files(tmp_path)) == [
        tmp_path / TEST_FILE,
        tmp_path / "a" / TEST_FILE,
    ]


@pytest.mark.parametrize(
    ("argument", "folder"),
    [
        (r'"a\$b"', "a$b"),
        (r'"a\"b\\c"', r'a"b\c'),
        (r'"a\;b"', "a;b"),
        ('"a b (c) #d"', "a b (c) #d"),
        ("[[a$b]]", "a$b"),
        (r"[=[a]] \"b]=]", r"a]] \"b"),
        ('"first" "second"', "second"),
    ],
)
def test_the_names_of_folders_are_texts_of_cmake(
    argument: str, folder: str, tmp_path: Path
) -> None:
    written(tmp_path, f"subdirs({argument})\n")
    written(tmp_path / folder, 'add_test("a" "true")\n')
    assert tmp_path / folder / TEST_FILE in ctest.test_files(tmp_path)
    assert is_certain(tmp_path)


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   ",
        "# a comment",
        "  # [[ no comment in brackets",
        'add_test("a" "true")',
        '    add_test("a" "true")',
        'add_test("a\tb" "true")',
        '  add_test([=[a]] b]=] "x y" "\\"" word)',
        "  add_test([[a]] NOT_AVAILABLE)",
        'set_tests_properties("a" PROPERTIES  LABELS "x;y")',
        'set_directory_properties(PROPERTIES LABELS "x")',
        'subdirs("a")',
        f"if({CONFIGURATION})",
        f"  elseif({CONFIGURATION})",
        "else()",
        "  endif()",
        'else("x")',
        'add_test("a\nb" "true")',
        'add_test("a"\n    [[x\ny]]\r\n\tword\n)',
        'add_test("a" "true") # more',
        '#[==[\ninclude("x")\n#]==]',
        '#[[a]] add_test("a" "true")',
        r'add_test(io\ \(fast\)\" "true")',
        'add_test(f(x (y)) "true")',
        'add_test(a"b c"d "true")',
        'add_test("a" # one ) of (\n    "true" #[[ ) ]] word)',
    ],
)
def test_text_of_cmake_is_certain(line: str, tmp_path: Path) -> None:
    written(tmp_path, f"{line}\n")
    assert is_certain(tmp_path)
    written(tmp_path, line)
    assert is_certain(tmp_path)


@pytest.mark.parametrize(
    "text",
    [
        'include("other.cmake")',
        '  include("other.cmake")',
        "execute_process(COMMAND true)",
        'add_test_more("a" "true")',
        'ADD_TEST ("a" "true")',
        'add_test("a" "true"',
        'add_test("a" "true\\")',
        'add_test("a" [[true)',
        'add_test("a" "true") include("x")',
        'add_test([[a]]) include("x" [[b]])',
        '#[[a]] include("x")',
        '#[==[\ninclude("x")\n#]=]',
        'add_test("a" "true") add_test("b" "true")',
        'add_test(f(x "true")',
        'add_test(f)x) "true")',
        'if(CTEST_CONFIGURATION_TYPE OR EXISTS "x")',
        f'if({CONFIGURATION} OR EXISTS "x")',
        'if(CTEST_CONFIGURATION_TYPE MATCHES "Debug")',
        f"while({CONFIGURATION})",
        "subdirs(a)",
        'subdirs("${a}")',
        'subdirs("a") include("x")',
        "add_test",
        "word",
    ],
)
def test_anything_else_is_not_certain(text: str, tmp_path: Path) -> None:
    written(tmp_path, f'add_test("first" "true")\n{text}\n')
    assert not is_certain(tmp_path)


def test_a_file_in_a_folder_below_can_make_it_uncertain(tmp_path: Path) -> None:
    written(tmp_path, 'subdirs("a")\n')
    written(tmp_path / "a", 'include("other.cmake")\n')
    assert not is_certain(tmp_path)


@pytest.mark.parametrize("script", ["CTestCustom.cmake", "CTestCustom.ctest"])
def test_a_script_that_ctest_runs_when_it_lists(script: str, tmp_path: Path) -> None:
    written(tmp_path, 'subdirs("a")\n')
    written(tmp_path / "a", 'add_test("a" "true")\n')
    # CTest reads only the one of the build folder.
    (tmp_path / "a" / script).write_text("", encoding="utf-8")
    assert is_certain(tmp_path)
    (tmp_path / script).write_text("", encoding="utf-8")
    files = ctest.test_files(tmp_path)
    assert list(files) == [tmp_path / TEST_FILE, tmp_path / "a" / TEST_FILE]
    assert not ctest.is_decided(files)


def test_a_project_whose_list_only_ctest_knows(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    body = 'set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES "other.cmake")\n'
    project = write_project(tmp_path, f"enable_testing()\n{body}")
    assert not is_certain(configured(programs, project))


@pytest.mark.parametrize(
    "text",
    [
        'add_test("echo" "/bin/echo" "prefix\nsubdirs([[{0}]])\nsuffix")\n',
        "add_test([=[echo]=] [=[prefix\nsubdirs([[{0}]])\nsuffix]=])\n",
        'add_test("echo" "say \\"\nsubdirs([[{0}]])\n")\n',
        '#[[\nsubdirs("{0}")\n]]\n',
        "#[==[ ]] ]=]\nsubdirs([[{0}]])\n]==]\n",
        '# subdirs("{0}")\n',
        # CTest cannot read these, and then it runs none of their commands.
        'subdirs("{0}")\n#[[\n',
        'subdirs("{0}")\nadd_test("a\n',
        'subdirs("{0}") subdirs("{0}")\n',
        'add_test("a" "true") #[[x]] subdirs("{0}")\n',
        # Another command, whose words are folders too.
        'add_test("a" "{0}")\n',
    ],
    ids=[
        *("argument", "argument in brackets", "after a quotation mark"),
        *("comment in brackets", "longer brackets", "comment"),
        *("open comment", "open argument", "one line", "comment in one line"),
        "word of a test",
    ],
)
def test_a_folder_that_only_seems_to_be_named(text: str, tmp_path: Path) -> None:
    """The file in it can be that of another project."""
    other = f'{HEADER}add_test("a" "true")\n'
    file = written(tmp_path / "other", other) / TEST_FILE
    build = tmp_path / "build"
    written(build, HEADER + text.replace("{0}", str(file.parent)))
    ctest.mark_test_files(build)
    assert file.read_bytes() == other.encode()
    assert list(ctest.test_files(build)) == [build / TEST_FILE]


def test_names_that_cmake_writes_as_they_are(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    """Below CMP0110 a name is written without quotes, and the folders stand behind."""
    body = r"""
cmake_policy(VERSION 3.18)
add_subdirectory(child)
enable_testing()
add_test(NAME "io\\ fast" COMMAND true)
add_test(NAME "f(x)" COMMAND true)
add_test(NAME [[a"b c"d]] COMMAND true)
"""
    files = {"child/CMakeLists.txt": CHILD}
    build = configured(programs, write_project(tmp_path, body, files=files))
    child = build / "child" / TEST_FILE
    assert r"add_test(io\ fast " in (build / TEST_FILE).read_text("utf-8")
    assert list(ctest.test_files(build)) == [build / TEST_FILE, child]
    assert is_certain(build)
    assert configured_again(programs, build, "-DCHILD_TESTS=OFF") == [child]


def test_a_folder_that_only_an_argument_of_a_test_names(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    other = f'{HEADER}add_test("a" "true")\n'
    file = written(tmp_path / "other", other) / TEST_FILE
    argument = f"prefix\nsubdirs([[{file.parent}]])\nsuffix"
    body = f'enable_testing()\nadd_test(NAME echo COMMAND echo "{argument}")\n'
    build = configured(programs, write_project(tmp_path / "project", body))
    assert is_certain(build)
    assert configured_again(programs, build) == []
    assert file.read_bytes() == other.encode()


@not_as_root
def test_a_file_that_cannot_be_read(tmp_path: Path) -> None:
    written(tmp_path, 'subdirs("a")\n')
    file = written(tmp_path / "a", "") / TEST_FILE
    file.chmod(0)
    files = ctest.test_files(tmp_path)
    assert files[file] == identity(file)
    assert not ctest.is_decided(files)


@not_as_root
def test_a_folder_that_cannot_be_searched(tmp_path: Path) -> None:
    written(tmp_path, 'subdirs("a")\n')
    folder = written(tmp_path / "a", "")
    folder.chmod(0)
    try:
        first = ctest.test_files(tmp_path)
        second = ctest.test_files(tmp_path)
        assert list(first) == [tmp_path / TEST_FILE, folder / TEST_FILE]
        assert not ctest.is_decided(first)
        # Nobody knows the file, so it is never taken for that of an earlier run.
        assert first[folder / TEST_FILE] != second[folder / TEST_FILE]
    finally:
        folder.chmod(0o755)


# --- The test files of an earlier run


MARK: Final = b"# devflow4qt: from an earlier run\n"
HEADER: Final = "# CMake generated Testfile for \n"
# Its two lists of tests can be switched off, and the child, which can have its build
# folder at any place, can be left out.
AGES: Final = """
option(ROOT_TESTS "" ON)
option(WITH_CHILD "" ON)
set(PLACE child CACHE STRING "")
if(WITH_CHILD)
    add_subdirectory(child "${PLACE}")
endif()
if(ROOT_TESTS)
    enable_testing()
    add_test(NAME root COMMAND true)
endif()
"""


def ages(programs: Mapping[str, Program], folder: Path, *options: str) -> Path:
    """Configure the project `AGES` with all its tests and return its build folder."""
    write_project(folder, AGES, files={"child/CMakeLists.txt": CHILD})
    return configured(programs, folder, *options)


def configured_again(
    programs: Mapping[str, Program], build: Path, *options: str
) -> list[Path]:
    """Mark the test files, configure, and return those that are old then."""
    marking = ctest.mark_test_files(build)
    configured(programs, build.parent, *options)
    return ctest.old_files(ctest.test_files(build), marking)


def test_nothing_is_old_after_the_same_configuring(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    build = ages(programs, tmp_path)
    files = [build / TEST_FILE, build / "child" / TEST_FILE]
    before = [file.read_bytes() for file in files]
    assert configured_again(programs, build) == []
    assert [file.read_bytes() for file in files] == before


def test_a_folder_that_is_switched_off(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    build = ages(programs, tmp_path)
    child = build / "child" / TEST_FILE
    assert configured_again(programs, build, "-DCHILD_TESTS=OFF") == [child]
    assert is_certain(build)
    # It stays old for as long as its testing stays off.
    assert configured_again(programs, build) == [child]
    assert configured_again(programs, build, "-DCHILD_TESTS=ON") == []


@pytest.mark.parametrize("place", ["child", "outside", "build/repository"])
@pytest.mark.parametrize("with_mark", [True, False], ids=["test", "build"])
def test_a_folder_that_comes_back_with_its_testing_off(
    with_mark: bool, place: str, programs: dict[str, Program], tmp_path: Path
) -> None:
    """`devflow4qt build` can have left it out, and nobody knows its file then."""
    (tmp_path / "build/repository/.git").mkdir(parents=True)
    build = ages(programs, tmp_path, f"-DPLACE={tmp_path / place}")
    if with_mark:
        assert configured_again(programs, build, "-DWITH_CHILD=OFF") == []
    else:
        configured(programs, tmp_path, "-DWITH_CHILD=OFF")
    child = tmp_path / place / TEST_FILE
    back = ("-DWITH_CHILD=ON", "-DCHILD_TESTS=OFF")
    assert configured_again(programs, build, *back) == [child]
    assert configured_again(programs, build) == [child]  # and as long as it is off
    assert configured_again(programs, build, "-DCHILD_TESTS=ON") == []


def test_a_build_folder_that_is_switched_off(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    build = ages(programs, tmp_path)
    off = configured_again(programs, build, "-DROOT_TESTS=OFF")
    assert off == [build / TEST_FILE]


def test_a_cmake_that_writes_only_what_differs(tmp_path: Path) -> None:
    # CMake below 4.0 leaves a file alone when its content would be the same.
    new = f'{HEADER}add_test("a" "true")\n'.encode()
    file = written(tmp_path, new.decode()) / TEST_FILE
    marking = ctest.mark_test_files(tmp_path)
    if file.read_bytes() != new:
        file.write_bytes(new)
    assert ctest.old_files(ctest.test_files(tmp_path), marking) == []


@pytest.mark.parametrize(
    ("text", "seconds", "is_old"),
    [
        (f'{HEADER}add_test("a" "true")\n', -1, True),
        (f'{HEADER}add_test("a" "true")\n', 0, False),
        (f'{HEADER}add_test("a\n', -1, True),  # nobody can say what it registers
        (f'{HEADER}subdirs("deeper")\n', -1, False),
        ('add_test("a" "true")\n', -1, False),  # by hand, as one that was there
    ],
    ids=["old", "new", "unreadable", "only folders", "by hand"],
)
def test_a_file_that_nobody_knew(
    text: str, seconds: int, is_old: bool, tmp_path: Path
) -> None:
    build, outside = tmp_path / "build", tmp_path / "outside"
    written(build, HEADER)
    marking = ctest.mark_test_files(build)
    written(build, f'{HEADER}subdirs("{outside}")\n')
    file = written(outside, text) / TEST_FILE
    changed = marking.begun + seconds * 10**9
    os.utime(file, ns=(changed, changed))
    old = [file] if is_old else []
    assert ctest.old_files(ctest.test_files(build), marking) == old


def test_a_new_file_at_a_place_with_another_clock(tmp_path: Path) -> None:
    """The mark is enough for a file that was there, whatever its time says."""
    new = f'{HEADER}add_test("a" "true")\n'
    file = written(tmp_path, new) / TEST_FILE
    marking = ctest.mark_test_files(tmp_path)
    file.write_text(new, encoding="utf-8")
    os.utime(file, ns=(0, 0))
    assert ctest.old_files(ctest.test_files(tmp_path), marking) == []


def test_a_folder_that_has_long_not_changed(tmp_path: Path) -> None:
    """The marking says when it was, not the last change of the folder before it."""
    build, outside = tmp_path / "build", tmp_path / "outside"
    written(build, HEADER)
    file = written(outside, f'{HEADER}add_test("a" "true")\n') / TEST_FILE
    os.utime(build, ns=(0, 0))
    os.utime(file, ns=(10**9, 10**9))
    marking = ctest.mark_test_files(build)
    written(build, f'{HEADER}subdirs("{outside}")\n')
    assert ctest.old_files(ctest.test_files(build), marking) == [file]


def test_a_computer_whose_clock_is_ahead(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A folder of another computer has its own clock, and only that one counts."""
    build, outside = tmp_path / "build", tmp_path / "outside"
    written(build, HEADER)
    monkeypatch.setattr(time, "time_ns", lambda: 2**62)
    marking = ctest.mark_test_files(build)
    written(outside, f'{HEADER}add_test("a" "true")\n')
    written(build, f'{HEADER}subdirs("{outside}")\n')
    assert ctest.old_files(ctest.test_files(build), marking) == []


def test_which_files_get_the_mark(tmp_path: Path) -> None:
    build, outside = tmp_path / "build", tmp_path / "outside"
    test = f'{HEADER}add_test("a" "true")\n'
    marked_files = {
        build: f'{HEADER}subdirs("reached")\nsubdirs("{outside}")\n'
        'subdirs("named repository")\nsubdirs("named build")\n',
        build / "reached": test,
        build / "named repository": test,
        build / "left out": f'{HEADER}subdirs("{tmp_path / "named by it"}")\n',
        build / "left out/deeper": test,
        build / "named build/below": test,
        outside: test,
        tmp_path / "named by it": test,
    }
    other_files = {
        build / "by hand": 'add_test("a" "true")\n',
        build / "another build": test,
        build / "named build": f'{HEADER}subdirs("below")\n',
        build / "another build/below": test,
        build / "deeper/repository": test,
        build / "work tree/below": test,
        tmp_path / "not named": test,
        tmp_path / "linked": test,
    }
    for folder, text in (marked_files | other_files).items():
        written(folder, text)
    (build / "link").symlink_to(tmp_path / "linked")
    (build / "link to a file").mkdir()
    (build / "link to a file" / TEST_FILE).symlink_to(tmp_path / "linked" / TEST_FILE)
    (build / "CMakeCache.txt").touch()
    (build / "another build/CMakeCache.txt").touch()
    (build / "named build/CMakeCache.txt").touch()
    (build / "work tree/.git").touch()
    for repository in ("named repository", "deeper/repository"):
        (build / repository / ".git").mkdir()
    ctest.mark_test_files(build)
    ctest.mark_test_files(build)  # once is enough
    for folder, text in marked_files.items():
        assert (folder / TEST_FILE).read_bytes() == text.encode() + MARK, folder
    for folder, text in other_files.items():
        assert (folder / TEST_FILE).read_bytes() == text.encode(), folder


def test_a_mark_is_a_line_of_its_own(tmp_path: Path) -> None:
    file = written(tmp_path, f"{HEADER}# cut off") / TEST_FILE
    ctest.mark_test_files(tmp_path)
    assert file.read_bytes() == f"{HEADER}# cut off\n".encode() + MARK


def test_a_new_folder_has_nothing_to_mark(tmp_path: Path) -> None:
    marking = ctest.mark_test_files(tmp_path)
    assert marking.files == frozenset()
    assert ctest.old_files({}, marking) == []
    assert list(tmp_path.iterdir()) == []


def test_a_build_folder_that_has_gone(tmp_path: Path) -> None:
    folder = tmp_path / "build"
    with pytest.raises(ToolError) as error:
        ctest.mark_test_files(folder)
    assert str(error.value) == (
        f"cannot mark {folder}: No such file or directory; allow reading and writing it"
    )
    assert error.value.status == Status.WRONG


@pytest.mark.parametrize("begun", [0, 2**62], ids=["marked", "unknown"])
def test_the_list_of_another_build_is_never_old(begun: int, tmp_path: Path) -> None:
    """Only another run of CMake writes it, such as that of an `ExternalProject`."""
    written(tmp_path, 'subdirs("inner")\n')
    text = f'{HEADER}add_test("a" "true")\n{MARK.decode()}'
    inner = written(tmp_path / "inner", text)
    files = ctest.test_files(tmp_path)
    marking = ctest.Marking(frozenset(), begun)
    assert ctest.old_files(files, marking) == [inner / TEST_FILE]
    (inner / "CMakeCache.txt").touch()
    assert ctest.old_files(files, marking) == []


def test_which_marked_files_are_old(tmp_path: Path) -> None:
    mark = MARK.decode()
    # The build folder always counts, one below only with more than folders.
    written(tmp_path, f'{HEADER}subdirs("between")\nsubdirs("new")\n{mark}')
    written(tmp_path / "between", f'{HEADER}\nsubdirs("labels")\n{mark}')
    written(
        tmp_path / "between/labels",
        f'{HEADER}set_directory_properties(PROPERTIES LABELS "x")\n'
        f'subdirs("included")\n{mark}',
    )
    written(
        tmp_path / "between/labels/included",
        f'{HEADER}include("more.cmake")\n{mark}',
    )
    written(tmp_path / "new", f'{HEADER}{mark}add_test("a" "true")\n')
    marking = ctest.Marking(frozenset(), 0)
    assert ctest.old_files(ctest.test_files(tmp_path), marking) == [
        tmp_path / TEST_FILE,
        tmp_path / "between/labels" / TEST_FILE,
        tmp_path / "between/labels/included" / TEST_FILE,
    ]


@not_as_root
@pytest.mark.parametrize("mode", [0o444, 0o000], ids=["write", "read"])
def test_a_file_that_cannot_be_marked(mode: int, tmp_path: Path) -> None:
    file = written(tmp_path, HEADER) / TEST_FILE
    file.chmod(mode)
    with pytest.raises(ToolError) as error:
        ctest.mark_test_files(tmp_path)
    assert str(error.value) == (
        f"cannot mark {file}: Permission denied; allow reading and writing it"
    )
    assert error.value.status == Status.WRONG


@not_as_root
def test_a_named_folder_that_nobody_can_search(tmp_path: Path) -> None:
    written(tmp_path, 'subdirs("closed")\n')
    folder = tmp_path / "closed"
    file = written(folder, HEADER) / TEST_FILE
    folder.chmod(0)
    try:
        with pytest.raises(ToolError) as error:
            ctest.mark_test_files(tmp_path)
    finally:
        folder.chmod(0o755)
    assert str(error.value) == (
        f"cannot mark {file}: Permission denied; allow reading and writing it"
    )


def test_bytes_that_are_no_text_stay(tmp_path: Path) -> None:
    text = f"{HEADER}".encode() + b'add_test("\xff\xfe" "true")\n'
    file = tmp_path / TEST_FILE
    file.write_bytes(text)
    marking = ctest.mark_test_files(tmp_path)
    assert file.read_bytes() == text + MARK
    assert ctest.old_files(ctest.test_files(tmp_path), marking) == [file]


def test_a_test_file_that_is_a_folder(tmp_path: Path) -> None:
    file = tmp_path / TEST_FILE
    file.mkdir()
    with pytest.raises(ToolError) as error:
        ctest.mark_test_files(tmp_path)
    assert str(error.value) == (
        f"cannot mark {file}: Is a directory; allow reading and writing it"
    )
    assert error.value.status == Status.WRONG


@not_as_root
def test_a_build_folder_that_cannot_be_listed(tmp_path: Path) -> None:
    # Nobody can walk it, but its own file is known by its name.
    file = written(tmp_path / "build", HEADER) / TEST_FILE
    file.parent.chmod(0o300)
    try:
        ctest.mark_test_files(file.parent)
    finally:
        file.parent.chmod(0o755)
    assert file.read_bytes() == HEADER.encode() + MARK


@not_as_root
def test_a_file_that_cannot_be_read_is_not_taken_for_old(tmp_path: Path) -> None:
    mark = MARK.decode()
    written(tmp_path, f'{HEADER}subdirs("a")\n{mark}')
    file = written(tmp_path / "a", f'{HEADER}add_test("a" "true")\n{mark}') / TEST_FILE
    marking = ctest.Marking(frozenset(), 0)
    file.chmod(0)
    old = ctest.old_files(ctest.test_files(tmp_path), marking)
    assert old == [tmp_path / TEST_FILE]


# --- The question


def ctest_of(programs: Mapping[str, Program]) -> str:
    return str(programs["cmake"].path.with_name("ctest"))


@pytest.fixture
def lock(tmp_path: Path) -> Iterator[int]:
    """An open folder, as the command has the one of the build with its lock."""
    descriptor = os.open(tmp_path, os.O_RDONLY)
    yield descriptor
    os.close(descriptor)


def asking(
    programs: Mapping[str, Program],
    build: Path,
    *options: str,
    changes: Mapping[str, Value] = {},
) -> Command:
    """Return the question to the CTest of the tool about a build folder."""
    running = Command(
        (ctest_of(programs), "--test-dir", str(build), *options),
        build.parent,
        changes,
    )
    return ctest.question(running)


def listed_names(
    programs: Mapping[str, Program], build: Path, *options: str
) -> list[str]:
    """Return the names of the tests that CTest takes with these options."""
    command = Command(
        (
            ctest_of(programs),
            "--test-dir",
            str(build),
            "--show-only=json-v1",
            *options,
        ),
        build,
    )
    return [test.name for test in ctest.list_tests(command, build, Output(), None)]


@pytest.mark.parametrize(
    ("running", "kept"),
    [
        (
            (
                *("--test-dir", "/p/build/dev", "-C", "Debug", "--output-on-failure"),
                *("--output-junit", "Testing/Temporary/devflow4qt.xml", "-j", "2"),
                *("-R", "^(io)$", "-L", "^(quick)$"),
            ),
            ("--test-dir", "/p/build/dev", "-C", "Debug", "-j", "2"),
        ),
        (
            ("--test-dir", "/p/build", "-V", "--output-junit", "r.xml"),
            ("--test-dir", "/p/build"),
        ),
    ],
    ids=["all", "verbose"],
)
def test_the_question_of_a_run(running: tuple[str, ...], kept: tuple[str, ...]) -> None:
    changes: dict[str, Value] = {"A": ("1",), "B": ("2",)}
    command = Command(("/x/ctest", *running), Path("/p"), changes, ("B",))
    assert ctest.question(command) == Command(
        ("/x/ctest", "--show-only=json-v1", *kept), Path("/p"), changes, ("B",)
    )


# --- The list of the tests


def test_what_ctest_says_about_each_test(
    programs: dict[str, Program], tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    build = written(
        tmp_path,
        'add_test("io" "true")\n'
        'set_tests_properties("io" PROPERTIES  LABELS "net;quick" '
        'FIXTURES_REQUIRED "server")\n'
        'add_test("two\tparts" "not-built-yet")\n',
    )
    folder = {"WORKING_DIRECTORY": str(build)}
    assert ctest.list_tests(asking(programs, build), build, Output(), None) == [
        ctest.Test(
            1,
            "io",
            ("net", "quick"),
            {
                "FIXTURES_REQUIRED": ["server"],
                "LABELS": ["net", "quick"],
                **folder,
            },
            (str(shutil.which("true")),),
        ),
        # CTest names no command while its program is not there.
        ctest.Test(2, "two\tparts", (), folder),
    ]
    assert capfd.readouterr() == ("", "")


def test_which_tests_are_switched_off(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    build = written(
        tmp_path,
        'add_test("off" "true")\n'
        'set_tests_properties("off" PROPERTIES  DISABLED "TRUE")\n'
        'add_test("on" "true")\n'
        'set_tests_properties("on" PROPERTIES  DISABLED "FALSE")\n'
        'add_test("plain" "true")\n',
    )
    tests = ctest.list_tests(asking(programs, build), build, Output(), None)
    assert [(test.name, test.is_disabled) for test in tests] == [
        ("off", True),
        ("on", False),
        ("plain", False),
    ]


@pytest.mark.parametrize(
    ("command", "working", "found"),
    [
        pytest.param(("@b/app", "-x"), "@b", "app", id="the program"),
        pytest.param(
            ("/usr/bin/cmake", "-E", "env", "A=1", "@b/app"),
            "@b",
            "app",
            id="behind another program",
        ),
        pytest.param(("@b/app", "@b/helper"), "@b", "app", id="the first one"),
        pytest.param(("@b/helper",), "@b", "helper", id="another one"),
        pytest.param(("sh", "./app"), "@b", "app", id="from the working folder"),
        pytest.param(("sh", "./app"), "/", None, id="from another folder"),
        pytest.param(("sh", "./app"), None, None, id="no working folder"),
        pytest.param(("@b/app",), None, "app", id="absolute without it"),
        pytest.param(("@link/app",), "/", "app", id="through a link"),
        pytest.param(("sh", "-c", "@b/app --all"), "/", None, id="in a text"),
        pytest.param(("sh", "-c", "true"), "@b", None, id="none"),
        pytest.param(("x" * 100_000,), "@b", None, id="too long for a path"),
        pytest.param((), "@b", None, id="no command"),
    ],
)
def test_the_program_of_a_test(
    command: tuple[str, ...], working: str | None, found: str | None, tmp_path: Path
) -> None:
    """`@b` stands for the build folder, `@link` for a link to it."""
    build, link = tmp_path / "build", tmp_path / "link"
    build.mkdir()
    link.symlink_to(build)
    for name in ("app", "helper"):
        (build / name).touch()

    def placed(word: str) -> str:
        return word.replace("@link", str(link)).replace("@b", str(build))

    properties = {} if working is None else {"WORKING_DIRECTORY": placed(working)}
    test = ctest.Test(1, "t", (), properties, tuple(map(placed, command)))
    targets = [
        Executable(name, build / name, is_installed=False) for name in ("helper", "app")
    ]
    (program,) = ctest.programs_of([test], targets)
    assert (program and program.name) == found


def test_the_targets_are_looked_up_once_for_all_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With many programs and tests, a table for each test takes seconds."""
    asked: list[str] = []
    real = os.path.realpath

    def realpath(path: str | Path) -> str:
        asked.append(str(path))
        return real(path)

    monkeypatch.setattr(os.path, "realpath", realpath)
    app = tmp_path / "app"
    target = Executable("app", app, is_installed=False)
    tests = [ctest.Test(number, "t", (), {}, (str(app),)) for number in (1, 2, 3)]
    assert list(ctest.programs_of(tests, [target])) == [target] * len(tests)
    assert asked.count(str(app)) == 1 + len(tests)  # the target, and each command


def test_a_target_whose_path_has_a_link(tmp_path: Path) -> None:
    """CMake can name a build folder by another path than a test does."""
    build, link = tmp_path / "build", tmp_path / "link"
    build.mkdir()
    link.symlink_to(build)
    (build / "app").touch()
    target = Executable("app", link / "app", is_installed=False)
    test = ctest.Test(1, "t", (), {}, (str(build / "app"),))
    assert list(ctest.programs_of([test], [target])) == [target]


@pytest.mark.parametrize(
    ("build_type", "names"),
    [("Release", ["always", "optimized"]), ("Debug", ["always"])],
)
def test_the_question_has_the_build_type(
    build_type: str, names: list[str], programs: dict[str, Program], tmp_path: Path
) -> None:
    build = written(
        tmp_path,
        'add_test("always" "true")\n'
        'if(CTEST_CONFIGURATION_TYPE MATCHES "^([Rr][Ee][Ll][Ee][Aa][Ss][Ee])$")\n'
        '  add_test("optimized" "true")\n'
        "endif()\n",
    )
    command = asking(programs, build, "-C", build_type, "-j", "2")
    tests = ctest.list_tests(command, build, Output(), None)
    assert [test.name for test in tests] == names


def test_the_question_has_the_variables(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    build = written(tmp_path, 'include("more.cmake")\n')
    (build / "more.cmake").write_text(
        'add_test("$ENV{NAME_OF_THE_TEST}" "true")\n', encoding="utf-8"
    )
    command = asking(programs, build, changes={"NAME_OF_THE_TEST": ("given",)})
    assert [t.name for t in ctest.list_tests(command, build, Output(), None)] == [
        "given"
    ]


def test_what_an_included_file_prints_stands_before_the_list(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    printed = "execute_process(COMMAND printf 'noise\\n { \\n{}\\n')\n"
    build = written(tmp_path, f'{printed}add_test("a" "true")\n')
    tests = ctest.list_tests(asking(programs, build), build, Output(), None)
    assert [test.name for test in tests] == ["a"]


LOG: Final = Path("Testing/Temporary/LastTest.log")


def with_log(build: Path, *, there: bool) -> Path:
    """Give a build folder the log of an earlier run, or none."""
    if there:
        (build / LOG).parent.mkdir(parents=True)
        (build / LOG).write_bytes(b"the last run")
    return build


def assert_log_as_before(build: Path, *, there: bool) -> None:
    log = build / LOG
    # A CTest that is killed can leave a temporary file of its own beside them.
    assert not log.with_name(f"{log.name}.devflow4qt").exists()
    assert log.exists() == there
    if there:
        assert log.read_bytes() == b"the last run"


@pytest.mark.parametrize("there", [True, False], ids=["log", "no log"])
def test_the_log_after_an_answer(
    there: bool, programs: dict[str, Program], tmp_path: Path
) -> None:
    build = with_log(written(tmp_path, 'add_test("a" "true")\n'), there=there)
    assert len(ctest.list_tests(asking(programs, build), build, Output(), None)) == 1
    assert_log_as_before(build, there=there)


@pytest.mark.parametrize("there", [True, False], ids=["log", "no log"])
@pytest.mark.parametrize(
    ("text", "said"),
    [
        ('include("broken.cmake")\n', "no_such_command"),
        # Its output stands in the line in which the JSON begins, so none is found.
        ("execute_process(COMMAND printf noise)\n", ""),
        # A line that looks like the beginning of the JSON.
        ('execute_process(COMMAND echo "{")\n', ""),
        ('execute_process(COMMAND cat "deep.txt")\n', ""),
    ],
    ids=["error", "no line of its own", "a second beginning", "too deep"],
)
def test_ctest_that_fails_to_list(
    text: str,
    said: str,
    there: bool,
    *,
    programs: dict[str, Program],
    lock: int,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    build = with_log(written(tmp_path, text), there=there)
    (build / "broken.cmake").write_text("no_such_command()\n", encoding="utf-8")
    (build / "deep.txt").write_text('{\n"tests": ' + "[" * 200_000, encoding="utf-8")
    command = asking(programs, build)
    with pytest.raises(ToolError) as error:
        ctest.list_tests(command, build, Output(), lock)
    assert str(error.value) == (
        "CTest has failed to list the tests; the command above shows what it says"
    )
    assert error.value.status == Status.FAILED
    out, err = capfd.readouterr()
    assert out == ""
    assert err.startswith(f"{command.text()}\n")
    assert said in err
    assert_log_as_before(build, there=there)


@pytest.mark.parametrize("there", [True, False], ids=["log", "no log"])
def test_a_list_that_takes_too_long(
    there: bool,
    *,
    programs: dict[str, Program],
    lock: int,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    assert ctest.LIST_LIMIT == 600
    monkeypatch.setattr(ctest, "LIST_LIMIT", 0.5)
    with unique_mark() as mark:
        text = f'execute_process(COMMAND sleep "{mark}")\n'
        build = with_log(written(tmp_path, text), there=there)
        command = asking(programs, build)
        with pytest.raises(ToolError) as error:
            ctest.list_tests(command, build, Output(), lock)
        assert str(error.value) == (
            "ctest gave no answer within 0.5 seconds; the command above shows where it "
            "waits, such as in a file of TEST_INCLUDE_FILES"
        )
        assert marked(mark) == []
    assert capfd.readouterr() == ("", f"{command.text()}\n")
    assert_log_as_before(build, there=there)


@pytest.mark.parametrize("there", [True, False], ids=["log", "no log"])
def test_a_list_that_is_stopped(
    there: bool, programs: dict[str, Program], tmp_path: Path
) -> None:
    tool = """
import os
import sys
from pathlib import Path

from devflow4qt.ctest import list_tests
from devflow4qt.output import Output, Stopped
from devflow4qt.process import Command, stop_by_signals

build = Path(sys.argv[1])
command = Command((sys.argv[2], "--test-dir", str(build), "--show-only=json-v1"), build)
try:
    with stop_by_signals():
        list_tests(command, build, Output(), os.open(build, os.O_RDONLY))
        print("went on")
except Stopped as stopped:
    print("stopped by", stopped.signal.name)
"""
    with unique_mark() as mark:
        # The log is there already when CTest reads the test file.
        text = (
            "execute_process(COMMAND sh -c "
            f'"echo > ready; exec sleep $1" sh "{mark}")\n'
        )
        build = with_log(written(tmp_path, text), there=there)
        arguments = (sys.executable, "-c", tool, str(build), ctest_of(programs))
        with started(*arguments, cwd=tmp_path) as process:
            wait_until((build / "ready").exists)
            process.terminate()
            out, err = process.communicate(timeout=LIMIT_S)
            assert marked(mark) == []
    assert (out, err) == ("stopped by SIGTERM\n", "")
    assert_log_as_before(build, there=there)


def test_a_ctest_that_cannot_start(
    lock: int, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """With the lock it runs below a keeper, which says it as a program that fails."""
    command = Command((str(tmp_path / "gone"), "--show-only=json-v1"), tmp_path)
    with pytest.raises(ToolError) as error:
        ctest.list_tests(command, tmp_path, Output(), lock)
    assert str(error.value).startswith("CTest has failed to list the tests; ")
    said = f"{tmp_path}/gone: No such file or directory"
    assert capfd.readouterr().err == f"{command.text()}\n{said}\n"


@pytest.mark.parametrize(
    "answer",
    ["{\n}", '{\n"tests": 1\n}', '{\n"tests": [{}]\n}'],
    ids=["no tests", "no list", "no name"],
)
def test_a_list_in_another_form(
    answer: str, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    command = Command(("printf", "%s", answer), tmp_path)
    with pytest.raises(ToolError) as error:
        ctest.list_tests(command, tmp_path, Output(), None)
    assert str(error.value) == (
        "CTest has failed to list the tests; the command above shows what it says"
    )
    assert capfd.readouterr().err == f"{command.text()}\n"


def test_a_ctest_that_fails_after_its_list(tmp_path: Path) -> None:
    script = 'printf "{\\n\\"tests\\": []\\n}"; exit 8'
    with pytest.raises(ToolError) as error:
        ctest.list_tests(
            Command(("sh", "-c", script), tmp_path), tmp_path, Output(), None
        )
    assert str(error.value) == (
        "CTest has failed to list the tests; the command above shows what it says"
    )


@not_as_root
def test_a_log_that_cannot_be_kept(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    build = with_log(written(tmp_path, 'add_test("a" "true")\n'), there=True)
    (build / LOG).parent.chmod(0o555)
    try:
        with pytest.raises(ToolError) as error:
            ctest.list_tests(asking(programs, build), build, Output(), None)
    finally:
        (build / LOG).parent.chmod(0o755)
    assert str(error.value) == (
        f"cannot move {build / LOG} aside: Permission denied; "
        "allow writing in its folder"
    )
    assert error.value.status == Status.FAILED
    assert_log_as_before(build, there=True)


@pytest.mark.parametrize(
    ("newer", "kept"),
    [("", b"the last run"), ("question", b"the last run"), ("run", None)],
    ids=["no log", "log of a question", "log of a later run"],
)
def test_the_log_after_a_question_that_was_killed(
    newer: str, kept: bytes | None, programs: dict[str, Program], tmp_path: Path
) -> None:
    """The log of the last run still lies beside its place."""
    tests = "".join(f'add_test("t{number}" "true")\n' for number in range(12))
    build = written(tmp_path, tests)
    log = build / LOG
    command = asking(programs, build)
    if newer:
        words = command.args if newer == "question" else command.args[:1]
        subprocess.run(words, cwd=build, capture_output=True, check=True)
        kept = kept or log.read_bytes()
        assert (b"\n12/12 Testing: t11\n" in kept) == (newer == "run")
    log.parent.mkdir(parents=True, exist_ok=True)
    aside = log.with_name(f"{log.name}.devflow4qt")
    aside.write_bytes(b"the last run")
    for _ in range(2):
        assert len(ctest.list_tests(command, build, Output(), None)) == 12
        assert log.read_bytes() == kept
        assert not aside.exists()


def test_a_question_that_is_killed_with_the_tool(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    """The next one puts the log back."""
    tool = """
import os
import sys
from pathlib import Path

from devflow4qt.ctest import list_tests
from devflow4qt.output import Output
from devflow4qt.process import Command

build = Path(sys.argv[1])
command = Command((sys.argv[2], "--test-dir", str(build), "--show-only=json-v1"), build)
list_tests(command, build, Output(), os.open(build, os.O_RDONLY))
"""
    with unique_mark() as mark:
        text = (
            "execute_process(COMMAND sh -c "
            f'"echo > ready; exec sleep $1" sh "{mark}")\n'
        )
        build = with_log(written(tmp_path, text), there=True)
        arguments = (sys.executable, "-c", tool, str(build), ctest_of(programs))
        with started(*arguments, cwd=tmp_path) as process:
            wait_until((build / "ready").exists)
            process.kill()
            process.wait(LIMIT_S)
            wait_until(lambda: marked(mark) == [])
    assert not (build / LOG).exists()
    written(build, 'add_test("a" "true")\n')
    assert len(ctest.list_tests(asking(programs, build), build, Output(), None)) == 1
    assert_log_as_before(build, there=True)


@not_as_root
@pytest.mark.parametrize("there", [True, False], ids=["log", "no log"])
def test_a_log_that_cannot_be_put_back(there: bool, tmp_path: Path) -> None:
    build = with_log(tmp_path, there=there)
    log = build / LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    script = f"touch {LOG}; chmod 555 {LOG.parent}; printf '{{\n\"tests\": []\n}}'"
    try:
        with pytest.raises(ToolError) as error:
            ctest.list_tests(
                Command(("sh", "-c", script), build), build, Output(), None
            )
    finally:
        log.parent.chmod(0o755)
    aside = log.with_name(f"{log.name}.devflow4qt")
    what = f"put {log} back" if there else f"remove {log}"
    assert str(error.value) == (
        f"cannot {what}: Permission denied; allow writing in its folder"
    )
    assert error.value.status == Status.FAILED
    if there:  # the next question puts it back
        assert aside.read_bytes() == b"the last run"


# --- The choice of tests


def a_test(number: int, name: str, *labels: str) -> "ctest.Test":
    return ctest.Test(number, name, labels, {})


A: Final = a_test(1, "a", "quick")
B: Final = a_test(2, "b", "slow")
C: Final = a_test(3, "c", "quick", "slow")
D: Final = a_test(4, "d", "quicker")
ALSO_A: Final = a_test(5, "a")
TESTS: Final = [A, B, C, D, ALSO_A]


@pytest.mark.parametrize(
    ("names", "labels", "chosen"),
    [
        ([], [], TESTS),
        (["a"], [], [A, ALSO_A]),
        (["c", "a"], [], [A, C, ALSO_A]),
        (["a", "b"], ["quick"], [A]),
        ([], ["quick", "slow"], [A, B, C]),
        ([], ["quick"], [A, C]),
        (["d"], ["quick"], []),
        (["A"], [], []),
        ([], ["qui"], []),
    ],
)
def test_the_chosen_tests(
    names: list[str], labels: list[str], chosen: list["ctest.Test"]
) -> None:
    assert ctest.chosen(TESTS, names, labels) == chosen


@pytest.mark.parametrize(
    ("names", "labels", "missing"),
    [
        ([], [], ([], [])),
        (["a", "d"], ["slow"], ([], [])),
        (
            ["parsr", "a", "B", "parsr"],
            ["fast", "quick", "qui", "fast"],
            (["parsr", "B"], ["fast", "qui"]),
        ),
    ],
)
def test_what_no_test_has(
    names: list[str], labels: list[str], missing: tuple[list[str], list[str]]
) -> None:
    assert ctest.missing(TESTS, names, labels) == missing


# --- The expression for CTest


@pytest.mark.parametrize(
    ("words", "expression"),
    [
        (["io"], "^(io)$"),
        (["io", "io.fast"], r"^(io|io\.fast)$"),
        (["a_b-c/d9"], "^(a_b-c/d9)$"),
        (["Zürich 1"], "^(Zürich\\ 1)$"),
        ([r"(1+1) $x|y"], r"^(\(1\+1\)\ \$x\|y)$"),
        (["b", "a", "b", "a"], "^(b|a)$"),
    ],
)
def test_an_expression(words: list[str], expression: str) -> None:
    assert ctest.expression(words) == expression


SIGNS: Final = (
    *("io", "io.fast", "audio", "Parser/Numbers.reads(1+1) $x", 'say "hi"'),
    *("back\\slash", "tab\there", "semi;colon", "Zürich", "a|b", "[x]", "x"),
    *("^start", "end$", "st*ar", "que?", "br{1}", "x+y", "-x", "#!&<>'`~%=,:@"),
    "5 € · 😀",
)


def test_ctest_takes_exactly_the_named_test(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    lines = [
        f'add_test([==[{name}]==] "true")\n'
        f"set_tests_properties([==[{name}]==] PROPERTIES LABELS [==[L{name}]==])\n"
        for name in SIGNS
        # `;` would make two labels of one.
        if ";" not in name
    ]
    lines.append('add_test("semi;colon" "true")\n')
    build = written(tmp_path, "".join(lines))
    for name in SIGNS:
        by_name = ["-R", ctest.expression([name])]
        assert listed_names(programs, build, *by_name) == [name]
        if ";" not in name:
            by_label = ["-L", ctest.expression([f"L{name}"])]
            assert listed_names(programs, build, *by_label) == [name]
    several = ["io", "a|b", "-x"]
    chosen = listed_names(programs, build, "-R", ctest.expression(several))
    assert sorted(chosen) == sorted(several)


# Each list counts 60000: 7 for a word, 1 for a byte of it, and 8 more for a sign with
# a backslash.
@pytest.mark.parametrize(
    "words",
    [
        ["x" * 59_993],
        ["x" * 29_993, "y" * 29_993],
        ["ü" * 29_996 + "x"],
        ["." * 6_665 + "x" * 8],
        ["€" * 5_453 + "x" * 10],
    ],
    ids=["one", "two words", "bytes", "signs", "signs of several bytes"],
)
def test_the_largest_expression(words: list[str]) -> None:
    assert ctest.EXPRESSION_LIMIT == 60_000
    ctest.check_size(words)
    longer = [*words[:-1], f"{words[-1]}x"]
    for refused in (ctest.check_size, ctest.expression):
        with pytest.raises(ToolError) as error:
            refused(longer)
        assert str(error.value) == (
            "the names or labels are too many for CTest: they count 60001, and it "
            "takes 60000; give fewer names or labels, or choose the tests with --label"
        )
        assert error.value.status == Status.WRONG


def test_a_word_counts_once() -> None:
    ctest.check_size(["x" * 59_993] * 3)


@pytest.mark.parametrize(
    ("form", "count"),
    [
        # 12 for each name.
        ("t{:04}", 5000),
        # 182 for each name, as much as CTest counts: a sign with a backslash between
        # two plain ones.
        ("n{:04}" + ".x" * 17, 329),
    ],
    ids=["plain", "signs"],
)
def test_ctest_takes_the_largest_expression(
    form: str, count: int, programs: dict[str, Program], tmp_path: Path
) -> None:
    names = [form.format(number) for number in range(count)]
    with pytest.raises(ToolError):
        ctest.check_size([*names, form.format(count)])
    build = written(tmp_path, "".join(f'add_test("{n}" "true")\n' for n in names))
    assert listed_names(programs, build, "-R", ctest.expression(names)) == names


# --- The report of a run


# Tests that end in every way. The one that passes prints what CTest says about another.
EVERY_END: Final = r"""
add_test("pass" "echo" "Unable to find executable: liar")
add_test("fail" "false")
add_test("crash" "sh" "-c" "kill -SEGV \$\$")
add_test("slow" "sleep" "60")
set_tests_properties("slow" PROPERTIES TIMEOUT "0.2")
add_test("nowhere" "nowhere-program" "x")
add_test("path" "/no/such folder/program")
add_test("skip" "sh" "-c" "exit 77")
set_tests_properties("skip" PROPERTIES SKIP_RETURN_CODE "77")
add_test("skip by text" "echo" "NOPE")
set_tests_properties("skip by text" PROPERTIES SKIP_REGULAR_EXPRESSION "NOPE")
add_test("off" "true")
set_tests_properties("off" PROPERTIES DISABLED "TRUE")
add_test("setup" "false")
set_tests_properties("setup" PROPERTIES FIXTURES_SETUP "server")
add_test("needs" "true")
set_tests_properties("needs" PROPERTIES FIXTURES_REQUIRED "server")
add_test("files" "true")
set_tests_properties("files" PROPERTIES REQUIRED_FILES "/no/such/file")
add_test("bytes" "printf" "\\001\\377<&]]>")
add_test([[tab	new
line "<&>']] "true")
"""


def run_with_report(programs: Mapping[str, Program], build: Path) -> Path:
    report = build / "report.xml"
    run = subprocess.run(
        [ctest_of(programs), "--test-dir", build, "--output-junit", report],
        capture_output=True,
        check=False,
    )
    assert run.returncode == 8, run.stderr  # tests have failed
    return report


def entry(
    name: str, outcome: str, reason: str = "", program: str = ""
) -> "ctest.Entry":
    return ctest.Entry(name, ctest.Outcome[outcome], reason, program)


def test_the_report_of_ctest(programs: dict[str, Program], tmp_path: Path) -> None:
    report = run_with_report(programs, written(tmp_path, EVERY_END))
    missing = "Unable to find executable"
    assert ctest.read_report(report) == [
        entry("pass", "PASSED"),
        entry("fail", "FAILED"),
        entry("crash", "FAILED"),
        entry("slow", "FAILED"),
        entry("nowhere", "FAILED", missing, "nowhere-program"),
        entry("path", "FAILED", missing, "/no/such folder/program"),
        entry("skip", "SKIPPED", "SKIP_RETURN_CODE=77"),
        entry("skip by text", "SKIPPED", "SKIP_REGULAR_EXPRESSION_MATCHED"),
        entry("off", "DISABLED"),
        entry("setup", "FAILED"),
        entry("needs", "FAILED", "Fixture dependency failed"),
        entry("files", "FAILED", "Required Files Missing"),
        entry("bytes", "PASSED"),
        entry("tab new line \"<&>'", "PASSED"),
    ]


@pytest.mark.parametrize(
    ("name", "same"),
    [
        ("io.fast $x", "io.fast $x"),
        ("a\tb\nc", "a b c"),
        ("a\r\nb\rc", "a bc"),
    ],
)
def test_a_name_as_in_the_report(name: str, same: str) -> None:
    assert ctest.same_name(name) == same


def test_the_names_of_the_report_are_those_of_the_list(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    names = ["plain", "a\tb", "c\nd", "e\r\nf", "g\rh", "Zürich <&>"]
    # CMake writes the signs as they are, and reads them so.
    build = written(
        tmp_path,
        "".join(f'add_test([==[{name}]==] "false")\n' for name in names),
    )
    listed = ctest.list_tests(asking(programs, build), build, Output(), None)
    report = ctest.read_report(run_with_report(programs, build))
    assert [ctest.same_name(test.name) for test in listed] == [
        each.name for each in report
    ]


HEAD: Final = '<?xml version="1.0" encoding="UTF-8"?>\n<testsuite name="(empty)">\n'
CASE: Final = '<testcase name="a" status="run"></testcase>\n'
UNKNOWN: Final = "it is not the report that CTest writes"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (None, "No such file or directory"),
        ("", f"{UNKNOWN} (no element found: line 1, column 0)"),
        (f"{HEAD}{CASE}", f"{UNKNOWN} (no element found: line 4, column 0)"),
        (f"{HEAD}<testcase name=", f"{UNKNOWN} (unclosed token: line 3, column 0)"),
        ("Errors while running", f"{UNKNOWN} (syntax error: line 1, column 0)"),
        (f'{HEAD}<testcase name="a"/></testsuite>', f"{UNKNOWN} ('status')"),
        (
            f'{HEAD}<testcase name="a" status="odd"/></testsuite>',
            f"{UNKNOWN} ('odd')",
        ),
    ],
    ids=["missing", "empty", "cut", "cut entry", "no XML", "no status", "odd status"],
)
def test_a_report_that_cannot_be_read(
    text: str | None, reason: str, tmp_path: Path
) -> None:
    report = tmp_path / "report.xml"
    if text is not None:
        report.write_text(text, encoding="utf-8")
    with pytest.raises(ToolError) as error:
        ctest.read_report(report)
    assert str(error.value) == (
        f"cannot read the report of CTest {report}: {reason}; run the command again"
    )
    assert error.value.status == Status.FAILED

"""What the hook for a push looks at with clang-tidy, what counts, and its last line.

One small project is configured once with plain CMake. A test changes its sources and
settings, which needs no new build, because the compiler is only asked and clang-tidy
reads the sources themselves. Ninja makes what a source needs before it is compiled.
"""

import re
import shutil
import subprocess
from collections import defaultdict
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final, NamedTuple, cast

import pytest

from devflow4qt.build_choice import Build
from devflow4qt.changed_lines import ALL, Lines
from devflow4qt.clang_tidy import ClangTidy
from devflow4qt.compile_commands import COPY_FOLDER, Entry, read_entries
from devflow4qt.hook_build import Made, NotMadeError
from devflow4qt.hook_look import Changed, Result, about, look_at_changes
from devflow4qt.looking import SettingsFiles
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.presets import Preset
from devflow4qt.programs import CLANG_TIDY, Program
from devflow4qt.pushed import WORK_TREE, Push
from devflow4qt.sources import C_AND_CPP, Kind, select_for
from devflow4qt.suggest import Arguments
from tests.support import git, git_project, notices, plain_cmake

PLACE: Final = Path("build/pre-push/strict-gcc")
SETTINGS: Final = ".clang-tidy"
NULLPTR: Final = "modernize-use-nullptr"
MOVED: Final = "bugprone-use-after-move"
NULL_CHECK: Final = "clang-analyzer-core.NullDereference"
CHECKS: Final = f"Checks: '-*,{NULLPTR}'\n"
NO_CHECKS: Final = "Checks: '-*'\n"
# What the check finds, and the same corrected.
ZERO: Final = "inline int *{name}() {{ return 0; }}\n"
CORRECTED: Final = "inline int *{name}() {{ return nullptr; }}\n"
CMAKE: Final = """\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES CXX)

add_custom_command(
    OUTPUT made/bridge.h
    COMMAND ${CMAKE_COMMAND} -E copy ${CMAKE_SOURCE_DIR}/bridge.h.in made/bridge.h
    DEPENDS bridge.h.in
)
add_library(demo STATIC src/a.cpp src/b.cpp src/c.cpp src/d.cpp third_party/t.cpp)
target_include_directories(demo PRIVATE include third_party)
add_library(bridged STATIC src/e.cpp ${CMAKE_BINARY_DIR}/made/bridge.h)
target_include_directories(bridged PRIVATE include ${CMAKE_BINARY_DIR}/made)

# A source of two targets, which includes a header only in the second one.
add_library(first STATIC src/two.cpp)
target_include_directories(first PRIVATE include)
add_library(second STATIC src/two.cpp)
target_include_directories(second PRIVATE include)
target_compile_definitions(second PRIVATE SECOND)

add_library(grouped STATIC grouped/x.cpp grouped/y.cpp)
target_include_directories(grouped PRIVATE include)
set_target_properties(grouped PROPERTIES UNITY_BUILD ON)

# Nobody can make what this one needs.
add_custom_command(OUTPUT never/made.h COMMAND ${CMAKE_COMMAND} -E false)
add_library(optional STATIC EXCLUDE_FROM_ALL
    optional/o.cpp ${CMAKE_BINARY_DIR}/never/made.h
)
target_include_directories(optional PRIVATE include ${CMAKE_BINARY_DIR}/never)
"""


def includes_of(*names: str) -> str:
    return "".join(f'#include "{name}"\n' for name in names)


FILES: Final = {
    ".gitignore": "/build/\n",
    "CMakeLists.txt": CMAKE,
    "bridge.h.in": includes_of("behind.h"),
    **{
        f"include/{name}.h": CORRECTED.format(name=name)
        for name in (
            *("a", "c", "far", "behind", "second", "grouped", "vendor", "alone"),
            "optional",
        )
    },
    "src/a.cpp": includes_of("a.h", "c.h"),
    "src/b.cpp": includes_of("a.h", "far.h"),
    "src/c.cpp": includes_of("c.h"),
    "src/d.cpp": includes_of("far.h"),
    "src/e.cpp": includes_of("bridge.h"),
    "src/two.cpp": f"#ifdef SECOND\n{includes_of('second.h')}#endif\n",
    "src/port_win.cpp": "int port;\n",
    "src/names.cppm": "int names;\n",
    "grouped/x.cpp": includes_of("grouped.h"),
    "grouped/y.cpp": "int y;\n",
    "optional/o.cpp": includes_of("made.h", "optional.h"),
    # Its checks are switched on only where a test wants it as a source for a header.
    f"optional/{SETTINGS}": NO_CHECKS,
    "third_party/t.cpp": includes_of("t.h", "vendor.h"),
    "third_party/t.h": ZERO.format(name="t"),
    f"third_party/{SETTINGS}": NO_CHECKS,
    SETTINGS: CHECKS,
}


@dataclass
class BuiltMade:
    """What the hook gets of its build. Ninja makes what the object files need.

    Attributes:
        calls: For each call of `make_for()` the names of the sources, and whether they
            are needed.
    """

    build: Build
    entries: Sequence[Entry]
    ninja: Path
    lock: int | None = None
    is_used_again: bool = False
    described: str = "without Qt 6"
    calls: list[tuple[list[str], bool]] = field(default_factory=list)

    def make_for(self, entries: Iterable[Entry], *, is_needed: bool = True) -> bool:
        entries = list(entries)
        self.calls.append((sorted({each.file.name for each in entries}), is_needed))
        folder = self.build.folder
        objects = [str(each.object.relative_to(folder)) for each in entries]
        needs = self._inputs(objects) - {str(each.file) for each in entries}
        # Without a name Ninja would build everything.
        if not needs or not self._ninja(*sorted(needs)).returncode:
            return True
        if is_needed:
            raise NotMadeError("a file cannot be made")
        return False

    def _inputs(self, objects: Sequence[str]) -> set[str]:
        """Return what has to be there before these objects are compiled."""
        text = self._ninja("-t", "query", *objects).stdout
        blocks = re.findall(r"^  input: .*\n((?:    .*\n)*)", text, re.MULTILINE)
        return {
            line.strip().lstrip("| ") for block in blocks for line in block.splitlines()
        }

    def _ninja(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.ninja, "-C", self.build.folder, *arguments],
            capture_output=True,
            text=True,
            check=False,
        )


class Looked(NamedTuple):
    """How the look has ended, and what it has printed."""

    result: Result
    out: str
    err: str


class Demo:
    """The project of a test, whose build is configured.

    Attributes:
        folder: The folder of the project.
        made: Its build.
    """

    def __init__(
        self,
        folder: Path,
        made: BuiltMade,
        tidy: Program,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        self.folder = folder
        self.made = made
        self._tidy = tidy
        self._capsys = capsys

    def write(self, name: str, text: str) -> Path:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def look(self, lines: Mapping[str, Lines], *, verbose: bool = False) -> Looked:
        """Look at the lines of files, as the hook does it."""
        output = Output(verbose=verbose)
        groups = select_for(self.folder, Kind.CLANG_TIDY, output).groups
        changed = Changed(
            {self.folder / name: each for name, each in lines.items()},
            SettingsFiles(ClangTidy(self._tidy, self.folder, output), output),
            {file: group.settings for group in groups for file in group.files},
        )
        # The hook does this before each run.
        shutil.rmtree(self.made.build.folder / COPY_FOLDER, ignore_errors=True)
        self._capsys.readouterr()
        result = look_at_changes(changed, cast("Made", self.made), 2, GIVEN, output)
        return Looked(result, *self._capsys.readouterr())

    def reasons(self, result: Result) -> dict[str, str | None]:
        """Return what has become of each file, by its name in the project."""
        return {
            str(path.relative_to(self.folder)): reason
            for path, reason in result.files.items()
        }


@pytest.fixture(scope="module")
def configured(
    programs: Mapping[str, Program], tmp_path_factory: pytest.TempPathFactory
) -> Path:
    # The space shows whether something splits a path.
    folder = tmp_path_factory.mktemp("hook_look") / "the project"
    git_project(folder, FILES)
    options = ("-G", "Ninja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON")
    answer = plain_cmake(programs, folder, *options, folder=str(PLACE))
    assert answer.returncode == 0, answer.stderr
    return folder


@pytest.fixture
def demo(
    configured: Path,
    programs: Mapping[str, Program],
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Iterable[Demo]:
    """The project with clean sources and one check, as the current folder."""
    monkeypatch.chdir(configured)
    build = Build(configured, PLACE)
    entries = read_entries(build.folder, only_compiled=False)
    made = BuiltMade(build, entries, programs["ninja"].path)
    yield Demo(configured, made, programs[CLANG_TIDY], capsys)
    git(configured, "reset", "--hard", "--quiet")
    git(configured, "clean", "-d", "--force", "--quiet")


def heads(text: str) -> list[str]:
    """Return the first line of each finding, its path from the current folder."""
    lines = [
        line
        for line in text.splitlines()
        if re.search(r":\d+:\d+: (?:warning|error): ", line)
    ]
    return [line.removeprefix(f"{Path.cwd()}/") for line in lines]


def zero(place: str) -> str:
    """Return the first line of a finding of the check for null pointers."""
    return f"{place}: error: use nullptr [{NULLPTR},-warnings-as-errors]"


def told(text: str) -> list[str]:
    """Return the lines of the tool on standard error, without their mark."""
    mark = "devflow4qt: "
    return [
        line.removeprefix(mark) for line in text.splitlines() if line.startswith(mark)
    ]


# --- What counts


def test_only_the_lines_of_the_push(demo: Demo) -> None:
    zeros = "".join(ZERO.format(name=name) for name in ("old", "added", "last"))
    demo.write("src/a.cpp", zeros)
    looked = demo.look({"src/a.cpp": Lines({2})})
    assert heads(looked.out) == [zero("src/a.cpp:2:30")]
    assert (looked.result.errors, looked.result.no_errors) == (1, 0)
    assert looked.result.unread == ()
    assert demo.reasons(looked.result) == {"src/a.cpp": None}


def test_a_file_in_which_git_and_clang_count_other_lines(demo: Demo) -> None:
    """Another file of the push keeps its lines."""
    demo.write("src/a.cpp", f"// banner\r{ZERO.format(name='added')}")
    demo.write("src/b.cpp", f"{ZERO.format(name='old')}int added;\n")
    looked = demo.look({"src/a.cpp": Lines({1}), "src/b.cpp": Lines({2})})
    assert heads(looked.out) == [zero("src/a.cpp:2:30")]
    assert notices(looked.err) == [
        "all lines of src/a.cpp count, because git and clang number them in another way: "
        "a carriage return stands there without a line feed"
    ]


def test_a_finding_in_a_file_without_changed_lines(demo: Demo) -> None:
    demo.write("include/a.h", ZERO.format(name="a"))
    looked = demo.look({"src/a.cpp": ALL})
    assert looked.out == ""
    assert (looked.result.errors, looked.result.no_errors) == (0, 0)


def test_a_finding_that_is_no_error(demo: Demo) -> None:
    demo.write(SETTINGS, f"{CHECKS}WarningsAsErrors: 'bugprone-*'\n")
    demo.write("src/a.cpp", ZERO.format(name="a"))
    looked = demo.look({"src/a.cpp": ALL})
    assert heads(looked.out) == [f"src/a.cpp:1:26: warning: use nullptr [{NULLPTR}]"]
    assert (looked.result.errors, looked.result.no_errors) == (0, 1)


MOVE: Final = """\
#include <utility>
struct Value { Value(Value &&) noexcept; int *held; int use() const; };
int moved(Value value) {
  Value taken(std::move(value));
  return value.use();
}
"""


@pytest.mark.parametrize(("line", "count"), [(3, 0), (4, 1), (5, 1)])
def test_a_note_in_a_changed_line(line: int, count: int, demo: Demo) -> None:
    """The finding is where the value is used, and its note where it is moved away."""
    demo.write(SETTINGS, f"Checks: '-*,{MOVED}'\n")
    demo.write("src/a.cpp", MOVE)
    looked = demo.look({"src/a.cpp": Lines({line})})
    assert looked.result.errors == count
    assert len(heads(looked.out)) == count
    assert ("src/a.cpp:4:9: note: move occurred here" in looked.out) == bool(count)


@pytest.mark.parametrize(
    ("header", "source", "count"),
    [("include/a.h", "src/a.cpp", 1), ("bridge.h.in", "src/e.cpp", 0)],
    ids=["of the project", "made by the build"],
)
def test_a_finding_in_a_header_with_a_note_in_the_push(
    header: str, source: str, count: int, demo: Demo
) -> None:
    """What the build has made is not corrected there, so nothing in it counts."""
    demo.write(SETTINGS, f"Checks: '-*,{NULL_CHECK}'\n")
    demo.write(header, "inline int value(int *p) {\n  return *p;\n}\n")
    include = demo.folder.joinpath(source).read_text(encoding="utf-8").splitlines()[0]
    demo.write(source, f"{include}\nint used() {{ return value(nullptr); }}\n")
    looked = demo.look({source: Lines({2})})
    assert looked.result.errors == count
    assert [head.partition(" ")[0] for head in heads(looked.out)] == (
        ["include/a.h:2:10:"] * count
    )


@pytest.mark.parametrize(
    ("header", "source", "place"),
    [
        ("include/a.h", "src/a.cpp", "include/a.h"),
        ("bridge.h.in", "src/e.cpp", f"{PLACE}/made/bridge.h"),
    ],
    ids=["of the project", "made by the build"],
)
def test_an_error_of_clang_counts_wherever_it_is(
    header: str, source: str, place: str, demo: Demo
) -> None:
    demo.write(header, "int broken = none;\n")
    looked = demo.look({source: Lines({1})})
    assert looked.result.unread == (demo.folder / source,)
    message = f"{demo.folder / place}:1:14: error: use of undeclared identifier 'none'"
    assert message in looked.err
    assert demo.reasons(looked.result) == {source: None}


# --- Which sources


def test_the_sources_that_have_changed(demo: Demo) -> None:
    """None is compiled, and all that is said before clang-tidy starts is one line."""
    looked = demo.look({"src/a.cpp": Lines({1}), "src/b.cpp": Lines({1})})
    assert told(looked.err) == [
        "2 files have changed lines, and clang-tidy looks at 2 sources"
    ]
    assert demo.made.calls == [(["a.cpp", "b.cpp"], True)]
    assert list(demo.made.build.folder.rglob("*.o")) == []


def test_files_that_are_not_looked_at(demo: Demo) -> None:
    (demo.folder / SETTINGS).unlink()
    demo.write(f"src/{SETTINGS}", CHECKS)
    lines = dict.fromkeys(
        (
            *("src/a.cpp", "src/port_win.cpp", "src/names.cppm", "grouped/y.cpp"),
            *("third_party/t.cpp", "third_party/t.h"),
        ),
        ALL,
    )
    looked = demo.look(lines)
    no_checks = "below a .clang-tidy that switches off every check"
    assert demo.reasons(looked.result) == {
        "src/a.cpp": None,
        "src/port_win.cpp": "not compiled by the build of the hook",
        "src/names.cppm": "modules of C++ are not supported",
        "grouped/y.cpp": "no .clang-tidy in the folder or above it",
        "third_party/t.cpp": no_checks,
        "third_party/t.h": no_checks,
    }
    assert notices(looked.err) == [
        "not looked at: grouped/y.cpp: no .clang-tidy in the folder or above it",
        "not looked at: src/names.cppm: modules of C++ are not supported",
        "not looked at: src/port_win.cpp: not compiled by the build of the hook",
        f"not looked at: third_party/t.cpp and third_party/t.h: {no_checks}",
    ]
    assert told(looked.err)[0] == (
        "6 files have changed lines, and clang-tidy looks at 1 source"
    )


def test_every_name_of_c_and_cpp(demo: Demo) -> None:
    """Nothing in the project compiles or includes these files."""
    names = [f"src/new{ending}" for ending in C_AND_CPP]
    for name in names:
        demo.write(name, "")
    reasons = demo.reasons(demo.look(dict.fromkeys(names, ALL)).result)
    endings = defaultdict[str | None, list[str]](list)
    for name, reason in reasons.items():
        endings[reason].append(Path(name).suffix)
    assert endings == {
        "not compiled by the build of the hook": [".c", ".cc", ".cpp", ".cxx", ".C"],
        NOT_INCLUDED: [".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp", ".tpp"],
        "modules of C++ are not supported": [".ixx", ".cppm"],
    }


def test_a_push_in_which_nothing_can_be_looked_at(demo: Demo) -> None:
    looked = demo.look({"src/port_win.cpp": ALL})
    assert told(looked.err) == [
        "notice: not looked at: src/port_win.cpp: not compiled by the build of the hook"
    ]
    assert (looked.result.errors, looked.result.no_errors) == (0, 0)
    assert not (demo.made.build.folder / COPY_FOLDER).exists()


def test_a_source_with_two_entries(demo: Demo) -> None:
    """Each of them is looked at: the finding is there only with the second one."""
    demo.write("src/two.cpp", f"#ifdef SECOND\n{ZERO.format(name='two')}#endif\n")
    looked = demo.look({"src/two.cpp": ALL})
    assert heads(looked.out) == [zero("src/two.cpp:2:28")]


@pytest.fixture
def with_modules(demo: Demo) -> Generator[Callable[..., None]]:
    """Let the scan of a build with C++20 have found modules in sources."""
    written = []
    # As CMake writes the commands of a build that scans for modules.
    demo.made.entries = [
        entry._replace(
            arguments=(*entry.arguments, f"-fmodule-mapper={entry.object}.modmap")
        )
        for entry in demo.made.entries
    ]

    def make(*names: str) -> None:
        for entry in demo.made.entries:
            path = Path(f"{entry.object}.modmap")
            path.parent.mkdir(parents=True, exist_ok=True)
            # GCC reads the file of each source that it is asked about.
            found = "m m.gcm\n" if entry.file.name in names else ""
            path.write_text(f"$root .\n{found}", encoding="utf-8")
            written.append(path)

    yield make
    for path in set(written):
        path.unlink()


USES_MODULE: Final = "modules of C++ and sources that import them are not supported"


def test_sources_that_import_modules(
    demo: Demo, with_modules: Callable[..., None], asked: Path
) -> None:
    """The file of a module comes only with the target, and clang-tidy cannot read it."""
    with_modules("a.cpp")
    looked = demo.look(dict.fromkeys(("src/a.cpp", "src/c.cpp", "include/a.h"), ALL))
    assert demo.reasons(looked.result) == {
        "src/a.cpp": USES_MODULE,
        "src/c.cpp": None,
        "include/a.h": None,
    }
    assert through(looked) == {"src/b.cpp": "include/a.h"}
    assert "a.cpp" not in names_in(asked)
    assert looked.result.unread == ()


def test_a_header_that_only_a_source_with_a_module_includes(
    demo: Demo, with_modules: Callable[..., None]
) -> None:
    with_modules("two.cpp")
    looked = demo.look({"include/second.h": ALL})
    assert demo.reasons(looked.result) == {
        "include/second.h": f"{NOT_INCLUDED}, as far as that is known: src/two.cpp uses a "
        "module of C++"
    }


def refusal(demo: Demo, *names: str) -> ToolError:
    with pytest.raises(ToolError) as error:
        demo.look(dict.fromkeys(names, ALL))
    return error.value


HELPS_IN_UNITY: Final = (
    "take the property UNITY_BUILD of the target, or set(CMAKE_UNITY_BUILD ON), out of "
    "CMakeLists.txt, and give -DCMAKE_UNITY_BUILD=ON to the builds that shall have it"
)


def test_a_source_in_a_unity_build(demo: Demo) -> None:
    error = refusal(demo, "grouped/x.cpp", "src/a.cpp")
    assert str(error) == (
        f"a unity build hides grouped/x.cpp from clang-tidy; {HELPS_IN_UNITY}"
    )
    assert error.status is Status.FAILED
    assert demo.made.calls == []


def test_a_build_without_a_command(demo: Demo) -> None:
    demo.made = replace(demo.made, entries=[])
    error = refusal(demo, "src/a.cpp")
    assert str(error) == (
        "the build in build/pre-push/strict-gcc compiles no source, so nobody knows how "
        "clang-tidy has to read one; let the project build its sources, such as by an "
        "option in the preset strict-gcc"
    )
    assert error.status is Status.FAILED


def test_a_source_whose_files_cannot_be_made(demo: Demo) -> None:
    """The hook tries this once more in an empty folder, so it hears of it."""
    demo.write(f"optional/{SETTINGS}", CHECKS)
    with pytest.raises(NotMadeError):
        demo.look({"optional/o.cpp": ALL})


CAN_BE_OLD: Final = (
    "; or a file in build/pre-push/strict-gcc, which an earlier run has made, is out of "
    "date: remove this folder and try it again"
)


@pytest.mark.parametrize("is_used_again", [False, True])
def test_a_source_that_the_compiler_refuses(is_used_again: bool, demo: Demo) -> None:
    demo.made = replace(demo.made, is_used_again=is_used_again)
    for name in "ab":
        demo.write(f"src/{name}.cpp", f"#error no_way_of_{name}\n")
    with pytest.raises(ToolError) as error:
        demo.look(dict.fromkeys(("src/a.cpp", "src/b.cpp", "src/c.cpp"), ALL))
    assert str(error.value) == (
        "the compiler cannot read src/a.cpp and src/b.cpp; correct what is shown above"
        f"{CAN_BE_OLD if is_used_again else ''}; {AGAIN}"
    )
    assert error.value.status is Status.FAILED


def test_what_the_compiler_says_about_a_source_that_it_refuses(
    demo: Demo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LC_ALL", "C")
    source = demo.write("src/a.cpp", "#error no_way\n")
    refusal(demo, "src/a.cpp")
    err = capsys.readouterr().err
    assert f"{source}:1:2: error: #error no_way" in err.replace("'", "")
    assert " -M -MT devflow4qt -MF - -o /dev/null -w)\n" in err
    assert told(err) == []


def test_the_files_that_were_used(demo: Demo) -> None:
    """The sources of the build, and what those that are looked at include."""
    (demo.folder / "include/linked.h").symlink_to("c.h")
    demo.write("src/a.cpp", includes_of("a.h", "linked.h"))
    used = demo.look({"src/a.cpp": Lines({1}), "src/names.cppm": ALL}).result.used
    in_project = {
        str(path.relative_to(demo.folder))
        for path in used
        if path.is_relative_to(demo.folder)
        and not path.is_relative_to(demo.folder / PLACE)
    }
    assert in_project == {
        *(f"src/{name}.cpp" for name in ("a", "b", "c", "d", "e", "two")),
        *("optional/o.cpp", "third_party/t.cpp"),
        *("include/a.h", "include/linked.h", "include/c.h"),
    }


# --- Through which source a header is looked at

# All sources of the build with a check, but those that a unity build hides.
OTHERS: Final = ["a.cpp", "b.cpp", "c.cpp", "d.cpp", "e.cpp", "two.cpp"]


@pytest.fixture
def asked(demo: Demo, tmp_path: Path) -> Path:
    """A file that gets the name of each source about which the compiler is asked."""
    log, compiler = tmp_path / "asked", tmp_path / "compiler"
    log.touch()
    compiler.write_text(
        "#!/bin/sh\n"
        'for each; do case "$each" in *.cpp|*.cxx) name="${each##*/}";; esac; done\n'
        f"echo \"$name\" >> '{log}'\n"
        'exec g++ "$@"\n',
        encoding="utf-8",
    )
    compiler.chmod(0o755)
    demo.made.entries = [
        entry._replace(arguments=(str(compiler), *entry.arguments[1:]))
        for entry in demo.made.entries
    ]
    return log


def names_in(log: Path) -> list[str]:
    return sorted(log.read_text(encoding="utf-8").splitlines())


def through(looked: Looked) -> dict[str, str]:
    """Return the headers that each source is looked at for."""
    pattern = re.compile(r"(.+) (?:is|are) looked at through (.+)")
    found = [pattern.fullmatch(line) for line in told(looked.err)]
    return {match[2]: match[1] for match in found if match}


def test_a_header_of_a_changed_source(demo: Demo, asked: Path) -> None:
    """No other source is asked, also not the one with the name of the header."""
    looked = demo.look({"include/a.h": ALL, "src/b.cpp": ALL})
    assert told(looked.err) == [
        "2 files have changed lines, and clang-tidy looks at 1 source",
        "include/a.h is looked at through src/b.cpp",
    ]
    assert demo.reasons(looked.result) == {"include/a.h": None, "src/b.cpp": None}
    assert demo.made.calls == [(["b.cpp"], True)]
    assert names_in(asked) == ["b.cpp"]


def test_a_header_of_the_source_with_its_name(demo: Demo, asked: Path) -> None:
    looked = demo.look({"include/c.h": ALL})
    assert through(looked) == {"src/c.cpp": "include/c.h"}
    assert demo.made.calls == [(["c.cpp"], False)]
    assert names_in(asked) == ["c.cpp"]


def test_a_header_of_another_source(demo: Demo, asked: Path) -> None:
    """All of them are asked, but none twice, and the first one by its path counts."""
    looked = demo.look({"include/far.h": ALL, "src/c.cpp": ALL})
    assert told(looked.err) == [
        "no changed source and none with its name includes include/far.h, so the "
        "compiler is asked about 5 more sources",
        "2 files have changed lines, and clang-tidy looks at 2 sources",
        "include/far.h is looked at through src/b.cpp",
    ]
    more = ["a.cpp", "b.cpp", "d.cpp", "e.cpp", "two.cpp"]
    assert demo.made.calls == [(["c.cpp"], True), (more, False)]
    assert names_in(asked) == [*OTHERS, "two.cpp"]  # which has two entries


def test_a_source_that_is_looked_at_for_another_header(demo: Demo, asked: Path) -> None:
    looked = demo.look({"include/a.h": ALL, "include/c.h": ALL})
    assert through(looked) == {"src/a.cpp": "include/a.h and include/c.h"}
    assert names_in(asked) == ["a.cpp"]


def test_a_header_behind_one_that_the_build_makes(demo: Demo) -> None:
    shutil.rmtree(demo.made.build.folder / "made", ignore_errors=True)
    looked = demo.look({"include/behind.h": ALL})
    assert through(looked) == {"src/e.cpp": "include/behind.h"}


def test_a_header_of_only_one_of_two_entries(demo: Demo) -> None:
    demo.write("include/second.h", ZERO.format(name="second"))
    looked = demo.look({"include/second.h": ALL})
    assert through(looked) == {"src/two.cpp": "include/second.h"}
    assert heads(looked.out) == [zero("include/second.h:1:31")]


def test_a_header_that_is_included_by_the_name_of_a_link(demo: Demo) -> None:
    (demo.folder / "include/linked.h").symlink_to("c.h")
    for name in "ac":
        demo.write(f"src/{name}.cpp", "")
    demo.write("src/d.cpp", includes_of("linked.h"))
    demo.write("include/c.h", ZERO.format(name="c"))
    looked = demo.look({"include/c.h": ALL})
    assert through(looked) == {"src/d.cpp": "include/c.h"}
    assert looked.result.errors == 1


def test_a_header_that_two_sources_include(demo: Demo) -> None:
    """A finding is there once. The header needs no settings of its own."""
    (demo.folder / SETTINGS).rename(demo.folder / "src" / SETTINGS)
    demo.write("include/a.h", ZERO.format(name="a"))
    looked = demo.look({"include/a.h": ALL, "src/a.cpp": ALL, "src/b.cpp": ALL})
    assert through(looked) == {"src/a.cpp": "include/a.h"}
    assert heads(looked.out) == [zero("include/a.h:1:26")]
    assert looked.result.errors == 1


def test_the_variables_of_a_preset(demo: Demo) -> None:
    """The compiler and clang-tidy both find headers by them."""
    demo.write("elsewhere/by_path.h", "")
    demo.write("src/d.cpp", includes_of("by_path.h"))
    changes = {"CPATH": (str(demo.folder / "elsewhere"),)}
    preset = Preset("strict-gcc", PLACE, {}, {}, changes, ())
    demo.made.build = replace(demo.made.build, preset=preset)
    looked = demo.look({"elsewhere/by_path.h": ALL})
    assert through(looked) == {"src/d.cpp": "elsewhere/by_path.h"}
    assert looked.result.unread == ()


NOT_INCLUDED: Final = (
    "included by no source of the build of the hook for which a check is switched on"
)


def test_headers_that_no_source_with_a_check_includes(demo: Demo, asked: Path) -> None:
    """The files of a unity build are asked last, a source without a check never."""
    looked = demo.look({"include/alone.h": ALL, "include/vendor.h": ALL})
    assert demo.reasons(looked.result) == dict.fromkeys(
        ("include/alone.h", "include/vendor.h"), NOT_INCLUDED
    )
    assert told(looked.err) == [
        "no changed source and none with its name includes include/alone.h, so the "
        "compiler is asked about 6 more sources",
        f"notice: not looked at: include/alone.h and include/vendor.h: {NOT_INCLUDED}",
    ]
    unity = "unity_0_cxx.cxx"
    assert demo.made.calls == [(OTHERS, False), ([unity], False)]
    assert names_in(asked) == [*OTHERS, "two.cpp", unity]


@pytest.mark.parametrize("verbose", [False, True])
def test_a_source_that_nobody_can_ask(verbose: bool, demo: Demo) -> None:
    """The first one is named, and nothing is refused: the push does not change it."""
    for name in "db":
        demo.write(f"src/{name}.cpp", f"#error no_way_of_{name}\n")
    looked = demo.look({"include/alone.h": ALL}, verbose=verbose)
    see = "see above" if verbose else "--verbose shows why"
    assert demo.reasons(looked.result) == {
        "include/alone.h": f"{NOT_INCLUDED}, as far as that is known: the compiler "
        f"cannot read src/b.cpp ({see})"
    }
    assert ("no_way_of_b" in looked.err, "no_way_of_d" in looked.err) == (
        verbose,
        False,
    )


@pytest.mark.parametrize("is_used_again", [False, True])
def test_a_header_that_nobody_can_read(is_used_again: bool, demo: Demo) -> None:
    """The compiler says of no source that it includes the header, but names a place."""
    demo.made = replace(demo.made, is_used_again=is_used_again)
    demo.write("include/a.h", includes_of("no_such.h"))
    error = refusal(demo, "include/a.h", "include/c.h")
    assert str(error).startswith(
        "the compiler cannot read src/a.cpp; correct what is shown above"
    )
    assert (CAN_BE_OLD in str(error)) is is_used_again


def test_a_name_of_a_header_in_the_command_of_the_compiler(demo: Demo) -> None:
    """Only what the compiler writes counts, and not the command that is shown with it."""
    note = f'-DNOTE="see {demo.folder}/include/alone.h:1"'
    demo.made.entries = [
        entry._replace(arguments=(*entry.arguments, note))
        for entry in demo.made.entries
    ]
    demo.write("src/a.cpp", includes_of("no_such.h"))
    looked = demo.look({"include/alone.h": ALL})
    assert demo.reasons(looked.result) == {
        "include/alone.h": f"{NOT_INCLUDED}, as far as that is known: the compiler "
        "cannot read src/a.cpp (--verbose shows why)"
    }


@pytest.mark.parametrize(
    ("header", "source", "refused"),
    [
        ("include/optional.h", "src/d.cpp", "the compiler cannot read src/d.cpp; "),
        ("include/grouped.h", "grouped/x.cpp", "only a unity build of grouped/x.cpp "),
    ],
    ids=["a source", "a unity build"],
)
def test_a_header_with_an_error_in_an_old_folder(
    header: str, source: str, refused: str, demo: Demo
) -> None:
    """A source that needs a file which cannot be made can include it without the error."""
    demo.write(f"optional/{SETTINGS}", CHECKS)
    demo.write(source, includes_of(Path(header).name))
    demo.write(header, includes_of("no_such.h"))
    demo.made = replace(demo.made, is_used_again=True)
    with pytest.raises(NotMadeError) as error:
        demo.look({header: ALL})
    assert error.value.reason == (
        "a file that optional/o.cpp needs cannot be made in it, and no other source "
        f"includes {header}"
    )
    demo.made = replace(demo.made, is_used_again=False)
    assert str(refusal(demo, header)).startswith(refused)


def test_a_header_beside_one_that_nobody_can_read(demo: Demo) -> None:
    """Nobody knows whether the source includes it too, so only a notice says that."""
    demo.write("src/c.cpp", includes_of("no_such.h", "c.h"))
    looked = demo.look({"include/c.h": ALL})
    assert through(looked) == {"src/a.cpp": "include/c.h"}
    demo.write("src/a.cpp", "")
    looked = demo.look({"include/c.h": ALL})
    assert demo.reasons(looked.result) == {
        "include/c.h": f"{NOT_INCLUDED}, as far as that is known: the compiler cannot "
        "read src/c.cpp (--verbose shows why)"
    }


def test_a_header_in_a_unity_build_that_nobody_can_read(demo: Demo) -> None:
    demo.write("include/grouped.h", "#error no_way\n")
    error = refusal(demo, "include/grouped.h")
    assert str(error).startswith(
        "only a unity build of grouped/x.cpp and grouped/y.cpp includes "
        "include/grouped.h, and "
    )


def test_a_source_whose_files_nobody_can_make(demo: Demo) -> None:
    """It does not keep the others from being asked, but its own answer never counts."""
    demo.write(f"optional/{SETTINGS}", CHECKS)
    looked = demo.look({"include/far.h": ALL, "include/optional.h": ALL})
    assert through(looked) == {"src/b.cpp": "include/far.h"}
    assert demo.reasons(looked.result) == {
        "include/far.h": None,
        "include/optional.h": f"{NOT_INCLUDED}, as far as that is known: a file that "
        "optional/o.cpp needs cannot be made (see above)",
    }
    together, *alone = demo.made.calls[:8]
    names = sorted(["o.cpp", *OTHERS])
    assert together == (names, False)
    assert sorted(alone) == [([name], False) for name in names]


def test_a_file_that_cannot_be_made_in_an_old_folder(demo: Demo) -> None:
    """Something that an earlier run has left can be why, so a new one has to say it."""
    demo.write(f"optional/{SETTINGS}", CHECKS)
    demo.made = replace(demo.made, is_used_again=True)
    with pytest.raises(NotMadeError) as error:
        demo.look({"include/far.h": ALL, "include/optional.h": ALL})
    assert error.value.reason == (
        "a file that optional/o.cpp needs cannot be made in it, and no other source "
        "includes include/optional.h"
    )
    assert through(demo.look({"include/far.h": ALL})) == {"src/b.cpp": "include/far.h"}


def test_a_header_that_a_unity_build_hides(demo: Demo) -> None:
    error = refusal(demo, "include/grouped.h")
    assert str(error) == (
        "only a unity build of grouped/x.cpp and grouped/y.cpp includes "
        "include/grouped.h, and "
        f"clang-tidy cannot look at a source in one; {HELPS_IN_UNITY}"
    )
    assert error.status is Status.FAILED


def test_more_files_than_a_message_names(demo: Demo) -> None:
    """Only here a user can find out what has become of each file."""
    included = [f"include/in{number}.h" for number in range(10, 25)]
    alone = [f"include/out{number}.h" for number in range(10, 25)]
    for name in included + alone:
        demo.write(name, "")
    demo.write("src/a.cpp", includes_of(*(Path(name).name for name in included)))
    looked = demo.look(dict.fromkeys(included + alone, ALL))
    first, last = ", ".join(included[:-1]), included[-1]
    assert through(looked) == {"src/a.cpp": f"{first} and {last}"}
    first, last = ", ".join(alone[:-1]), alone[-1]
    assert notices(looked.err) == [f"not looked at: {first} and {last}: {NOT_INCLUDED}"]
    end = last_line(looked.result, BY_HAND)
    assert f"see above: {', '.join(alone[:10])} and 5 more; " in end


def test_a_unity_build_without_a_check(demo: Demo) -> None:
    demo.write(f"grouped/{SETTINGS}", NO_CHECKS)
    looked = demo.look({"grouped/x.cpp": ALL, "include/grouped.h": ALL})
    assert demo.reasons(looked.result) == {
        "grouped/x.cpp": "below a .clang-tidy that switches off every check",
        "include/grouped.h": NOT_INCLUDED,
    }


# --- The filter for headers


@pytest.mark.parametrize(
    ("settings", "said"),
    [
        (
            "HeaderFilterRegex: 'src/.*'\n",
            "HeaderFilterRegex in .clang-tidy decides whether findings in include/a.h "
            "and include/c.h count",
        ),
        (
            "HeaderFilterRegex: '.*h'\nExcludeHeaderFilterRegex: 'include/.*'\n",
            "HeaderFilterRegex and ExcludeHeaderFilterRegex in .clang-tidy decide "
            "whether findings in include/a.h and include/c.h count",
        ),
    ],
)
def test_settings_that_leave_out_headers(settings: str, said: str, demo: Demo) -> None:
    demo.write(SETTINGS, CHECKS + settings)
    for name in "ac":
        demo.write(f"include/{name}.h", ZERO.format(name=name))
    looked = demo.look(dict.fromkeys(("include/a.h", "include/c.h", "src/b.cpp"), ALL))
    assert (looked.out, looked.result.errors) == ("", 0)
    assert notices(looked.err) == [said]


def test_the_filter_does_not_matter_without_a_changed_header(demo: Demo) -> None:
    demo.write(SETTINGS, f"{CHECKS}HeaderFilterRegex: 'src/.*'\n")
    assert notices(demo.look({"src/a.cpp": ALL}).err) == []


# --- The last line

BRANCH: Final = Push("1234567890abcdef", "topic", (), True, False)
COMMIT: Final = replace(BRANCH, name="1234567890")
BY_HAND: Final = Push(None, WORK_TREE, (), True, False)
GIVEN: Final = Arguments("hook", project=Path("the app"), names=("pre-push",))
OF_BRANCH: Final = (
    "this is only about topic, because prek and pre-commit name one branch of a push"
)
CORRECT: Final = "correct what is shown above"
AGAIN: Final = (
    "to look again before the next commit: devflow4qt hook --project 'the app' pre-push"
)


def result_of(
    looked: Sequence[str],
    left_out: Sequence[str] = (),
    *,
    errors: int = 0,
    no_errors: int = 0,
    unread: Sequence[str] = (),
) -> Result:
    """Return a result with files of the current folder."""
    files = {Path.cwd() / name: None for name in looked} | {
        Path.cwd() / name: "a reason" for name in left_out
    }
    sources = tuple(Path.cwd() / name for name in unread)
    return Result(files, errors, no_errors, sources, frozenset())


def last_line(result: Result, push: Push, *, is_used_again: bool = False) -> str:
    build = Build(Path.cwd(), PLACE)
    made = BuiltMade(build, (), Path("ninja"), is_used_again=is_used_again)
    return about(result, push, cast("Made", made), GIVEN)


@pytest.mark.parametrize(
    ("result", "line"),
    [
        (
            {"looked": ("a.cpp", "a.h")},
            "no finding in the changed lines of 2 files",
        ),
        (
            {"looked": ("a.cpp",), "no_errors": 1},
            "1 finding in the changed lines of 1 file; 1 finding is no error",
        ),
        (
            {"looked": ("a.cpp",), "no_errors": 2},
            "2 findings in the changed lines of 1 file; 2 findings are no errors",
        ),
        (
            {"looked": ("a.cpp",), "left_out": ("b.h",)},
            "no finding in the changed lines of 1 file; 1 file was not looked at, see "
            "above: b.h",
        ),
        (
            {"looked": (), "left_out": ("b.h", "win.cpp")},
            "nothing was looked at; the changed lines are in 2 files that were left out, "
            "see above: b.h and win.cpp",
        ),
        (
            {"looked": (), "left_out": ("win.cpp",)},
            "nothing was looked at; the changed lines are in 1 file that was left out, "
            "see above: win.cpp",
        ),
    ],
)
def test_the_last_line_of_a_success(result: dict[str, Any], line: str) -> None:
    assert last_line(result_of(**result), BRANCH) == f"{line}; {OF_BRANCH}"


@pytest.mark.parametrize(
    ("push", "end"),
    [
        (BRANCH, OF_BRANCH),
        (
            COMMIT,
            "this is only about the commit 1234567890, because prek and pre-commit name "
            "one commit of a push",
        ),
        (BY_HAND, "this is about what is on the disk"),
    ],
    ids=["branch", "commit", "by hand"],
)
def test_what_the_last_line_is_about(push: Push, end: str) -> None:
    assert last_line(result_of(["a.cpp"]), push) == (
        f"no finding in the changed lines of 1 file; {end}"
    )


SWITCH_OFF: Final = f"{CORRECT}, or switch a check off in .clang-tidy"
NOT_ALL: Final = (
    "clang-tidy could not read a.cpp, so nobody knows all findings in the changed lines "
    "of 2 files"
)


@pytest.mark.parametrize(
    ("result", "line"),
    [
        (
            {"looked": ("a.cpp", "a.h"), "errors": 1},
            f"1 finding in the changed lines of 2 files; {SWITCH_OFF}",
        ),
        (
            {"looked": ("a.cpp",), "left_out": ("b.h",), "errors": 2, "no_errors": 1},
            "3 findings in the changed lines of 1 file; 1 finding is no error; "
            f"{SWITCH_OFF}; 1 file was not looked at, see above: b.h",
        ),
        (
            {"looked": ("a.cpp", "a.h"), "unread": ("a.cpp",)},
            f"{NOT_ALL}; {CORRECT}",
        ),
        (
            {"looked": ("a.cpp", "a.h"), "unread": ("a.cpp",), "errors": 2},
            f"{NOT_ALL}; 2 findings are shown above; {SWITCH_OFF}",
        ),
    ],
)
def test_the_last_line_of_a_push_that_is_refused(
    result: dict[str, Any], line: str, home: Path
) -> None:
    with pytest.raises(ToolError) as error:
        last_line(result_of(**result), BRANCH)
    assert str(error.value) == f"{line}; {OF_BRANCH}; {AGAIN}"
    assert error.value.status is Status.FAILED


def test_a_source_that_clang_cannot_read_in_an_old_folder(home: Path) -> None:
    """A file whose rule is gone can lie there, so the folder is named."""
    result = result_of(["a.cpp", "a.h"], unread=["a.cpp"])
    with pytest.raises(ToolError) as error:
        last_line(result, BY_HAND, is_used_again=True)
    assert str(error.value) == (
        f"{NOT_ALL}; {CORRECT}{CAN_BE_OLD}; this is about what is on the disk; {AGAIN}"
    )


def test_findings_in_an_old_folder(home: Path) -> None:
    """They have nothing to do with it."""
    with pytest.raises(ToolError) as error:
        last_line(result_of(["a.cpp"], errors=1), BY_HAND, is_used_again=True)
    assert CAN_BE_OLD not in str(error.value)


def test_a_command_that_does_not_fit_in_a_line(home: Path) -> None:
    given = replace(GIVEN, project=Path("a\nb"))
    made = BuiltMade(Build(Path.cwd(), PLACE), (), Path("ninja"))
    with pytest.raises(ToolError) as error:
        about(result_of(["a.cpp"], errors=1), BY_HAND, cast("Made", made), given)
    assert str(error.value) == (
        f"1 finding in the changed lines of 1 file; {SWITCH_OFF}; this is about what is "
        "on the disk"
    )

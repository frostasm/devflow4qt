"""Which tests `devflow4qt test` runs, and what it says about those that are not there."""

import argparse
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import cli, ctest
from devflow4qt.output import Output
from devflow4qt.process import Command, ask
from devflow4qt.programs import Program
from tests.support import (
    ISOLATED,
    NOTED_TESTS,
    STEP,
    Result,
    cmake_lines,
    ctest_lines,
    end,
    fake_qt,
    git,
    paste,
    plain_cmake,
    ran,
    removes,
    run_as_user,
    snapshot,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

DEV: Final = "build/dev"
IN_DEV: Final = f"in {DEV} (Debug) without Qt 6"
NO_TESTS: Final = (
    f"devflow4qt: there is no test for the build type Debug in {DEV}; the "
    "CMakeLists.txt of the project folder has to call enable_testing(), and an option "
    "of the project can switch its tests off"
)
# How the message about a name or a label begins that no test has.
OF_DEBUG: Final = "devflow4qt: for the build type Debug, "
# Two tests with labels, one without.
LABELED: Final = f"""{NOTED_TESTS}\
noted_test(io LABELS quick)
noted_test(net LABELS slow)
noted_test(parser)
{STEP}"""
# Its tests are known only after the build, as with `gtest_discover_tests()`: a program
# tells them, here a script that reads `names.txt`. Reading the list notes that somebody
# has asked, and the build that this was too early.
FOUND: Final = r"""
enable_testing()
add_custom_command(OUTPUT found.cmake
    COMMAND sh ${CMAKE_SOURCE_DIR}/find.sh ${CMAKE_SOURCE_DIR}/names.txt
    DEPENDS names.txt)
add_custom_target(find ALL DEPENDS found.cmake)
file(WRITE ${CMAKE_BINARY_DIR}/include.cmake "
file(APPEND \"${CMAKE_BINARY_DIR}/asked\" x)
if(EXISTS \"${CMAKE_BINARY_DIR}/found.cmake\")
    include(\"${CMAKE_BINARY_DIR}/found.cmake\")
else()
    add_test(check_NOT_BUILT check_NOT_BUILT)
endif()
")
set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES ${CMAKE_BINARY_DIR}/include.cmake)
"""
FIND: Final = """\
if [ -e asked ]; then touch early; fi
while read -r name; do
    echo "add_test($name sh -c [[echo \\"\\$1\\" >>ran]] sh $name)"
done <"$1" >found.cmake
"""


def found_project(folder: Path, *names: str) -> Path:
    """Write the project `FOUND` whose program has these tests."""
    text = "".join(f"{name}\n" for name in names)
    return write_project(folder, FOUND, files={"find.sh": FIND, "names.txt": text})


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[Command]:
    """The questions to CTest, which are asked all the same, each with the lock."""
    questions: list[Command] = []

    def watched(
        command: Command, *, limit: float, lock: int | None, helps: str
    ) -> object:
        assert lock is not None
        questions.append(command)
        return ask(command, limit=limit, lock=lock, helps=helps)

    monkeypatch.setattr(ctest, "ask", watched)
    return questions


# The arguments.


@pytest.fixture
def given(monkeypatch: pytest.MonkeyPatch) -> list[argparse.Namespace]:
    """The arguments with which the commands were started; nothing is built."""
    calls: list[argparse.Namespace] = []

    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        calls.append(arguments)
        return "done"

    monkeypatch.setattr(cli, "COMMANDS", dict.fromkeys(("build", "test"), command))
    return calls


@pytest.mark.parametrize(
    ("words", "names", "labels"),
    [
        ([], [], []),
        (["a"], ["a"], []),
        (["a", "b", "a"], ["a", "b", "a"], []),
        (["-j", "2", "b", "a"], ["b", "a"], []),
        (["a", "-j", "2", "b", "--verbose", "c"], ["a", "b", "c"], []),
        (["a", "-L", "x", "b", "--label", "y"], ["a", "b"], ["x", "y"]),
        (["--label=-x", "--label=--"], [], ["-x", "--"]),
        (["", "a b"], ["", "a b"], []),
        (["build"], ["build"], []),
        (["--"], [], []),
        (["--", "-x"], ["-x"], []),
        (["--", "-4", "--help", "-x y"], ["-4", "--help", "-x y"], []),
        (
            ["a", "-j2", "b", "--", "--verbose", "--", "c"],
            ["a", "b", "--verbose", "--", "c"],
            [],
        ),
        (["-L", "x", "--", "-L", "y"], ["-L", "y"], ["x"]),
    ],
)
def test_names_and_labels_in_the_arguments(
    *,
    words: list[str],
    names: list[str],
    labels: list[str],
    tool: Tool,
    given: list[argparse.Namespace],
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo")
    assert end(tool("test", *words, cwd=project)) == (0, "devflow4qt: done")
    (arguments,) = given
    assert (list(arguments.names), arguments.labels) == (names, labels)


def test_options_among_the_names_count(
    tool: Tool, given: list[argparse.Namespace], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo")
    words = ("a", "-j", "2", "b", "--verbose", "--", "--dry-run", "-j", "3")
    assert tool("test", *words, cwd=project).status == 0
    (arguments,) = given
    assert (arguments.jobs, arguments.verbose, arguments.dry_run) == (2, True, False)


@pytest.mark.parametrize(
    ("words", "problem"),
    [
        (["-4"], "-4 (a NAME that begins with a dash stands behind --)"),
        (
            ["a", "-j2", "-x", "b"],
            "-x (a NAME that begins with a dash stands behind --)",
        ),
        (["-"], "- (a NAME that begins with a dash stands behind --)"),
        (["-x y"], "-x y (a NAME that begins with a dash stands behind --)"),
        (
            ["a", "-4", "--", "-5"],
            "-4 (a NAME that begins with a dash stands behind --)",
        ),
        (["a", "--verbos", "b"], "--verbos (did you mean --verbose?)"),
        (["--labels", "x"], "--labels (did you mean --label?)"),
    ],
)
def test_an_option_that_is_not_there(
    words: list[str],
    problem: str,
    tool: Tool,
    given: list[argparse.Namespace],
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo")
    assert end(tool("test", *words, cwd=project)) == (
        2,
        f"devflow4qt: unrecognized arguments: {problem}; see devflow4qt test --help",
    )
    assert given == []


@pytest.mark.parametrize("words", [["a"], ["--", "a"], ["--", "-x"]])
def test_a_command_without_names_refuses_them(
    words: list[str], tool: Tool, given: list[argparse.Namespace], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo")
    assert tool("build", *words, cwd=project).status == 2
    assert given == []


# The chosen tests.


@pytest.mark.scenario("test", "One test")
def test_one_test(tool: Tool, tmp_path: Path) -> None:
    names = ("io", "io.fast", "audio", "-x", "--verbose", "x")
    body = NOTED_TESTS + "".join(f"noted_test({name})\n" for name in names)
    project = write_project(tmp_path / "demo", body)
    folder = project / DEV
    for words, chosen in (
        (["io"], ["io"]),
        (["--", "-x"], ["-x"]),
        (["audio", "-j", "2", "x", "--", "--verbose"], ["--verbose", "audio", "x"]),
    ):
        assert tool("test", *words, cwd=project).status == 0
        assert ran(folder) == chosen


@pytest.mark.scenario("test", "Name with signs")
def test_a_name_with_signs(tool: Tool, tmp_path: Path) -> None:
    name = "Parser/Numbers.reads(1+1) $x"
    others = ("Parser/Numbers.reads", "Parser/Numbers-reads(1+1) $x", f"{name} 2")
    body = NOTED_TESTS + "".join(f"noted_test([[{one}]])\n" for one in (name, *others))
    project = write_project(tmp_path / "demo", body)
    result = tool("test", name, cwd=project)
    assert end(result) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    assert ran(project / DEV) == [name]
    paste(ctest_lines(result.err), project)
    assert ran(project / DEV) == [name]


@pytest.mark.parametrize(
    ("words", "chosen"),
    [
        (["a", "b", "--label", "quick"], ["a"]),
        (["--label", "quick", "--label", "slow"], ["a", "b", "c"]),
        (["-L", "quicker"], ["d"]),
    ],
)
@pytest.mark.scenario("test", "Labels and names")
def test_labels_and_names(
    words: list[str], chosen: list[str], tool: Tool, tmp_path: Path
) -> None:
    body = f"""{NOTED_TESTS}
noted_test(a LABELS quick)
noted_test(b LABELS slow)
noted_test(c)
noted_test(d LABELS quicker)
noted_test(e)
set_property(TEST c PROPERTY LABELS quick slow)
"""
    project = write_project(tmp_path / "demo", body)
    assert tool("test", *words, cwd=project).status == 0
    assert ran(project / DEV) == chosen


@pytest.mark.scenario("test", "Fixture")
def test_a_fixture(tool: Tool, tmp_path: Path) -> None:
    body = f"""{NOTED_TESTS}
noted_test(io FIXTURES_REQUIRED server)
noted_test(net FIXTURES_REQUIRED server)
noted_test(other)
noted_test(start-server FIXTURES_SETUP server)
"""
    project = write_project(tmp_path / "demo", body)
    result = tool("test", "io", "net", cwd=project)
    assert end(result) == (0, f"devflow4qt: 3 tests passed {IN_DEV}")
    order = (project / DEV / "ran").read_text(encoding="utf-8").split()
    assert order[0] == "start-server"
    assert sorted(order[1:]) == ["io", "net"]


def test_a_word_that_is_given_twice(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", LABELED)
    words = ("io", "net", "io", "-L", "quick", "-L", "quick")
    result = tool("test", *words, cwd=project)
    assert end(result) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    (line,) = ctest_lines(result.err)
    assert line.endswith(" -R '^(io|net)$' -L '^(quick)$'")
    assert ran(project / DEV) == ["io"]


@pytest.mark.parametrize("options", [[], ["--dry-run"]], ids=["real", "dry"])
@pytest.mark.parametrize("given_as", ["{}", "--label={}"], ids=["names", "labels"])
@pytest.mark.scenario("test", "Too many names")
def test_too_many_names(
    given_as: str, options: list[str], tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", LABELED)
    words = [given_as.format(f"name{number:016}") for number in range(3000)]
    result = tool("test", *options, *words, cwd=project)
    assert result.status == 2
    assert "too many for CTest" in result.last
    assert "--label" in result.last
    assert (result.out, len(result.err.splitlines())) == ("", 1)
    assert not (project / "build").exists()


def test_a_folder_that_comes_before_the_tests_are_switched_on(
    tool: Tool, tmp_path: Path
) -> None:
    """CMake names it in the list of the tests, and it has none there."""
    body = f"add_subdirectory(child)\n{NOTED_TESTS}noted_test(io)\n"
    project = write_project(tmp_path / "demo", body, files={"child/CMakeLists.txt": ""})
    assert end(tool("test", cwd=project)) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    list_of_tests = project / DEV / "CTestTestfile.cmake"
    assert 'subdirs("child")' in list_of_tests.read_text(encoding="utf-8")


# Tests that are not there.


@pytest.mark.scenario("test", "Misspelled name")
def test_a_misspelled_name(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", LABELED)
    result = tool("test", "io", "parsr", cwd=project)
    assert end(result) == (
        2,
        f"{OF_DEBUG}no test has the name 'parsr' (similar: 'parser')",
    )
    assert len(cmake_lines(result.err)) == 1
    assert ctest_lines(result.err) == []
    assert not (project / DEV / "built").exists()
    assert ran(project / DEV) == []


@pytest.mark.scenario("test", "Test that was just written")
def test_a_test_that_was_just_written(tool: Tool, tmp_path: Path) -> None:
    project = found_project(tmp_path / "demo", "Parser.Reads", "Parser.Writes")
    assert tool("test", cwd=project).status == 0
    assert ran(project / DEV) == ["Parser.Reads", "Parser.Writes"]
    found_project(project, "Parser.Reads", "Parser.Writes", "Parser.Empty")
    result = tool("test", "Parser.Empty", cwd=project)
    assert end(result) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    assert ran(project / DEV) == ["Parser.Empty"]


@pytest.mark.scenario("test", "Test that was removed")
def test_a_test_that_was_removed(tool: Tool, tmp_path: Path) -> None:
    project = found_project(tmp_path / "demo", "Parser.Reads", "Parser.Empty")
    assert tool("test", cwd=project).status == 0
    ran(project / DEV)
    found_project(project, "Parser.Reads")
    result = tool("test", "Parser.Empty", cwd=project)
    assert end(result) == (
        1,
        f"{OF_DEBUG}no test has the name 'Parser.Empty'; "
        "the project has 'Parser.Reads'",
    )
    found = (project / DEV / "found.cmake").read_text(encoding="utf-8")
    assert "Parser.Empty" not in found
    assert ctest_lines(result.err) == []
    assert ran(project / DEV) == []


def test_nothing_of_the_project_starts_before_the_build(
    tool: Tool, tmp_path: Path
) -> None:
    """An included file can start a program, so nobody reads it before."""
    project = found_project(tmp_path / "demo", "Parser.Reads")
    result = tool("test", "nowhere", cwd=project)
    assert result.status == 1
    assert (project / DEV / "asked").read_text(encoding="utf-8") == "x"
    assert not (project / DEV / "early").exists()


@pytest.mark.parametrize("more", [["--label", "quick"], []])
@pytest.mark.scenario("test", "Unknown label")
def test_an_unknown_label(more: list[str], tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", LABELED)
    result = tool("test", *more, "--label", "fast", cwd=project)
    assert end(result) == (
        2,
        f"{OF_DEBUG}no test has the label 'fast'; the project has 'quick' and 'slow'",
    )
    assert ran(project / DEV) == []


@pytest.mark.scenario("test", "Name without this label")
def test_a_name_without_this_label(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", LABELED)
    result = tool("test", "io", "--label", "slow", cwd=project)
    assert end(result) == (
        2,
        "devflow4qt: for the build type Debug, 'io' does not have the label 'slow'; "
        "leave out the names or --label",
    )
    assert not (project / DEV / "built").exists()
    assert ran(project / DEV) == []


@pytest.mark.parametrize(
    ("words", "said"),
    [
        pytest.param(
            ["pars", "nett", "Nowhere", "io"],
            "no test has the names 'pars' (similar: 'parser', 'parser.numbers'), "
            "'nett' (similar: 'net') and 'Nowhere'; "
            "the project has 'io', 'net', 'parser' and 'parser.numbers'",
            id="names",
        ),
        pytest.param(
            ["nett", "nett"],
            "no test has the name 'nett' (similar: 'net')",
            id="name given twice",
        ),
        pytest.param(
            ["-L", "x", "-L", "y"],
            "no test has the labels 'x' and 'y'; the project has 'quick' and 'slow'",
            id="labels",
        ),
        pytest.param(
            ["nett", "-L", "x"],
            "no test has the name 'nett' (similar: 'net'); "
            "no test has the label 'x'; the project has 'quick' and 'slow'",
            id="both",
        ),
        pytest.param(
            ["parser", "io", "io", "-L", "slow", "-L", "slow"],
            "'parser' and 'io' do not have the label 'slow'; "
            "leave out the names or --label",
            id="names without the label",
        ),
        pytest.param(
            ["parser", "-L", "slow", "-L", "quick"],
            "'parser' does not have one of the labels 'slow' and 'quick'; "
            "leave out the names or --label",
            id="name without the labels",
        ),
        pytest.param(
            [f"other{number:02}-zzzzzzzzzzzzzzzzzzzz" for number in range(12)],
            "no test has the names "
            + ", ".join(
                f"'other{number:02}-zzzzzzzzzzzzzzzzzzzz'" for number in range(10)
            )
            + " and 2 more; the project has 'io', 'net', 'parser' and "
            "'parser.numbers'",
            id="more than ten names",
        ),
        pytest.param(
            [f"--label=x{number:02}" for number in range(12)],
            "no test has the labels "
            + ", ".join(f"'x{number:02}'" for number in range(10))
            + " and 2 more; the project has 'quick' and 'slow'",
            id="more than ten labels",
        ),
        pytest.param(
            ["a\nb"],
            "no test has the name 'a\\nb'; "
            "the project has 'io', 'net', 'parser' and 'parser.numbers'",
            id="newline",
        ),
    ],
)
def test_what_does_not_fit(
    words: list[str], said: str, tool: Tool, tmp_path: Path
) -> None:
    body = f"{LABELED}noted_test(parser.numbers)\n"
    project = write_project(tmp_path / "demo", body)
    assert end(tool("test", *words, cwd=project)) == (2, f"{OF_DEBUG}{said}")


def test_a_label_in_a_project_without_labels(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", f"{NOTED_TESTS}noted_test(io)\n")
    assert end(tool("test", "-L", "quick", cwd=project)) == (
        2,
        f"{OF_DEBUG}no test has the label 'quick' or any other; leave out --label",
    )


def test_many_names_and_labels(tool: Tool, tmp_path: Path) -> None:
    """At most three similar names, and ten of all."""
    body = NOTED_TESTS + "".join(
        f"noted_test(suite.{number:02} LABELS l{number:02})\n" for number in range(12)
    )
    project = write_project(tmp_path / "demo", body)
    ten = ", ".join(f"'{{0}}{number:02}'" for number in range(10))
    for words, said in (
        (
            ["suite"],
            "no test has the name 'suite' "
            "(similar: 'suite.00', 'suite.01', 'suite.02')",
        ),
        (
            ["x"],
            "no test has the name 'x'; the project has "
            f"{ten.format('suite.')} and 2 more",
        ),
        (
            ["-L", "x"],
            f"no test has the label 'x'; the project has {ten.format('l')} and 2 more",
        ),
    ):
        assert end(tool("test", *words, cwd=project)) == (2, f"{OF_DEBUG}{said}")


def test_a_part_of_a_name(tool: Tool, tmp_path: Path) -> None:
    """Whoever remembers only a part finds the name; those that begin with it come first."""
    names = ("old.io", "audio.read", "io.write", "net", "io.read", "studio")
    tests = "".join(f"noted_test({name})\n" for name in names)
    project = write_project(tmp_path / "demo", f"{NOTED_TESTS}{tests}")
    for word, similar in (
        ("io", "'io.write', 'io.read', 'old.io'"),
        ("read", "'audio.read', 'io.read'"),
    ):
        said = f"no test has the name '{word}' (similar: {similar})"
        assert end(tool("test", word, cwd=project)) == (2, f"{OF_DEBUG}{said}")


def test_tests_for_another_build_type(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """CTest does not list them, so the messages name the build type of the folder."""
    body = f"""\
enable_testing()
add_test(NAME io COMMAND true CONFIGURATIONS Release)
set_tests_properties(io PROPERTIES LABELS quick)
{STEP}"""
    project = write_project(tmp_path / "demo", body)
    assert end(tool("test", cwd=project)) == (2, NO_TESTS)
    assert not (project / DEV / "built").exists()
    write_project(project, f"{body}add_test(NAME net COMMAND true)\n")
    for words, said in (
        (["io"], "no test has the name 'io'; the project has 'net'"),
        (
            ["-L", "quick"],
            "no test has the label 'quick' or any other; leave out --label",
        ),
    ):
        assert end(tool("test", *words, cwd=project)) == (2, f"{OF_DEBUG}{said}")
    # A folder of plain CMake can have none.
    plain = write_project(tmp_path / "plain", body)
    assert plain_cmake(programs, plain, "-G", "Ninja").returncode == 0
    assert end(tool("test", cwd=plain)) == (
        2,
        NO_TESTS.replace(" for the build type Debug", ""),
    )
    write_project(plain, f"{body}add_test(NAME net COMMAND true)\n")
    assert end(tool("test", "io", cwd=plain)) == (
        2,
        "devflow4qt: no test has the name 'io'; the project has 'net'",
    )


def test_thousands_of_names_that_are_not_there(tool: Tool, tmp_path: Path) -> None:
    """The names of another project: looking for similar ones takes no minutes."""
    body = "".join(f"add_test(case{number:04} true)\n" for number in range(2000))
    project = write_project(tmp_path / "demo", f"enable_testing()\n{body}")
    names = [f"case{number:04}x" for number in range(2000)]
    result = tool("test", *names, cwd=project)
    assert result.status == 2
    assert all(repr(name) in result.last for name in names[:10])
    assert repr(names[10]) not in result.last
    assert result.last.count("similar: ") == 10
    assert result.last.endswith(") and 1990 more")


# When CTest is asked.


@pytest.mark.parametrize("words", [[], ["io"]])
def test_a_list_from_before_the_build_is_not_asked_again(
    words: list[str], tool: Tool, asked: list[Command], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", LABELED)
    result = tool("test", *words, "-j", "2", cwd=project, env={"DISPLAY": ":0"})
    assert result.status == 0
    (question,) = asked
    program = ctest_lines(result.err)[0].partition(" ")[0]
    options = ("--show-only=json-v1", "--test-dir", DEV, "-C", "Debug", "-j", "2")
    assert question.args == (program, *options)


@pytest.mark.parametrize(
    ("words", "status", "last"),
    [
        ([], 0, f"devflow4qt: 1 test passed {IN_DEV}"),
        (["io"], 1, f"{OF_DEBUG}no test has the name 'io'; the project has 'late'"),
    ],
)
def test_a_list_that_changes_during_the_build(
    *,
    words: list[str],
    status: int,
    last: str,
    tool: Tool,
    asked: list[Command],
    tmp_path: Path,
) -> None:
    body = f"""{NOTED_TESTS}
noted_test(io)
add_custom_target(change ALL
    COMMAND sh ${{CMAKE_SOURCE_DIR}}/change.sh)
"""
    change = "echo 'add_test(late sh -c \"echo late >>ran\")' >CTestTestfile.cmake\n"
    project = write_project(tmp_path / "demo", body, files={"change.sh": change})
    result = tool("test", *words, cwd=project)
    assert end(result) == (status, last)
    assert len(asked) == 2
    assert ran(project / DEV) == ([] if status else ["late"])


# A project without tests.


@pytest.mark.parametrize(
    ("body", "questions"),
    [
        pytest.param("", 0, id="nothing"),
        pytest.param("enable_testing()\n", 3, id="no add_test()"),
        pytest.param("add_test(NAME io COMMAND true)\n", 0, id="no enable_testing()"),
        pytest.param("add_subdirectory(child)\n", 0, id="only in a folder"),
    ],
)
@pytest.mark.scenario("test", "No test")
def test_no_test(
    body: str, questions: int, tool: Tool, asked: list[Command], tmp_path: Path
) -> None:
    """Without a list of tests in the build folder, CTest is not even asked."""
    child = "enable_testing()\nadd_test(NAME io COMMAND true)\n"
    project = write_project(
        tmp_path / "demo", body + STEP, files={"child/CMakeLists.txt": child}
    )
    for words in ([], ["io"], ["-L", "quick"]):
        result = tool("test", *words, cwd=project)
        assert end(result) == (2, NO_TESTS)
        assert ctest_lines(result.err) == []
    assert len(asked) == questions
    assert not (project / DEV / "built").exists()


def test_no_test_after_the_build(tool: Tool, tmp_path: Path) -> None:
    project = found_project(tmp_path / "demo")
    result = tool("test", "io", cwd=project)
    assert end(result) == (1, NO_TESTS)
    assert ctest_lines(result.err) == []


SWITCHED: Final = f"""\
option(BUILD_TESTING "" ON)
if(BUILD_TESTING)
{NOTED_TESTS}
    noted_test(io)
    noted_test(net)
endif()
"""


def switched_on(line: str) -> str:
    """Return the last line for a project whose tests BUILD_TESTING switches off."""
    return f"{NO_TESTS}; if it uses BUILD_TESTING, which is off there, switch it on: {line}"


@pytest.mark.scenario("test", "Tests that are switched off")
def test_tests_that_are_switched_off(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", SWITCHED + STEP)
    assert tool("test", cwd=project).status == 0
    folder = project / DEV
    assert ran(folder) == ["io", "net"]
    (folder / "built").unlink()
    result = tool("test", "-DBUILD_TESTING=OFF", cwd=project)
    line = "devflow4qt test -DBUILD_TESTING=ON"
    assert end(result) == (2, switched_on(line))
    assert ran(folder) == []
    assert not (folder / "built").exists()
    run_as_user(line, project, programs_home)
    assert ran(folder) == ["io", "net"]
    assert (folder / "built").exists()


def test_the_offered_command_keeps_the_rest(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", SWITCHED)
    off = ("-DBUILD_TESTING=ON", "-DA=x y", "-DBUILD_TESTING:BOOL=OFF")
    result = tool("test", "io", *off, "-j", "2", cwd=project)
    line = "devflow4qt test '-DA=x y' -DBUILD_TESTING=ON --jobs 2 io"
    assert end(result) == (2, switched_on(line))
    run_as_user(line, project, programs_home)
    assert ran(project / DEV) == ["io"]


def test_a_command_of_more_lines_is_not_offered(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo")
    result = tool("test", "a\nb", "-DBUILD_TESTING=OFF", cwd=project)
    said = f"{NO_TESTS}; if it uses BUILD_TESTING, which is off there, switch it on"
    assert end(result) == (2, said)


@pytest.mark.parametrize(
    ("value", "is_off"),
    [
        *((value, True) for value in ("0", "OFF", "no", "False", "N", "ignore", "")),
        *((value, True) for value in ("NOTFOUND", "x-NOTFOUND", "x-notfound")),
        *((value, False) for value in ("ON", "1", "yes", "2", "NOTFOUND-x")),
    ],
)
def test_when_build_testing_is_off(
    value: str, is_off: bool, tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo")
    result = tool("test", f"-DBUILD_TESTING={value}", cwd=project)
    said = switched_on("devflow4qt test -DBUILD_TESTING=ON") if is_off else NO_TESTS
    assert end(result) == (2, said)


# Tests of an earlier run.

# A folder has testing on as well when the one above it had it on before.
SWITCHED_CHILDREN: Final = f"""\
option(CHILD_TESTS "" ON)
add_subdirectory(child)
add_subdirectory(child "${{CMAKE_BINARY_DIR}}/a child")
add_subdirectory(child "${{CMAKE_SOURCE_DIR}}/outside")
{NOTED_TESTS}
noted_test(io)
{STEP}"""
CHILD: Final = f"""\
if(CHILD_TESTS)
    {NOTED_TESTS}
    noted_test("in ${{CMAKE_CURRENT_BINARY_DIR}}")
endif()
"""
OLD_LISTS: Final = (
    "devflow4qt: CMake has left the tests of an earlier run registered in {}, as it "
    "does where testing is switched off, and CTest would run them; run the command again "
    "after removing the old lists: "
)


@pytest.mark.scenario("test", "Folder that has switched its tests off")
def test_a_folder_that_has_switched_its_tests_off(tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo",
        SWITCHED_CHILDREN.replace("add_subdirectory(child ", "# "),
        files={"child/CMakeLists.txt": CHILD},
    )
    folder = project / DEV
    assert tool("test", cwd=project).status == 0
    assert ran(folder) == [f"in {folder}/child", "io"]
    (folder / "built").unlink()
    result = tool("test", "-DCHILD_TESTS=OFF", cwd=project)
    line = "rm build/dev/child/CTestTestfile.cmake"
    assert end(result) == (2, OLD_LISTS.format("build/dev/child") + line)
    assert ran(folder) == []
    assert not (folder / "built").exists()
    # Without the pasted line it stays so.
    assert tool("test", "-DCHILD_TESTS=OFF", cwd=project).last == result.last
    paste([line], project)
    assert end(tool("test", "-DCHILD_TESTS=OFF", cwd=project)) == (
        0,
        f"devflow4qt: 1 test passed {IN_DEV}",
    )
    assert ran(folder) == ["io"]


@pytest.mark.parametrize("here", ["demo", "demo/build/dev", "demo/child", "."])
def test_several_folders_that_have_switched_their_tests_off(
    here: str, tool: Tool, tmp_path: Path
) -> None:
    """The line fits the folder where the user is."""
    project = write_project(
        tmp_path / "demo",
        SWITCHED_CHILDREN,
        files={"child/CMakeLists.txt": CHILD},
    )
    options = ("--project", str(project))
    assert tool("test", *options, cwd=tmp_path / "demo").status == 0
    ran(project / DEV)
    result = tool("test", *options, "-DCHILD_TESTS=OFF", cwd=tmp_path / here)
    folders = {
        "demo": ("build/dev/a child", "build/dev/child", "outside"),
        "demo/build/dev": ("a child", "child", f"{project}/outside"),
        "demo/child": (
            *(f"{project}/{name}" for name in (f"{DEV}/a child", f"{DEV}/child")),
            f"{project}/outside",
        ),
        ".": ("demo/build/dev/a child", "demo/build/dev/child", "demo/outside"),
    }[here]
    line = shlex.join(["rm", *(f"{folder}/CTestTestfile.cmake" for folder in folders)])
    said = OLD_LISTS.format(f"{folders[0]} and 2 more")
    assert end(result) == (2, said + line)
    paste([line], tmp_path / here)
    result = tool("test", *options, "-DCHILD_TESTS=OFF", cwd=tmp_path / here)
    assert end(result) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    assert ran(project / DEV) == ["io"]


def test_old_lists_in_a_folder_that_does_not_fit_in_one_line(
    tool: Tool, tmp_path: Path
) -> None:
    # A line separator of Unicode, which Ninja takes in a path, unlike a newline.
    body = f"""\
option(CHILD_TESTS "" ON)
add_subdirectory(child "${{CMAKE_SOURCE_DIR}}/out\u2028side")
{NOTED_TESTS}
noted_test(io)
"""
    project = write_project(
        tmp_path / "demo", body, files={"child/CMakeLists.txt": CHILD}
    )
    assert tool("test", cwd=project).status == 0
    result = tool("test", "-DCHILD_TESTS=OFF", cwd=project)
    said = OLD_LISTS.format("'out\\u2028side'").removesuffix(": ")
    assert end(result) == (2, said)


def test_a_folder_whose_name_looks_like_an_option(tool: Tool, tmp_path: Path) -> None:
    body = f"""\
option(CHILD_TESTS "" ON)
add_subdirectory(child "${{CMAKE_SOURCE_DIR}}/-r")
{NOTED_TESTS}
noted_test(io)
"""
    project = write_project(
        tmp_path / "demo", body, files={"child/CMakeLists.txt": CHILD}
    )
    assert tool("test", cwd=project).status == 0
    result = tool("test", "-DCHILD_TESTS=OFF", cwd=project)
    line = result.last.rpartition(": ")[2]
    assert line == f"rm {project}/-r/CTestTestfile.cmake"
    paste([line], project)
    assert tool("test", "-DCHILD_TESTS=OFF", cwd=project).status == 0


# A child whose build folder can be anywhere. With the variable AGAIN of the caller, a
# build step configures the project once more, with the child.
LATER_CHILD: Final = f"""\
option(WITH_CHILD "" ON)
option(CHILD_TESTS "" ON)
set(PLACE child CACHE STRING "")
if(WITH_CHILD)
    add_subdirectory(child "${{PLACE}}")
endif()
{NOTED_TESTS}
noted_test(io)
if(DEFINED ENV{{AGAIN}})
    add_custom_target(again ALL
        COMMAND ${{CMAKE_COMMAND}} -DWITH_CHILD=ON ${{CMAKE_BINARY_DIR}})
endif()
{STEP}"""


@pytest.fixture
def later_child(tmp_path: Path) -> Path:
    """The project `LATER_CHILD`."""
    files = {"child/CMakeLists.txt": CHILD}
    return write_project(tmp_path / "demo", LATER_CHILD, files=files)


@pytest.mark.scenario("test", "Folder that comes back during the build")
@pytest.mark.parametrize("command", ["test", "build"])
@pytest.mark.parametrize("place", ["child", "outside"])
def test_a_folder_that_comes_back_during_the_build(
    *,
    place: str,
    command: str,
    tool: Tool,
    asked: list[Command],
    later_child: Path,
) -> None:
    """Its file is an old one, also when the list from before the build was right."""
    folder = later_child / DEV
    where = f"{DEV}/child" if place == "child" else "outside"
    options = (f"-DPLACE={later_child / where}", "-DCHILD_TESTS=ON")
    assert tool("test", *options, cwd=later_child).status == 0
    assert ran(folder) == [f"in {later_child / where}", "io"]
    # What leaves the child out for one run can mark its file or not.
    assert tool(command, "-DWITH_CHILD=OFF", cwd=later_child).status == 0
    ran(folder)
    asked.clear()
    (folder / "built").unlink()
    words = ("test", "-DWITH_CHILD=OFF", "-DCHILD_TESTS=OFF")
    result = tool(*words, cwd=later_child, env={"AGAIN": "1"})
    line = f"rm {where}/CTestTestfile.cmake"
    assert end(result) == (1, OLD_LISTS.format(where) + line)
    assert (folder / "built").exists()
    assert (len(asked), ctest_lines(result.err), ran(folder)) == (1, [], [])
    paste([line], later_child)
    result = tool(*words, cwd=later_child, env={"AGAIN": "1"})
    assert end(result) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    assert ran(folder) == ["io"]


def test_a_list_that_goes_during_the_build(tool: Tool, tmp_path: Path) -> None:
    step = "add_custom_target(gone ALL COMMAND rm CTestTestfile.cmake)\n"
    project = write_project(tmp_path / "demo", f"{NOTED_TESTS}noted_test(io)\n{step}")
    assert end(tool("test", cwd=project)) == (1, NO_TESTS)


def test_a_folder_outside_that_comes_back_without_its_tests(
    tool: Tool, later_child: Path
) -> None:
    """Without the mark of `test`, only the time tells that its list is an old one."""
    place = f"-DPLACE={later_child}/outside"
    assert tool("build", place, cwd=later_child).status == 0
    assert tool("build", "-DWITH_CHILD=OFF", cwd=later_child).status == 0
    ran(later_child / DEV)
    back = ("-DWITH_CHILD=ON", "-DCHILD_TESTS=OFF")
    result = tool("test", *back, cwd=later_child)
    line = "rm outside/CTestTestfile.cmake"
    assert end(result) == (2, OLD_LISTS.format("outside") + line)
    assert ran(later_child / DEV) == []
    # With its tests CMake writes the list anew, and they run.
    back = ("-DWITH_CHILD=ON", "-DCHILD_TESTS=ON")
    assert tool("test", *back, cwd=later_child).status == 0
    assert ran(later_child / DEV) == [f"in {later_child}/outside", "io"]


@pytest.mark.scenario("build", "Folder around other builds")
def test_a_folder_around_other_builds(tool: Tool, tmp_path: Path) -> None:
    """Another run can be at work there, and it would take a marked list for an old one."""
    project = write_project(tmp_path / "demo", f"{NOTED_TESTS}noted_test(io)\n")
    write_presets(project, {"name": "all", "binaryDir": "${sourceDir}/build"})
    all_in_build = (
        0,
        "devflow4qt: 1 test passed in build (no build type) without Qt 6",
    )
    assert tool("test", cwd=project).status == 0
    ran(project / DEV)
    before = snapshot(project / DEV)
    assert end(tool("test", "--preset", "all", cwd=project)) == all_in_build
    assert snapshot(project / DEV) == before
    # Something that the project has loaded, whose files git knows.
    files = {"CTestTestfile.cmake": "# CMake generated Testfile for \n"}
    loaded = write_project(project / "build/loaded", files=files)
    git(loaded, "init", "--quiet")
    others = {folder: snapshot(folder) for folder in (project / DEV, loaded)}
    assert end(tool("test", "--preset", "all", cwd=project)) == all_in_build
    assert {folder: snapshot(folder) for folder in others} == others
    assert end(tool("test", cwd=project)) == (0, f"devflow4qt: 1 test passed {IN_DEV}")


def test_the_list_of_another_project_in_an_argument(tool: Tool, tmp_path: Path) -> None:
    """A test can print the text of a list; nothing of it is a command."""
    other = write_project(tmp_path / "other", f"{NOTED_TESTS}noted_test(io)\n")
    assert tool("test", cwd=other).status == 0
    before = snapshot(other)
    text = f"prefix\nsubdirs([[{other / DEV}]])\nsuffix"
    body = f'enable_testing()\nadd_test(NAME echo COMMAND echo "{text}")\n'
    project = write_project(tmp_path / "demo", body)
    for _ in range(2):
        result = tool("test", cwd=project)
        assert end(result) == (0, f"devflow4qt: 1 test passed {IN_DEV}")
    assert snapshot(other) == before


# The lines that `build` offers.


def test_another_qt_for_the_same_tests(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    """The folder keeps its Qt, and the offered line runs the same tests anew."""
    body = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{LABELED}"
    project = write_project(tmp_path / "demo", f"{body}noted_test(-x LABELS quick)\n")
    old, new = (fake_qt(tmp_path / f"qt/{n}", n) for n in ("6.8.3", "6.10.1"))
    result = tool("test", "--qt-path", str(old), cwd=project)
    assert end(result) == (
        0,
        f"devflow4qt: 4 tests passed in {DEV} (Debug) with Qt 6.8.3 in {old}",
    )
    ran(project / DEV)
    words = ("io", "--qt-path", str(new), "-L", "quick", "--", "-x")
    result = tool("test", *words, cwd=project)
    line = result.last.partition(f", {removes()}: ")[2]
    assert (result.status, line) == (
        2,
        f"rm -rf {DEV} && devflow4qt test --qt-path {new} --label quick -- io -x",
    )
    run_as_user(line, project, programs_home)
    assert ran(project / DEV) == ["-x", "io"]

"""The general rules of `test`, in combinations of options and projects from PICT.

`data/test.pict` says what the columns of `data/test.tsv` mean and how the table is made,
`rules.py` what has to hold for every row. No result is written by hand: which tests run
and how the run ends follows from `SAMPLES` and the requirements, in `expect()`.
"""

import csv
import os
import re
import subprocess
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Final
from xml.etree import ElementTree

import pytest

from devflow4qt.programs import Program
from tests.rules import (
    DRY,
    END_OF_OPTIONS,
    NOTES,
    OWN_VARIABLE,
    SECRET,
    SECRET_NAME,
    VERBOSE,
    WRONG,
    Case,
    check_jobs,
    check_rules,
)
from tests.support import (
    BROKEN,
    Result,
    cmake_lines,
    ctest_lines,
    paste,
    plain_cmake,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]
type Row = Mapping[str, str]

TABLE: Final = Path(__file__).parent / "data/test.tsv"
NOT_GIVEN: Final = "-"
WRONG_JOBS: Final = "~0"
REPORT: Final = "Testing/Temporary/devflow4qt.xml"

# Three of the tests, by what is special about them.
DASHED: Final = "--verbose"
SIGNS: Final = "\u00fc b(1)+$x"
ONLY_RELEASE: Final = "speed"
# A test that needs a fixture, and the two of this fixture.
NEEDS: Final = "both"
SETUP: Final = "start"
CLEANUP: Final = "stop"
# A label with signs that mean something in an expression.
SLOW: Final = "slow (1+)"
# Only the project of an earlier run has this test, and nobody else has its label.
OLD: Final = "old"
OLD_LABEL: Final = "fast"


# With `error` CTest itself fails when every test is switched off.
STRICT: Final = "CTEST_NO_TESTS_ACTION"


class End(Enum):
    """How a test can end, in the words of the last line."""

    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    OFF = "switched off"


@dataclass(frozen=True)
class Sample:
    """A test of the project.

    Attributes:
        labels: Its labels.
        fixture: What CMake is told about the fixture; empty for a test without one.
    """

    labels: tuple[str, ...] = ()
    fixture: str = ""


SAMPLES: Final = {
    "io": Sample(("quick",)),
    "net": Sample((SLOW,)),
    "io.fast": Sample(("quick",)),
    ONLY_RELEASE: Sample((SLOW,)),
    SETUP: Sample(fixture="FIXTURES_SETUP server"),
    NEEDS: Sample(("quick", SLOW), "FIXTURES_REQUIRED server"),
    CLEANUP: Sample(fixture="FIXTURES_CLEANUP server"),
    DASHED: Sample(("-q",)),
    SIGNS: Sample((SLOW,)),
}
# The tests that do not simply pass: one alone, one with a fixture, one with a dash.
VICTIMS: Final = frozenset({NEEDS, DASHED, SIGNS})
# Those that configuring decides when others are found after the build.
DECIDED: Final = frozenset({"io", "net", ONLY_RELEASE, SETUP, CLEANUP})

# The ways in which a project has all its tests, or some, only after the build.
ALL_LATE: Final = ("later", "~broken")
FOUND_LATE: Final = ("both", *ALL_LATE)

NAMES: Final = {
    NOT_GIVEN: (),
    "one": ("io",),
    "two": (NEEDS, SETUP, NEEDS),
    "signs": (SIGNS,),
    "dash": ("io", DASHED),
    "~apart": ("net",),
    "~nowhere": ("io", OLD),
}
LABELS: Final = {
    NOT_GIVEN: (),
    "quick": ("quick",),
    "two": ("quick", SLOW),
    "dash": ("-q",),
    "~nowhere": ("quick", OLD_LABEL),
}

# A test: `note.sh NAME COMMAND...` notes that it runs, says so and ends as the command.
NOTE: Final = """\
printf '%s\\t%s\\n' "$1" "${QT_QPA_PLATFORM-}" >>ran
echo "this is $1"
shift
"$@"
"""
# A finding of the sanitizer for undefined behavior, without which the program ends with 0.
OVERFLOW: Final = """\
#include <limits.h>
int main(void) {
    volatile int number = INT_MAX;
    number = number + 1;
    return 0;
}
"""
PROGRAM: Final = "add_executable(number number.c)\n"
# As many projects do it; so only the project knows the type when nobody names one.
OWN_BUILD_TYPE: Final = """\
if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "" FORCE)
endif()
"""
# The switch that many projects have.
SWITCH: Final = """\
option(BUILD_TESTING "Whether there are tests" ON)
if(BUILD_TESTING)
    enable_testing()
endif()
"""
# A build step writes the tests, as with `gtest_discover_tests()`.
FOUND_LATER: Final = """\
add_custom_command(OUTPUT found.cmake
    COMMAND ${CMAKE_COMMAND} -E copy ${CMAKE_SOURCE_DIR}/tests.cmake found.cmake
    DEPENDS tests.cmake)
add_custom_target(find ALL DEPENDS found.cmake)
file(WRITE ${CMAKE_BINARY_DIR}/include.cmake [[
if(EXISTS "${CMAKE_CURRENT_LIST_DIR}/found.cmake")
    include("${CMAKE_CURRENT_LIST_DIR}/found.cmake")
else()
    add_test(find_NOT_BUILT find_NOT_BUILT)
endif()
]])
set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES ${CMAKE_BINARY_DIR}/include.cmake)
"""
# A preset of the project, with a folder outside of it and a value that no line shows.
MINE: Final = {
    "name": "mine",
    "binaryDir": "${sourceDir}/../build out/mine",
    "environment": {"KIND": f"$penv{{{SECRET_NAME}}}", "DISPLAY": ":99"},
}
FAILING_STEP: Final = "add_custom_target(step ALL COMMAND ${CMAKE_COMMAND} -E false)\n"

START_LINE: Final = re.compile(r"^ *Start +\d+: ", re.MULTILINE)
PASSED_LINE: Final = re.compile(r" Passed +\d+\.\d+ sec$", re.MULTILINE)
COUNTED: Final = re.compile(
    r"(\d+) (?:tests? |fixtures? )?(passed|failed|skipped|switched off)"
)
# A command behind the text of a last line.
OFFERED: Final = re.compile(r": ((?:devflow4qt|rm) .*)$")


def cases() -> list[pytest.ParameterSet]:
    """Return each row with the values of PICT as its id."""
    with TABLE.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    return [pytest.param(row, id="-".join(row.values())) for row in rows]


# What has to happen.


@dataclass(frozen=True)
class Expected:
    """What a real run has to do.

    Attributes:
        status: Its exit status.
        ends: How each test ends, with the fixtures; empty when no test starts.
        noted: The tests whose program has run, in the order of their names.
        said: What the last line has to name.
    """

    status: int
    ends: Mapping[str, End] = field(default_factory=dict)
    noted: Sequence[str] = ()
    said: Sequence[str] = ()


def is_sanitized(row: Row) -> bool:
    """Whether the program is compiled with the sanitizer: a folder keeps its settings."""
    return row["PRESET"] == "asan" and row["FOLDER"] != "plain"


def is_release(row: Row) -> bool:
    """Whether the build is a Release one; the project decides when nobody else does."""
    is_named = row["DEFINE"] == "yes" or row["PRESET"] == "release"
    return is_named or row["PRESET"] == "mine" or row["FOLDER"] == "plain"


def has_old_list(row: Row) -> bool:
    """Whether a folder of the project has switched off the tests that it had before."""
    return row["TESTS"] == "child_off" and row["FOLDER"] in ("same", "plain")


def expect(
    row: Row, names: Sequence[str] | None = None, labels: Sequence[str] | None = None
) -> Expected:
    """Return what the requirements say about a real run.

    Args:
        row: The row.
        names: The names of the run; without them it has those of the row.
        labels: The labels of the run, in the same way.
    """
    names = NAMES[row["NAMES"]] if names is None else names
    labels = LABELS[row["LABELS"]] if labels is None else labels
    if row["JOBS"] == WRONG_JOBS:
        return Expected(2, said=["0"])
    if row["STATE"] == "no_configure":
        return Expected(1, said=["configuring"])
    if has_old_list(row):
        return Expected(2, said=["child"])
    ends = ends_of(row, names, labels)
    problem = what_does_not_fit(row, names, labels, ends)
    is_late = row["TESTS"] in FOUND_LATE
    if problem and not is_late:
        return Expected(2, said=problem)
    if row["STATE"] == "no_build" or problem:
        return Expected(1, said=["building"] if row["STATE"] == "no_build" else problem)
    chosen = [end for name, end in ends.items() if is_chosen(name, names, labels)]
    is_done = End.FAILED not in ends.values() and End.PASSED in chosen
    return Expected(0 if is_done else 1, ends, noted_of(row["OUTCOME"], ends))


def what_does_not_fit(
    row: Row, names: Sequence[str], labels: Sequence[str], ends: Mapping[str, End]
) -> list[str]:
    """Return what the last line names when no test may run; nothing when one does."""
    if row["TESTS"] == "~off":
        return ["enable_testing()"]
    if row["TESTS"] == "~broken":
        return ["CTest"]
    words = [*names, *labels]
    unknown = [word for word in words if word in (OLD, OLD_LABEL)]
    return unknown or ([] if ends else words)


def is_chosen(name: str, names: Sequence[str], labels: Sequence[str]) -> bool:
    """Whether a test has one of the names and one of the labels, as far as given."""
    has_label = bool(set(labels).intersection(SAMPLES[name].labels))
    return (not names or name in names) and (not labels or has_label)


def ends_of(row: Row, names: Sequence[str], labels: Sequence[str]) -> dict[str, End]:
    """Return how the chosen tests and their fixtures end; nothing when none fits."""
    outcome = row["OUTCOME"]
    there = [name for name in SAMPLES if name != ONLY_RELEASE or is_release(row)]
    taken = {name for name in there if is_chosen(name, names, labels)}
    if NEEDS in taken and outcome != "off":
        taken |= {SETUP, CLEANUP}
    ends = dict.fromkeys(sorted(taken), End.PASSED)
    goes_on = row["CALLER"] == "ubsan" or not is_sanitized(row)
    ending = {
        "fail": End.FAILED,
        "gone": End.FAILED,
        "skip": End.SKIPPED,
        "off": End.OFF,
        "finding": End.PASSED if goes_on else End.FAILED,
    }
    if outcome in ending:
        ends |= dict.fromkeys(taken & VICTIMS, ending[outcome])
    if outcome == "setup":
        ends |= dict.fromkeys(taken & {SETUP, NEEDS}, End.FAILED)
    return ends


def noted_of(outcome: str, ends: Mapping[str, End]) -> list[str]:
    """Return the tests of a run whose program runs."""
    without = {"gone": VICTIMS, "off": VICTIMS, "setup": {NEEDS}}.get(outcome, set())
    return sorted(ends.keys() - without)


# The project.


def cmake_word(text: str) -> str:
    """Return a text as one argument of CMake and CTest, whatever is in it."""
    return f"[==[{text}]==]"


@dataclass(frozen=True)
class Setting:
    """The folders of one row, all below `root`.

    Their names have a space and a letter outside of ASCII, which printed lines have to
    carry.
    """

    root: Path
    row: Row

    @property
    def project(self) -> Path:
        return self.root / "my d\u00e9mo"

    @property
    def cwd(self) -> Path:
        return {
            "here": self.project,
            "below": self.project / "src",
            "build": self.build,
            "absolute": self.root / "work",
        }[self.row["PROJECT"]]

    @property
    def build(self) -> Path:
        if self.row["PRESET"] == "mine":
            return self.root / "build out/mine"
        preset = self.row["PRESET"]
        return self.project / "build" / ("dev" if preset == NOT_GIVEN else preset)

    @property
    def env(self) -> dict[str, str]:
        """The variables of the caller, who has a display unless the row says no."""
        variables = {
            NOT_GIVEN: {},
            "ctest": {
                "CTEST_PARALLEL_LEVEL": "2",
                "CTEST_OUTPUT_ON_FAILURE": "1",
                STRICT: "error",
            },
            "no_display": {"DISPLAY": ""},
            "platform": {"DISPLAY": "", "QT_QPA_PLATFORM": "minimal"},
            "ubsan": {"UBSAN_OPTIONS": "halt_on_error=0"},
        }
        return {"DISPLAY": ":0", SECRET_NAME: SECRET, **variables[self.row["CALLER"]]}

    @property
    def platform(self) -> str:
        """The platform of Qt that each test has to get."""
        if self.row["CALLER"] == "platform":
            return "minimal"
        # The preset `mine` names a display.
        needs_one = self.row["CALLER"] == "no_display" and self.row["PRESET"] != "mine"
        return "offscreen" if needs_one else ""

    def options(self) -> list[str]:
        """Return the options that `build` has too, without a wrong value."""
        row = self.row
        options = []
        if row["PRESET"] != NOT_GIVEN:
            options += ["--preset", row["PRESET"]]
        if row["PROJECT"] == "absolute":
            options += ["--project", str(self.project)]
        if row["JOBS"] not in (NOT_GIVEN, WRONG_JOBS):
            options += ["-j", row["JOBS"]]
        if row["VERBOSE"] == "on":
            options.append(VERBOSE)
        return options

    def arguments(self) -> list[str]:
        """Return the arguments of the row, with the names where it wants them."""
        labels = LABELS[self.row["LABELS"]]
        options = self.options()
        if self.row["DEFINE"] == "yes":
            options.append("-DCMAKE_BUILD_TYPE=Release")
        if len(labels) == 1:
            options.append(f"--label={labels[0]}")
        else:
            options += [word for label in labels for word in ("-L", label)]
        if self.row["JOBS"] == WRONG_JOBS:
            options += ["-j", "0"]
        if self.row["TESTS"] == "~off":
            options.append("-DBUILD_TESTING=OFF")
        names = list(NAMES[self.row["NAMES"]])
        if DASHED in names:
            names.insert(names.index(DASHED), END_OF_OPTIONS)
        before = {"before": 0, "between": 1, "behind": len(names)}[self.row["PLACE"]]
        return [*names[:before], *options, *names[before:]]

    def noted(self) -> tuple[list[str], set[str]]:
        """Return the tests that have run, and their platforms of Qt; and forget them."""
        file = self.build / "ran"
        text = file.read_text(encoding="utf-8") if file.exists() else ""
        file.unlink(missing_ok=True)
        lines = [line.split("\t") for line in text.splitlines()]
        return sorted(name for name, _ in lines), {platform for _, platform in lines}

    def registered(self, name: str, *, outcome: str, later: bool) -> str:
        """Return the code that registers a test, for CMake or for CTest itself."""
        sample = SAMPLES.get(name, Sample((OLD_LABEL,)))
        command = ["sh", f"{self.project}/note.sh", name, "true"]
        properties = f"WORKING_DIRECTORY {cmake_word(str(self.build))} {sample.fixture}"
        if sample.labels:
            properties += f' LABELS "{";".join(sample.labels)}"'
        if name in (VICTIMS if outcome != "setup" else {SETUP}):
            if outcome in ("fail", "setup"):
                command[-1] = "false"
            elif outcome == "skip":
                command[-1:] = ["sh", "-c", "exit 77"]
                properties += " SKIP_RETURN_CODE 77"
            elif outcome == "gone":
                command = [f"{self.build}/nowhere"]
            elif outcome == "off":
                properties += " DISABLED ON"
            elif outcome == "finding":
                command[-1] = f"{self.build}/number"
        named, words = cmake_word(name), " ".join(map(cmake_word, command))
        told = f"set_tests_properties({named} PROPERTIES {properties})\n"
        if later:
            return f"add_test({named} {words})\n{told}"
        only = " CONFIGURATIONS Release" if name == ONLY_RELEASE else ""
        return f"add_test(NAME {named} COMMAND {words}{only})\n{told}"

    def write(self, *, tests: str, outcome: str, state: str, is_earlier: bool) -> None:
        """Write the project.

        Args:
            tests: How its tests are registered, as the row names it.
            outcome: How they end, as the row names it.
            state: Whether it can be configured and built, as the row names it.
            is_earlier: Whether it is the project of an earlier run, with more tests.
        """
        decided: list[str] = []
        later: list[str] = []
        for name in [*SAMPLES, *([OLD] if is_earlier else [])]:
            is_later = name not in DECIDED if tests == "both" else tests in ALL_LATE
            code = self.registered(name, outcome=outcome, later=is_later)
            if is_later and name == ONLY_RELEASE:
                code = (
                    f'if(CTEST_CONFIGURATION_TYPE STREQUAL "Release")\n{code}endif()\n'
                )
            (later if is_later else decided).append(code)
        body = BROKEN if state == "no_configure" else ""
        body += OWN_BUILD_TYPE
        if tests == "child_off":
            body += "add_subdirectory(child)\n"
        body += SWITCH + "".join(decided)
        if later:
            body += FOUND_LATER
        if tests == "~broken":
            body += (
                "file(APPEND ${CMAKE_BINARY_DIR}/include.cmake [[no_such_command()]])\n"
            )
        if state == "no_build":
            body += FAILING_STEP
        compiles = self.row["PRESET"] == "asan"
        child = "enable_testing()\n" if is_earlier else ""
        write_project(
            self.project,
            body + (PROGRAM if compiles else ""),
            languages="C" if compiles else "NONE",
            files={
                "note.sh": NOTE,
                "number.c": OVERFLOW,
                "tests.cmake": "".join(later),
                "child/CMakeLists.txt": f"{child}add_test(NAME child COMMAND true)\n",
                "src/README": "",
            },
        )


def prepare(setting: Setting, tool: Tool, programs: Mapping[str, Program]) -> None:
    """Leave the build folder as the row says, from a project with more tests.

    The tests of this project pass, and it has them in the same way as that of the row; one
    that is broken now was right before, and one without tests had them.
    """
    folder = setting.row["FOLDER"]
    if folder == "new":
        return
    tests = setting.row["TESTS"]
    fails = folder == "failed"
    setting.write(
        tests={"~off": "decided", "~broken": "later"}.get(tests, tests),
        outcome="pass",
        state="no_configure" if fails else "works",
        is_earlier=True,
    )
    own = f"-D{OWN_VARIABLE}=of the developer"
    if folder == "plain":
        preset = ["--preset", "mine"] if setting.row["PRESET"] == "mine" else []
        ninja = f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}"
        options = [*preset, "-G", "Ninja", ninja, own]
        made = plain_cmake(
            programs,
            setting.project,
            *options,
            env=setting.env,
            folder=str(setting.build),
        )
        assert made.returncode == 0, made.stderr
    else:
        # The build folder is not there yet.
        cwd = setting.cwd if setting.cwd.exists() else setting.project
        run = tool("test", *setting.options(), own, cwd=cwd, env=setting.env)
        assert run.status == (1 if fails else 0), run.err
        if not fails:
            assert OLD in setting.noted()[0]
    (setting.build / NOTES).write_text("of the developer\n", encoding="utf-8")


# The rules that only `test` has.


def read_ends(report: Path) -> list[tuple[str, End]]:
    """Return the tests in the report of a run, each with its end."""
    ends = []
    root = ElementTree.parse(report).getroot()  # noqa: S314 - from our own CTest
    for entry in root.iter("testcase"):
        end = {"run": End.PASSED, "disabled": End.OFF}.get(entry.attrib["status"])
        if end is None:
            skipped = entry.find("skipped")
            reason = "" if skipped is None else skipped.attrib["message"]
            end = End.SKIPPED if reason.startswith("SKIP_") else End.FAILED
        ends.append((entry.attrib["name"], end))
    return sorted(ends, key=lambda told: told[0])


def runs_of_ctest(text: str) -> list[str]:
    """Return the lines of an output that run tests, without a question that has failed."""
    return [line for line in ctest_lines(text) if "--show-only" not in line]


def commands(text: str) -> list[str]:
    """Return the lines of an output that configure, build and run tests."""
    return [*cmake_lines(text), *runs_of_ctest(text)]


def check_tests(setting: Setting, result: Result, expected: Expected) -> None:
    """Check which tests a real run has started, and that it says how they have ended.

    Requirements of `test`: "Chosen tests", "No such test", "Project without tests",
    "Result of the tests" and "Tests with windows".
    """
    assert result.status == expected.status, result.err
    noted, platforms = setting.noted()
    assert noted == list(expected.noted), result.err
    assert platforms <= {setting.platform}, platforms
    for words in expected.said:
        assert words in result.last, result.last
    if not expected.ends:
        assert not runs_of_ctest(result.err), result.err
        return
    ends = read_ends(setting.build / REPORT)
    assert ends == sorted(expected.ends.items()), result.err
    told = Counter({End(way): int(n) for n, way in COUNTED.findall(result.last)})
    assert told == Counter(end for _, end in ends), result.last


def check_test_output(result: Result, expected: Expected, *, verbose: bool) -> None:
    """Check what a run shows of the tests: all of them, or only those that failed.

    Requirement of `test`: "Output of the tests".
    """
    shown = {name for name in expected.noted if f"this is {name}\n" in result.out}
    if verbose:
        assert shown == set(expected.noted), result.out
        for name in expected.ends:
            assert f": {name} ." in result.out, result.out
        return
    by_end = {
        end: {name for name in expected.noted if expected.ends[name] is end}
        for end in End
    }
    assert by_end[End.FAILED] <= shown, result.out
    assert not by_end[End.PASSED] & shown, result.out
    assert not START_LINE.search(result.out), result.out
    assert not PASSED_LINE.search(result.out), result.out


def check_printed_ctest(setting: Setting, result: Result, expected: Expected) -> None:
    """Check that the printed command of CTest alone runs the same tests.

    Requirement of `cli`: "Printed commands".
    """
    (line,) = runs_of_ctest(result.err)
    ends = set(expected.ends.values())
    is_all_off = ends == {End.OFF}
    fails = End.FAILED in ends or (is_all_off and STRICT in setting.env)
    pasted = subprocess.run(
        ["sh", "-c", line],
        cwd=setting.project,
        env={**os.environ, **setting.env},
        capture_output=True,
        check=False,
    )
    assert (pasted.returncode != 0) is fails, pasted.stdout
    noted, platforms = setting.noted()
    assert noted == list(expected.noted), line
    assert platforms <= {setting.platform}, line


def offered_words(command: str) -> list[str]:
    """Return the arguments that a shell makes of an offered command of the tool."""
    script = f"devflow4qt() {{ printf '%s\\0' \"$@\"; }}\n{command}"
    made = subprocess.run(
        ["sh", "-c", script], capture_output=True, text=True, check=True
    )
    return made.stdout.split("\0")[:-1]


def check_offer(setting: Setting, result: Result, tool: Tool) -> None:
    """Check that the command of the last line does what the message says.

    Requirements of `cli`: "Offered commands", and of `test`: "Failed tests again".
    """
    row = setting.row
    expected = expect(row)
    verbose = row["VERBOSE"] == "on"
    offered = OFFERED.search(result.last)
    failed = [name for name, end in expected.ends.items() if end is End.FAILED]
    is_skipped = expected.status != 0 and End.SKIPPED in expected.ends.values()
    if failed:
        expected = expect(row, failed, ())
    elif row["TESTS"] == "~off":
        expected = expect({**row, "TESTS": "decided"})
    elif is_skipped and not verbose:
        verbose = True
    else:
        assert not offered, result.last
        return
    assert offered, result.last
    words = offered_words(offered[1])
    again = tool(*words, cwd=setting.cwd, env=setting.env)
    check_tests(setting, again, expected)
    if expected.ends:
        check_test_output(again, expected, verbose=verbose)
    check_jobs(setting.options(), again, commands)


@pytest.mark.parametrize("row", cases())
def test_the_rules_of_test(
    row: Row,
    *,
    tool: Tool,
    programs: Mapping[str, Program],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("WAYLAND_DISPLAY", "UBSAN_OPTIONS"):
        monkeypatch.delenv(name, raising=False)
    setting = Setting(tmp_path, row)
    (tmp_path / "work").mkdir()
    if row["PRESET"] == "mine":
        write_presets(setting.project, MINE)
    prepare(setting, tool, programs)
    setting.write(
        tests=row["TESTS"],
        outcome=row["OUTCOME"],
        state=row["STATE"],
        is_earlier=False,
    )
    expected = expect(row)
    results = []

    def run(arguments: Sequence[str]) -> Result:
        result = tool("test", *arguments, cwd=setting.cwd, env=setting.env)
        if DRY not in arguments:
            check_tests(setting, result, expected)
            results.append(result)
        return result

    def paste_lines(lines: list[str]) -> None:
        paste(lines, setting.project, setting.env)
        assert setting.noted()[0] == list(expected.noted), lines

    check_rules(
        Case(
            run=run,
            options=setting.arguments(),
            root=setting.root,
            cwd=setting.cwd,
            project=setting.project,
            build=setting.build,
            commands=commands,
            paste=paste_lines,
            wrong=row["JOBS"] == WRONG_JOBS,
            refused=expected.status == WRONG,
        )
    )
    if row["JOBS"] == WRONG_JOBS:
        return
    if has_old_list(row):
        offered = OFFERED.search(results[-1].last)
        assert offered, results[-1].last
        paste([offered[1]], setting.cwd)
        # The folder below has no tests any more, as if it had never had some.
        setting = replace(setting, row={**row, "TESTS": "decided"})
        expected = expect(setting.row)
        run(setting.arguments())
    if expected.ends:
        check_test_output(results[-1], expected, verbose=row["VERBOSE"] == "on")
        check_printed_ctest(setting, results[-1], expected)
    check_offer(setting, results[-1], tool)

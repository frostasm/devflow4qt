"""The general rules of `check`, in combinations of arguments and projects from PICT.

`data/check.pict` says what the columns of `data/check.tsv` mean and how the table is
made, `check_rules.py` what has to hold for every row. No result is written by hand: what
becomes of each step follows from the small model in `expect()`.

The command empties folders and starts programs, so it gets only projects below the folder
of pytest.
"""

import csv
import os
import shlex
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.check_result import State, Step
from devflow4qt.output import COMMAND, Status
from devflow4qt.record import Record, write_record
from tests.check_rules import Case, Expected, check_rules, closure, named_in_last
from tests.processes import LIMIT_S
from tests.rules import SECRET, SECRET_NAME, VERBOSE
from tests.support import Result, git, write_presets

type Row = Mapping[str, str]

TABLE: Final = Path(__file__).parent / "data/check.tsv"
NOT_GIVEN: Final = "-"
# The names that the row writes.
NAMES: Final = {
    NOT_GIVEN: (),
    "format": ("format",),
    "build": ("build",),
    "test": ("test",),
    "asan": ("asan",),
    "tidy": ("clang-tidy",),
    "backwards": ("test", "build"),
    "twice": ("asan", "asan"),
    "two": ("clang-tidy", "format"),
    "all": tuple(step.value for step in Step),
    "~wrong": ("lint",),
}
DEFINES: Final = {
    NOT_GIVEN: (),
    "one": ("-DDEMO=1",),
    "no_werror": ("-DCMAKE_COMPILE_WARNING_AS_ERROR=OFF",),
    "flags": ("-DCMAKE_CXX_FLAGS=-Wall",),
    "~broken": ("-DDEMO",),
}
# The variables of the caller, in groups; none of them may reach a build or a test.
CALLER: Final = {
    NOT_GIVEN: {},
    "flags": {"CXXFLAGS": "-w", "LDFLAGS": "-no-such-option"},
    "sanitizer": {
        "ASAN_OPTIONS": "detect_leaks=0",
        "LSAN_OPTIONS": "detect_leaks=0",
        "UBSAN_OPTIONS": "halt_on_error=0",
    },
    "gtest": {
        "GTEST_FILTER": "None.*",
        "GTEST_REPEAT": "7",
        "GTEST_TOTAL_SHARDS": "3",
        "GTEST_SHARD_INDEX": "2",
        "TESTBRIDGE_TEST_ONLY": "None.*",
    },
}
# Every function stands over several lines, whatever its body is.
STYLE: Final = "BasedOnStyle: LLVM\nAllowShortFunctionsOnASingleLine: Empty\n"
SETTINGS: Final = {
    ".clang-format": {
        "fits": STYLE,
        "differs": STYLE,
        "off": "DisableFormat: true\n",
        "~broken": "BasedOnStyle: LLVM\nIndentWidth: [\n",
    },
    ".clang-tidy": {
        "clean": "Checks: '-*,modernize-use-nullptr'\n",
        "noerror": (
            "Checks: '-*,modernize-use-nullptr'\nWarningsAsErrors: 'bugprone-*'\n"
        ),
        "off": "Checks: '-*'\n",
        "~broken": "Checks: '-*,modernize-use-nullptr'\nUnknownKey: 1\n",
    },
}
# The parameter whose value says what is in each of these files.
SETTINGS_OF: Final = {".clang-format": "FORMAT", ".clang-tidy": "TIDY"}
# The lines of the source that make it fail.
FAULTS: Final = {
    "clean": "",
    "warning": "  int unused;\n",
    "error": "#error always\n",
    "debug_error": "#ifndef NDEBUG\n#error only for Debug\n#endif\n",
}
# Memory that nothing points to any more.
LEAK: Final = """\
  void *volatile lost = new char[7];
  lost = nullptr;
  if (lost != nullptr) {
    return 1;
  }
"""
HEADER: Final = """\
inline int *inHeader() {{
  return {value};
}}
"""
SOURCE: Final = """\
#include "lib.h"

static int *inSource() {{
  return {value};
}}

int main(int argc, char ** /*argv*/) {{
{fault}{leak}  return inHeader() == inSource() ? argc - 1 : 1;
}}
"""
# A header that no source includes, so only `format` sees it.
EXTRA: Final = {"fits": "int extra();\n", "differs": "int   extra ( );\n"}
# A test that fails when a variable of the caller reaches it.
SEES_THE_CALLER: Final = "".join(
    f'test "${{{name}:-}}" != "{value}" || exit 1\n'
    for variables in CALLER.values()
    for name, value in variables.items()
)
TESTS: Final = {
    "none": "",
    "pass": "enable_testing()\nadd_test(NAME runs COMMAND app)\n",
    "fail": "enable_testing()\nadd_test(NAME runs COMMAND app --fail)\n",
    "debug": (
        "enable_testing()\nadd_test(NAME runs COMMAND app CONFIGURATIONS Debug)\n"
    ),
    "leak": "enable_testing()\nadd_test(NAME runs COMMAND app)\n",
}
# Its own target, so that the program of a test is never the only thing that counts.
CMAKE: Final = """\
cmake_minimum_required(VERSION 3.21)
project(demo LANGUAGES CXX)

add_compile_options(-Wall)
add_executable(app src/main.cpp)
{tests}"""
ENV_TEST: Final = """\
add_test(NAME env COMMAND sh ${{CMAKE_SOURCE_DIR}}/env.sh{configurations})
"""
# The presets that a row can have, each with its variables of CMake.
PRESETS: Final = {
    "strict": ("strict-gcc", {"DEMO_PRESET": "ON"}),
    "asan": (
        "asan",
        {
            "CMAKE_BUILD_TYPE": "Debug",
            "CMAKE_CXX_FLAGS": "-fsanitize=address,undefined",
        },
    ),
    "asan_bare": ("asan", {"CMAKE_BUILD_TYPE": "Debug"}),
    "other": ("dev", {}),
}
# A compiler that notes that it has been started, and is the real one then.
WRAPPER: Final = """\
#!/bin/sh
echo "$0" >>"$COMPILER_LOG"
exec {compiler} "$@"
"""


def expect(row: Row) -> Expected:
    """Say what a run has to end with, as the requirements of `check` say it."""
    named = [Step(name) for name in NAMES[row["STEPS"]] if name != "lint"]
    steps = closure(named)
    hidden = tuple(CALLER[row["CALLER"]])
    known = frozenset(step for step in steps if _is_known_left_out(row, step))
    builds = set(steps) - {Step.FORMAT}
    folders = row["FOLDERS"]
    if (
        row["STEPS"] == "~wrong"
        or row["DEFINE"] == "~broken"
        or not known.isdisjoint(named)
        or (row["FORMAT"] == "~broken" and Step.FORMAT in steps)
        or (row["TIDY"] == "~broken" and Step.CLANG_TIDY in steps)
        or (folders == "~foreign" and Step.ASAN in steps)
        or (folders == "~link" and Step.BUILD in builds)
    ):
        return Expected(Status.WRONG)
    states: dict[Step, State] = {}
    for step in steps:
        states[step] = _state(row, step, states, named, known)
    dry_states = {
        step: State.LEFT_OUT if step in known else State.PASSED for step in steps
    }
    failed = State.FAILED in states.values()
    finding = row["FINDING"] != "none" and states.get(Step.CLANG_TIDY) in (
        State.PASSED,
        State.FAILED,
    )
    return Expected(
        Status.FAILED if failed else Status.DONE,
        states=states,
        dry_states=dry_states,
        known=known,
        finding=finding,
        hidden=hidden if builds else (),
    )


def _is_known_left_out(row: Row, step: Step) -> bool:
    """Whether a step has nothing to look at before the first step begins."""
    no_git = row["PLACE"] == "bare"
    if step is Step.FORMAT:
        return no_git or row["FORMAT"] in ("none", "off")
    if step is Step.CLANG_TIDY:
        return no_git or row["TIDY"] in ("none", "off")
    return False


def _state(
    row: Row,
    step: Step,
    states: Mapping[Step, State],
    named: Sequence[Step],
    known: frozenset[Step],
) -> State:
    """Say what becomes of one step, after those in `states`."""
    if step in known:
        return State.LEFT_OUT
    build_lacks = states.get(Step.BUILD, State.PASSED) is not State.PASSED
    if step in (Step.TEST, Step.ASAN, Step.CLANG_TIDY) and build_lacks:
        return State.NOT_RUN
    nothing_to_test = State.FAILED if step in named else State.LEFT_OUT
    failed = False
    match step:
        case Step.FORMAT:
            failed = row["FORMAT"] == "differs"
        case Step.BUILD:
            failed = row["SOURCE"] == "error" or (
                row["SOURCE"] == "warning" and row["DEFINE"] != "no_werror"
            )
        case Step.TEST:
            if row["TESTS"] in ("none", "debug"):
                return nothing_to_test
            failed = row["TESTS"] == "fail"
        case Step.ASAN:
            if row["TESTS"] == "none":
                return nothing_to_test
            failed = (
                row["PRESET"] == "asan_bare"
                or row["DEFINE"] == "flags"
                or row["SOURCE"] in ("error", "debug_error")
                or row["TESTS"] in ("fail", "leak")
            )
        case Step.CLANG_TIDY:
            failed = row["FINDING"] != "none" and row["TIDY"] == "clean"
    return State.FAILED if failed else State.PASSED


def write_project(project: Path, row: Row) -> None:
    """Write the files of the project of a row."""
    finding = row["FINDING"]
    files = {
        "src/main.cpp": SOURCE.format(
            value="0" if finding == "source" else "nullptr",
            fault=FAULTS[row["SOURCE"]],
            leak=LEAK if row["TESTS"] == "leak" else "",
        ),
        "src/lib.h": HEADER.format(value="0" if finding == "header" else "nullptr"),
        "src/extra.h": EXTRA["differs" if row["FORMAT"] == "differs" else "fits"],
        ".gitignore": "/build/\n",
        "env.sh": SEES_THE_CALLER,
    }
    tests = TESTS[row["TESTS"]]
    if row["TESTS"] != "none":
        only = " CONFIGURATIONS Debug" if row["TESTS"] == "debug" else ""
        tests += ENV_TEST.format(configurations=only)
    files["CMakeLists.txt"] = CMAKE.format(tests=tests)
    for name, values in SETTINGS.items():
        if row[SETTINGS_OF[name]] in values:
            files[name] = values[row[SETTINGS_OF[name]]]
    for name, text in files.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    if row["PRESET"] != NOT_GIVEN:
        name, variables = PRESETS[row["PRESET"]]
        preset = {
            "name": name,
            "generator": "Ninja",
            "binaryDir": f"${{sourceDir}}/out/{name}",
            "cacheVariables": variables,
        }
        write_presets(project, preset)


def build(root: Path, row: Row) -> tuple[Path, list[Path]]:
    """Make the folders of a row.

    Returns:
        The folder of the project, and the files that an earlier run has left in the
        folders of its builds.
    """
    work = root / "work"
    project = work / "app" if row["PLACE"] == "below" else work
    write_project(project, row)
    (root / "away").mkdir()
    if row["PLACE"] != "bare":
        git(work, "init", "--quiet")
        git(work, "add", "--all")
        git(work, "commit", "--quiet", "--message", "first")
    check = project / "build/check"
    stale = []
    match row["FOLDERS"]:
        case "earlier":
            for name in ("strict-gcc", "asan"):
                (check / name).mkdir(parents=True)
                write_record(check / name, Record(project, accepted=True))
                stale.append(check / name / "stale.txt")
                stale[-1].write_text("of an earlier run\n", encoding="utf-8")
        case "~foreign":
            (check / "asan").mkdir(parents=True)
            (check / "asan/notes.txt").write_text("mine\n", encoding="utf-8")
        case "~link":
            (root / "theirs").mkdir()
            (root / "theirs/notes.txt").write_text("mine\n", encoding="utf-8")
            check.mkdir(parents=True)
            (check / "strict-gcc").symlink_to(root / "theirs")
    return project, stale


def cwd_of(root: Path, project: Path, row: Row) -> Path:
    return {"project": project, "inside": project / "src", "away": root / "away"}[
        row["CWD"]
    ]


def options_of(project: Path, row: Row) -> list[str]:
    """Return the options of a row, without the names of the steps."""
    options = ["--project", str(project)] if row["CWD"] == "away" else []
    options += DEFINES[row["DEFINE"]]
    if row["VERBOSE"] == "on":
        options.append(VERBOSE)
    return options


def environment(
    programs_home: Path, compilers: Path, log: Path, row: Row
) -> Mapping[str, str]:
    """Return the variables of the runs of a row."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not any(name in variables for variables in CALLER.values())
    }
    return {
        **env,
        **CALLER[row["CALLER"]],
        "XDG_DATA_HOME": str(programs_home),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "PATH": f"{compilers}{os.pathsep}{env['PATH']}",
        "COMPILER_LOG": str(log),
        SECRET_NAME: SECRET,
    }


def runners(
    tool: Path, cwd: Path, env: Mapping[str, str], *, merged: bool
) -> tuple[Callable[[Sequence[str]], Result], Callable[[str], Result]]:
    """Return what runs the command of a row, and what runs a line of a shell."""

    def start(command: Sequence[str]) -> Result:
        done = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if merged else subprocess.PIPE,
            timeout=LIMIT_S * 2,
            check=False,
        )
        out = done.stdout.decode(errors="replace")
        err = out if merged else done.stderr.decode(errors="replace")
        return Result(done.returncode, out, err)

    return (
        lambda words: start([str(tool), "check", *words]),
        lambda line: start(["sh", "-c", line]),
    )


@pytest.fixture(scope="module")
def compilers(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder for PATH with compilers that note that they have been started."""
    folder = tmp_path_factory.mktemp("compilers")
    for name in ("gcc", "g++", "cc", "c++"):
        compiler = shutil.which(name)
        assert compiler, name
        wrapper = folder / name
        wrapper.write_text(
            WRAPPER.format(compiler=shlex.quote(compiler)), encoding="utf-8"
        )
        wrapper.chmod(0o755)
    return folder


def rows() -> list[Row]:
    """Return the rows of the table."""
    with TABLE.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


def cases() -> list[pytest.ParameterSet]:
    """Return the rows of the table, each with its values as its name."""
    return [
        pytest.param(row, id=f"{number:02}-{row['STEPS']}-{row['SOURCE']}")
        for number, row in enumerate(rows(), 1)
    ]


def test_what_the_rows_reach() -> None:
    """Each step passes, fails and is left out somewhere, and some do not run."""
    reached = {
        (step, state) for row in rows() for step, state in expect(row).states.items()
    }
    wanted = {(step, State.PASSED) for step in Step}
    wanted |= {(step, State.FAILED) for step in Step}
    wanted |= {(step, State.LEFT_OUT) for step in Step if step is not Step.BUILD}
    wanted |= {(step, State.NOT_RUN) for step in (Step.TEST, Step.ASAN)}
    wanted.add((Step.CLANG_TIDY, State.NOT_RUN))
    assert wanted - reached == set()
    statuses = [expect(row).status for row in rows()]
    assert statuses.count(Status.DONE) >= len(statuses) // 4, statuses


def test_the_last_line_is_read() -> None:
    """The rules take the names of the steps from the last line, and nothing else."""
    last = (
        "devflow4qt: format and build failed; test, asan and clang-tidy did not run; "
        "no step passed; test: 1 test failed; correct what is reported above"
    )
    assert named_in_last(last) == {
        Step.FORMAT: State.FAILED,
        Step.BUILD: State.FAILED,
        Step.TEST: State.NOT_RUN,
        Step.ASAN: State.NOT_RUN,
        Step.CLANG_TIDY: State.NOT_RUN,
    }
    last = "devflow4qt: 4 steps passed; clang-tidy was left out"
    assert named_in_last(last) == {Step.CLANG_TIDY: State.LEFT_OUT}


@pytest.mark.parametrize("row", cases())
@pytest.mark.usefixtures("home")
def test_the_rules_of_check(
    row: Row,
    tmp_path: Path,
    programs_home: Path,
    compilers: Path,
    tool_in_path: Path,
) -> None:
    root = tmp_path / "row"
    project, stale = build(root, row)
    log = tmp_path / "compilers.log"
    env = environment(programs_home, compilers, log, row)
    merged = row["OUTPUT"] == "both"
    run, paste = runners(
        tool_in_path / COMMAND, cwd_of(root, project, row), env, merged=merged
    )
    check_rules(
        Case(
            run=run,
            paste=paste,
            options=options_of(project, row),
            names=NAMES[row["STEPS"]],
            root=root,
            project=project,
            compiled=lambda: log.read_text().count("\n") if log.exists() else 0,
            expected=expect(row),
            merged=merged,
            stale=stale,
        )
    )

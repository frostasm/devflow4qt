"""The order of a run of `check`, with stand-ins for its steps."""

import os
import signal
from collections.abc import Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from itertools import count
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import checking
from devflow4qt.check_result import Step
from devflow4qt.check_step import LeftOutError
from devflow4qt.output import LostOutputError, Output, Status, Stopped, ToolError
from tests.samples_check import (
    ASAN,
    BUILD,
    FORMAT,
    TEST,
    TIDY,
    Act,
    StandIn,
    told,
)
from tests.samples_format import Tool
from tests.support import end, git_project, notices, write_project

CHOOSE: Final = "choose"
PREPARE: Final = "prepare"
RUN: Final = "run"
PHASES: Final = (CHOOSE, PREPARE, RUN)

LEFT_OUT: Final = LeftOutError("WHY")
FAILED: Final = ToolError("WHY")
MISSING: Final = ToolError("WHY", Status.MISSING)
WRONG: Final = ToolError("WHY", Status.WRONG)

NAMES: Final = tuple(step.value for step in Step)
PASSED: Final = {name: f"{name} passed after 1 s: text of {name}" for name in NAMES}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project outside of a repository, so nobody looks at its files."""
    return write_project(tmp_path / "demo")


@pytest.fixture
def notes() -> list[str]:
    """What the steps were asked, one after the other."""
    return []


class Stage:
    """The stand-ins of a run; every step passes in a second, unless a test changes it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, notes: list[str]) -> None:
        self._notes = notes
        self._parts = {step: StandIn(step, notes) for step in Step}
        monkeypatch.setattr(
            checking, "_parts", lambda *_: [self._parts[step] for step in Step]
        )
        monkeypatch.setattr(checking, "monotonic", count().__next__)

    def put(
        self, step: Step, acts: Mapping[str, Act] = {}, folders: Sequence[str] = ()
    ) -> None:
        self._parts[step] = StandIn(step, self._notes, acts, folders)


@pytest.fixture
def stage(monkeypatch: pytest.MonkeyPatch, notes: list[str]) -> Stage:
    return Stage(monkeypatch, notes)


def questions(phase: str, *names: str) -> list[str]:
    return [f"{phase} {name}" for name in names]


def run_lines(lines: Mapping[str, str], *not_started: str) -> list[str]:
    """Return what a run says about its steps before the last line.

    The lines of the steps that have ended stand above the next step that begins. All of
    them stand together at the end, so those behind the last begin come only there.

    Args:
        lines: The line of each step, by its name.
        not_started: The names of those that were known not to run before the first one.
    """
    said: list[str] = []
    ended: list[str] = []
    for name, line in lines.items():
        if name not in not_started:
            said += [*ended, f"{name} begins"]
            ended = []
        ended.append(line)
    return [*said, *lines.values()]


# --- What a step can end with


@pytest.mark.parametrize("phase", PHASES)
@pytest.mark.parametrize(
    ("error", "status", "words", "last"),
    [
        (LEFT_OUT, 0, "was left out", "4 steps passed; format was left out"),
        (
            FAILED,
            1,
            "failed",
            "format failed; 4 steps passed; format: WHY; "
            "to check again: devflow4qt check format",
        ),
        (
            MISSING,
            3,
            "could not run",
            "format could not run; 4 steps passed; format: WHY; "
            "to check again: devflow4qt check format",
        ),
    ],
    ids=["left out", "failed", "missing"],
)
def test_one_step_does_not_pass(
    *,
    phase: str,
    error: Exception,
    status: int,
    words: str,
    last: str,
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    """The others run all the same."""
    stage.put(FORMAT, {phase: error})
    result = tool("check", cwd=project)
    seconds = " after 1 s" if phase == RUN and error is FAILED else ""
    lines = {**PASSED, "format": f"format {words}{seconds}: WHY"}
    not_started = () if phase == RUN else ("format",)
    assert result == (status, "", told(*run_lines(lines, *not_started), last))
    asked = {
        CHOOSE: (NAMES, NAMES[1:], NAMES[1:]),
        PREPARE: (NAMES, NAMES, NAMES[1:]),
        RUN: (NAMES, NAMES, NAMES),
    }[phase]
    assert notes == [
        question
        for which, names in zip(PHASES, asked, strict=True)
        for question in questions(which, *names)
    ]


@pytest.mark.parametrize("arguments", [(), ("format", "test")], ids=["all", "named"])
@pytest.mark.parametrize("options", [(), ("--dry-run",)], ids=["real", "dry run"])
@pytest.mark.parametrize("phase", [CHOOSE, PREPARE])
def test_wrong_settings_end_the_run_before_the_first_step(
    *,
    phase: str,
    options: tuple[str, ...],
    arguments: tuple[str, ...],
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    """Also when an earlier step cannot run anyway."""
    stage.put(FORMAT, {phase: FAILED})
    stage.put(TEST, {phase: ToolError("wrong settings", Status.WRONG)})
    result = tool("check", *options, *arguments, cwd=project)
    assert result == (2, "", told("wrong settings"))
    assert not [note for note in notes if note.startswith(RUN)]


def test_wrong_settings_that_only_the_step_shows(
    stage: Stage, tool: Tool, project: Path
) -> None:
    """They make this step fail, and the status is not that of wrong settings."""
    stage.put(ASAN, {RUN: WRONG})
    result = tool("check", cwd=project)
    lines = {**PASSED, "asan": "asan failed after 1 s: WHY"}
    last = (
        "asan failed; 4 steps passed; asan: WHY; to check again: devflow4qt check asan"
    )
    assert result == (1, "", told(*run_lines(lines), last))


# --- Named steps


@pytest.mark.parametrize("options", [(), ("--dry-run",)], ids=["real", "dry run"])
@pytest.mark.parametrize("phase", [CHOOSE, PREPARE])
def test_a_named_step_that_would_be_left_out(
    *,
    phase: str,
    options: tuple[str, ...],
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    stage.put(TEST, {phase: LEFT_OUT})
    result = tool("check", *options, "format", "test", cwd=project)
    assert result == (2, "", told("the named step test would be left out: WHY"))
    assert not [note for note in notes if note.startswith(RUN)]


def test_what_switches_a_step_on_is_for_those_who_have_named_it(
    stage: Stage, tool: Tool, project: Path
) -> None:
    """The line of a step that nobody has named only says why it was left out.

    The last line of a run that has named it has a command of its own, so it says no more.
    """
    left_out = LeftOutError("WHY", "WHY AND HOW")
    stage.put(TEST, {CHOOSE: left_out})
    stage.put(ASAN, {RUN: left_out})
    whole = tool("check", cwd=project)
    assert "devflow4qt: test was left out: WHY\n" in whole.err
    assert "devflow4qt: asan was left out: WHY\n" in whole.err
    assert "AND HOW" not in whole.err
    before = tool("check", "test", cwd=project)
    assert end(before) == (
        2,
        "devflow4qt: the named step test would be left out: WHY AND HOW",
    )
    late = tool("check", "asan", cwd=project)
    assert "devflow4qt: asan failed after 1 s: WHY AND HOW\n" in late.err
    assert late.last == (
        "devflow4qt: asan failed; no step passed; only asan was checked; asan: WHY; "
        "to check again: devflow4qt check asan"
    )


def test_what_switches_a_step_on_when_no_other_line_says_it(
    stage: Stage, tool: Tool, project: Path
) -> None:
    left_out = LeftOutError(
        "WHY", "WHY AND HOW", line="WHY AND HOW", needs_other_arguments=True
    )
    stage.put(TEST, {RUN: left_out})
    whole = tool("check", cwd=project)
    assert "devflow4qt: test was left out: WHY AND HOW\n" in whole.err
    assert end(whole) == (0, "devflow4qt: 4 steps passed; test was left out")
    alone = tool("check", "test", cwd=project)
    assert "devflow4qt: test failed after 1 s: WHY AND HOW\n" in alone.err
    assert end(alone) == (
        1,
        "devflow4qt: test failed; 1 step passed; only build and test were checked; "
        "test: WHY; what helps stands above, in what test says",
    )


def test_a_named_step_that_finds_nothing_only_when_it_runs(
    stage: Stage, tool: Tool, project: Path
) -> None:
    """The user expects it, so it has failed, and the others run."""
    stage.put(TEST, {RUN: LEFT_OUT})
    result = tool("check", "test", "asan", cwd=project)
    lines = {
        "build": PASSED["build"],
        "test": "test failed after 1 s: WHY",
        "asan": PASSED["asan"],
    }
    last = (
        "test failed; 2 steps passed; only build, test and asan were checked; "
        "test: WHY; to check again: devflow4qt check test"
    )
    assert result == (1, "", told(*run_lines(lines), last))


@pytest.mark.parametrize(
    ("arguments", "names", "last"),
    [
        ((), NAMES, "5 steps passed"),
        (NAMES[::-1], NAMES, "5 steps passed"),
        (
            ("test",),
            ("build", "test"),
            "2 steps passed; only build and test were checked",
        ),
        (
            ("clang-tidy",),
            ("build", "clang-tidy"),
            "2 steps passed; only build and clang-tidy were checked",
        ),
        (
            ("clang-tidy", "format", "clang-tidy"),
            ("format", "build", "clang-tidy"),
            "3 steps passed; only format, build and clang-tidy were checked",
        ),
        (
            ("asan", "--jobs", "2", "format"),
            ("format", "asan"),
            "2 steps passed; only format and asan were checked",
        ),
        (
            ("asan", "--", "build"),
            ("build", "asan"),
            "2 steps passed; only build and asan were checked",
        ),
    ],
)
@pytest.mark.usefixtures("stage")
def test_which_steps_run(
    *,
    arguments: tuple[str, ...],
    names: tuple[str, ...],
    last: str,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    """Each once, in the usual order, with what it needs and nothing else."""
    result = tool("check", *arguments, cwd=project)
    said = run_lines({name: PASSED[name] for name in names})
    assert result == (0, "", told(*said, last))
    assert notes == [note for phase in PHASES for note in questions(phase, *names)]


@pytest.mark.usefixtures("stage")
def test_the_line_of_a_single_step_comes_once(tool: Tool, project: Path) -> None:
    result = tool("check", "asan", cwd=project)
    last = "1 step passed; only asan was checked"
    assert result.err == told("asan begins", PASSED["asan"], last)


@pytest.mark.parametrize(
    ("arguments", "unknown"),
    [
        (("tests",), "'tests'"),
        (("format", "lint", "--jobs", "2", "tests"), "'lint' and 'tests'"),
        (("",), "''"),
        (("--", "-x"), "'-x'"),
    ],
)
@pytest.mark.usefixtures("stage")
def test_an_unknown_step(
    arguments: tuple[str, ...],
    unknown: str,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    result = tool("check", *arguments, cwd=project)
    last = (
        f"not the name of a step: {unknown}; the steps are format, build, test, asan "
        "and clang-tidy"
    )
    assert result == (2, "", told(last))
    assert notes == []


# --- After a build that has not passed


@pytest.mark.parametrize(
    ("phase", "error", "words", "status"),
    [
        (CHOOSE, FAILED, "failed", 1),
        (PREPARE, FAILED, "failed", 1),
        (PREPARE, MISSING, "could not run", 3),
        (RUN, FAILED, "failed", 1),
        (RUN, MISSING, "could not run", 3),
        (RUN, WRONG, "failed", 1),
    ],
)
def test_nothing_else_is_built_after_a_build_that_has_not_passed(
    *,
    phase: str,
    error: ToolError,
    words: str,
    status: int,
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    """What a step has found before stays its own only when it was left out."""
    stage.put(BUILD, {phase: error})
    stage.put(ASAN, {PREPARE: MISSING})
    stage.put(TIDY, {CHOOSE: LeftOutError("no settings")})
    result = tool("check", cwd=project)
    seconds = " after 1 s" if phase == RUN and words == "failed" else ""
    lines = [
        PASSED["format"],
        f"build {words}{seconds}: WHY",
        f"test did not run: build {words}",
        f"asan did not run: build {words}",
        "clang-tidy was left out: no settings",
    ]
    begins = [lines[0], "build begins"] if phase == RUN else []
    last = (
        f"build {words}; test and asan did not run; 1 step passed; "
        "clang-tidy was left out; build: WHY; to check again: devflow4qt check"
    )
    assert result == (status, "", told("format begins", *begins, *lines, last))
    assert [note for note in notes if note.startswith(RUN)] == [
        "run format",
        *(["run build"] if phase == RUN else []),
    ]


def test_a_step_before_the_build_keeps_its_result(
    stage: Stage, tool: Tool, project: Path
) -> None:
    """A failure wins over something that is missing."""
    stage.put(FORMAT, {RUN: FAILED})
    stage.put(BUILD, {PREPARE: MISSING})
    result = tool("check", cwd=project)
    assert end(result) == (
        1,
        "devflow4qt: format failed; build could not run; test, asan and clang-tidy did "
        "not run; no step passed; format: WHY; to check again: devflow4qt check",
    )


# --- The lines


def test_two_steps(
    monkeypatch: pytest.MonkeyPatch, stage: Stage, tool: Tool, project: Path
) -> None:
    """The first result is there before the second step begins."""

    def build() -> None:
        os.write(1, b"output of the build\n")

    stage.put(FORMAT, {PREPARE: FAILED})
    stage.put(BUILD, {RUN: build})
    monkeypatch.setattr(checking, "monotonic", count(step=300).__next__)
    result = tool("check", "format", "build", cwd=project)
    lines = ("format failed: WHY", "build passed after 300 s: text of build")
    last = (
        "format failed; 1 step passed; only build was checked; "
        "format: WHY; to check again: devflow4qt check format"
    )
    assert result.err == told(lines[0], "build begins", *lines, last)
    assert (result.status, result.out) == (1, "output of the build\n")


def test_nothing_is_told_twice(
    monkeypatch: pytest.MonkeyPatch, tool: Tool, project: Path
) -> None:
    """Git, or a build, can say the same to several steps."""

    def parts(*arguments: object) -> Sequence[StandIn]:
        output = arguments[2]
        assert isinstance(output, Output)

        def tell(line: str, text: str) -> None:
            output.notice("a warning")
            output.failure(line, text)

        return [
            StandIn(FORMAT, [], {CHOOSE: lambda: tell("git a", "fatal: no")}),
            StandIn(TEST, [], {CHOOSE: lambda: tell("git b", "fatal: no")}),
            StandIn(ASAN, [], {PREPARE: lambda: tell("ctest a", "")}),
            StandIn(TIDY, [], {PREPARE: lambda: tell("ctest b", "")}),
        ]

    monkeypatch.setattr(checking, "_parts", parts)
    result = tool("check", cwd=project)
    assert result.status == 0
    said = result.err.partition("devflow4qt: format begins\n")[0]
    # Without a message the command is all that there is to tell.
    assert said == told("notice: a warning") + "git a\nfatal: no\nctest a\nctest b\n"


# --- The folders


class Folders:
    """A stand-in for `Held` that notes what it is asked."""

    def __init__(self, notes: list[str], error: ToolError | None) -> None:
        self._notes = notes
        self._error = error

    def look(self, names: Sequence[str], needed: Iterable[Path]) -> None:
        paths = ", ".join(map(str, needed))
        self._notes.append(f"look at {', '.join(names)} without {paths}")
        if self._error:
            raise self._error

    def empty(self) -> None:
        self._notes.append("empty")


def put_folders(
    monkeypatch: pytest.MonkeyPatch, notes: list[str], error: ToolError | None = None
) -> None:
    @contextmanager
    def hold(_project: Path, _output: Output) -> Generator[Folders]:
        notes.append("hold")
        yield Folders(notes, error)
        notes.append("let go")

    monkeypatch.setattr(checking, "_hold", hold)


def test_when_the_folders_are_emptied(
    monkeypatch: pytest.MonkeyPatch,
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    """After every look that can end the run, before the first step, and each once."""
    put_folders(monkeypatch, notes)
    stage.put(BUILD, folders=("strict-gcc",))
    stage.put(TEST, folders=("strict-gcc",))
    stage.put(ASAN, folders=("asan",))
    assert tool("check", cwd=project).status == 0
    assert notes == [
        "hold",
        *questions(CHOOSE, *NAMES),
        *questions(PREPARE, *NAMES),
        "look at strict-gcc, asan without needed by format, needed by build, needed by "
        "test, needed by asan, needed by clang-tidy",
        "empty",
        *questions(RUN, *NAMES),
        "let go",
    ]


@pytest.mark.parametrize("phase", [CHOOSE, PREPARE])
def test_no_folder_is_emptied_for_a_step_that_cannot_run(
    *,
    phase: str,
    monkeypatch: pytest.MonkeyPatch,
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    put_folders(monkeypatch, notes)
    stage.put(BUILD, folders=("strict-gcc",))
    stage.put(ASAN, {phase: FAILED}, folders=("asan",))
    assert tool("check", cwd=project).status == 1
    look = (
        "look at strict-gcc without needed by format, needed by build, needed by test, "
        "needed by clang-tidy"
    )
    assert notes[notes.index("prepare clang-tidy") + 1 :][:2] == [look, "empty"]


def test_no_folder_is_emptied_when_the_build_cannot_run(
    monkeypatch: pytest.MonkeyPatch,
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    """Such as without a compiler: what an earlier run has built stays."""
    put_folders(monkeypatch, notes)
    stage.put(BUILD, {PREPARE: MISSING}, folders=("strict-gcc",))
    stage.put(ASAN, folders=("asan",))
    assert tool("check", cwd=project).status == 3
    assert notes[notes.index("prepare clang-tidy") + 1 :] == ["run format", "let go"]


def test_a_run_that_builds_nothing_holds_no_folder(
    monkeypatch: pytest.MonkeyPatch,
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    put_folders(monkeypatch, notes)
    stage.put(BUILD, folders=("strict-gcc",))
    assert tool("check", "format", cwd=project).status == 0
    assert notes == ["choose format", "prepare format", "run format"]


@pytest.mark.parametrize("status", [Status.WRONG, Status.MISSING, Status.FAILED])
def test_a_folder_that_may_not_be_emptied_ends_the_run(
    *,
    status: Status,
    monkeypatch: pytest.MonkeyPatch,
    stage: Stage,
    notes: list[str],
    tool: Tool,
    project: Path,
) -> None:
    put_folders(monkeypatch, notes, ToolError("somebody else's", status))
    stage.put(BUILD, folders=("strict-gcc",))
    result = tool("check", cwd=project)
    assert result == (status, "", told("somebody else's"))
    assert "empty" not in notes
    assert not [note for note in notes if note.startswith(RUN)]


# --- A request to stop, and an output that cannot be written


def test_a_stop_names_the_step(stage: Stage, tool: Tool, project: Path) -> None:
    """The lines of the steps before it stand together again, below its output."""
    stage.put(TEST, {RUN: Stopped(signal.SIGTERM, "; still running: net")})
    result = tool("check", cwd=project)
    lines = (PASSED["format"], PASSED["build"])
    assert result == (
        1,
        "",
        told(
            *("format begins", lines[0], "build begins", lines[1], "test begins"),
            *lines,
            "stopped by SIGTERM in the step test; still running: net",
        ),
    )


@pytest.mark.parametrize("phase", [CHOOSE, PREPARE])
def test_a_stop_before_the_first_step(
    phase: str, stage: Stage, tool: Tool, project: Path
) -> None:
    stage.put(TEST, {phase: Stopped(signal.SIGTERM)})
    assert tool("check", cwd=project) == (1, "", told("stopped by SIGTERM"))


@pytest.mark.usefixtures("signals")
def test_a_signal_while_a_step_starts_no_program(
    stage: Stage, notes: list[str], tool: Tool, project: Path
) -> None:
    """The step that has got it is named, and not the next one."""
    stage.put(BUILD, {RUN: lambda: signal.raise_signal(signal.SIGTERM)})
    result = tool("check", cwd=project)
    last = "devflow4qt: stopped by SIGTERM in the step build"
    assert end(result) == (1, last)
    assert notes[-1] == "run build"


@pytest.mark.parametrize("phase", PHASES)
def test_an_output_that_is_lost_ends_the_run(
    phase: str, stage: Stage, notes: list[str], tool: Tool, project: Path
) -> None:
    """It is no result of the step."""
    stage.put(FORMAT, {phase: LostOutputError("no room")})
    result = tool("check", cwd=project)
    assert end(result) == (1, "devflow4qt: no room")
    assert notes[-1] == f"{phase} format"


# --- A dry run

NOTHING_CHANGED: Final = "this dry run has changed nothing"


@pytest.mark.usefixtures("stage")
def test_a_dry_run_names_the_steps(tool: Tool, project: Path) -> None:
    """Nothing has passed, and nothing stands twice."""
    result = tool("check", "--dry-run", cwd=project)
    lines = [f"{name} would run: text of {name}" for name in NAMES]
    last = f"format, build, test, asan and clang-tidy would run; {NOTHING_CHANGED}"
    assert result == (0, "", told(*lines, last))


def test_a_dry_run_that_leaves_steps_out(
    stage: Stage, tool: Tool, project: Path
) -> None:
    stage.put(FORMAT, {CHOOSE: LEFT_OUT})
    stage.put(TIDY, {PREPARE: LEFT_OUT})
    result = tool("check", "--dry-run", cwd=project)
    assert result.err == told(
        "format would be left out: WHY",
        *(f"{name} would run: text of {name}" for name in ("build", "test", "asan")),
        "clang-tidy would be left out: WHY",
        "build, test and asan would run; format and clang-tidy would be left out; "
        f"{NOTHING_CHANGED}",
    )
    assert result.status == 0


def test_a_dry_run_of_a_run_that_would_fail(
    stage: Stage, notes: list[str], tool: Tool, project: Path
) -> None:
    stage.put(FORMAT, {PREPARE: FAILED})
    stage.put(BUILD, {PREPARE: MISSING})
    result = tool("check", "--dry-run", cwd=project)
    assert result.err == told(
        "format would fail: WHY",
        "build could not run: WHY",
        *(
            f"{name} would not run: build could not run"
            for name in ("test", "asan", "clang-tidy")
        ),
        "a real run would fail: format would fail; build could not run; test, asan and "
        f"clang-tidy would not run; {NOTHING_CHANGED}",
    )
    assert result.status == 0
    assert not [note for note in notes if note.startswith(RUN)]


def test_a_dry_run_in_which_nothing_is_left(
    stage: Stage, tool: Tool, project: Path
) -> None:
    """A real run without a step that passes ends with 1."""
    for step in Step:
        stage.put(step, {CHOOSE: LEFT_OUT})
    result = tool("check", "--dry-run", cwd=project)
    assert end(result) == (
        0,
        "devflow4qt: a real run would fail: format, build, test, asan and clang-tidy "
        f"would be left out; {NOTHING_CHANGED}",
    )


# --- Files that change during the run

CHANGED: Final = (
    "the result is not for one state of the project, because {} changed during the run"
)


def test_a_file_that_changes_during_the_run(
    stage: Stage, tool: Tool, tmp_path: Path
) -> None:
    """The notice comes before the lines of the steps, and names it for the user."""
    project = git_project(tmp_path / "demo", {"src/a.cpp": "int a;\n"})

    def change() -> None:
        (project / "src/a.cpp").write_text("int ab;\n", encoding="utf-8")

    stage.put(ASAN, {RUN: change})
    result = tool("check", "asan", "format", cwd=project / "src")
    lines = {name: PASSED[name] for name in ("format", "asan")}
    said = run_lines(lines)
    last = "2 steps passed; only format and asan were checked; " + CHANGED.format(
        "a.cpp"
    )
    assert result == (
        0,
        "",
        told(
            f"notice: project: {project}",
            *said[:3],
            "notice: changed during the run: a.cpp",
            *said[3:],
            last,
        ),
    )


def test_many_files_that_change(stage: Stage, tool: Tool, tmp_path: Path) -> None:
    names = [f"{number:02}.txt" for number in range(12)]
    project = git_project(tmp_path / "demo", {names[0]: ""})

    def add() -> None:
        (project / names[0]).unlink()
        for name in names[1:]:
            (project / name).touch()

    stage.put(FORMAT, {RUN: add})
    result = tool("check", "format", cwd=project)
    assert notices(result.err) == [
        f"changed during the run: {', '.join(names[:10])} and 2 more"
    ]
    last = "1 step passed; only format was checked; " + CHANGED.format("12 files")
    assert end(result) == (0, f"devflow4qt: {last}")


def test_a_failure_while_a_file_changes(
    stage: Stage, tool: Tool, tmp_path: Path
) -> None:
    project = git_project(tmp_path / "demo")

    def fail() -> None:
        (project / "a\nb").touch()
        raise FAILED

    stage.put(FORMAT, {RUN: fail})
    result = tool("check", "format", cwd=project)
    assert notices(result.err) == ["changed during the run: 'a\\nb'"]
    assert end(result) == (
        1,
        "devflow4qt: format failed; no step passed; only format was checked; "
        f"{CHANGED.format("'a\\nb'")}; format: WHY; "
        "to check again: devflow4qt check format",
    )


def test_git_gives_no_second_answer(stage: Stage, tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo")

    def take_away() -> None:
        (project / ".git").rename(tmp_path / "gone")

    stage.put(FORMAT, {RUN: take_away})
    result = tool("check", "format", cwd=project)
    assert notices(result.err) == [
        "nobody knows whether files have changed during the run, because git does not "
        "name them any more"
    ]
    last = "devflow4qt: 1 step passed; only format was checked"
    assert end(result) == (0, last)


def test_a_dry_run_does_not_look_for_changes(
    stage: Stage, tool: Tool, tmp_path: Path
) -> None:
    """There is no result that they could make wrong."""
    project = git_project(tmp_path / "demo")
    stage.put(FORMAT, {RUN: (project / "new.txt").touch})
    result = tool("check", "--dry-run", "format", cwd=project)
    assert result == (
        0,
        "",
        told(
            "format would run: text of format", f"format would run; {NOTHING_CHANGED}"
        ),
    )

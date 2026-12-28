"""The general rules of `check`, for any combination of its arguments and of a project.

`rules.py` is about the builds of one command; this shares with it the checks of the
output and of an unchanged folder. What becomes of each step comes from the `Expected` of
a case, which a test derives from a model of its own. The rules of a run:

1. The status follows from what becomes of the steps: 2 before the first one, otherwise 1,
   3 or 0. The last line names exactly the steps that have not passed, and each step of the
   run has exactly one line at the end.
2. A dry run ends with 2 where the real run does and otherwise with 0, changes nothing,
   starts no compiler, and prints every command that the real run starts.
3. Below `build/`, only the folders of the builds of this run have changed.
4. The same command a second time ends in the same way with the same lines, but for times
   and for the one that says that folders are emptied.
5. The command of the last line ends in the same way, and runs only what it names and
   what that needs.
6. A wrong value ends with 2, starts nothing and leaves the folders as they are.
7. A step that a whole run has left out ends with 2 or 1 when it is named.
8. No traceback, the last line has the mark, and findings stand only on standard output.

Beside these, each build that has passed has every `-D` of the run.
"""

import re
import shlex
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from devflow4qt.check_result import State, Step
from devflow4qt.cmake import read_cache
from devflow4qt.output import Status
from tests.rules import DRY, check_defines_kept, check_output, check_unchanged
from tests.support import Result, cmake_lines, ctest_lines, snapshot

MARK: Final = "devflow4qt: "
# The words of a step in a dry run.
WOULD: Final = {
    State.PASSED: "would run",
    State.LEFT_OUT: "would be left out",
    State.NOT_RUN: "would not run",
    State.FAILED: "would fail",
    State.MISSING: "could not run",
}
# The builds of the steps, by their folders in `build/check`.
FOLDERS: Final = {Step.BUILD: "strict-gcc", Step.ASAN: "asan"}
# A step needs the step `build`, which runs before it.
NEED_BUILD: Final = (Step.TEST, Step.CLANG_TIDY)
# What stands in the output of clang-tidy, and nowhere in a line of the tool.
FINDING: Final = "[modernize-use-nullptr"

_AGAIN: Final = "to check again: "
_SUGGESTED: Final = f"{MARK}after you have corrected that"
# Only a run after another one has something to empty.
_EMPTIES: Final = f"{MARK}empties "
_NAMES: Final = "|".join(step.value for step in Step)
# A part of the last line that names the steps with one of these words.
_NAMED_AS: Final = re.compile(
    rf"(?P<names>(?:(?:{_NAMES})(?:, | and )?)+) "
    r"(?P<words>failed|could not run|did not run|was left out|were left out)"
)
_WORDS: Final = {
    "failed": State.FAILED,
    "could not run": State.MISSING,
    "did not run": State.NOT_RUN,
    "was left out": State.LEFT_OUT,
    "were left out": State.LEFT_OUT,
}
_TIME: Final = re.compile(r"after \d+(\.\d+)? (s\b|seconds)")
# What a dry run cannot know for certain: the words of its notice, and what the line of a
# real run can have more than that of the dry run.
_OPEN: Final = {
    "ends with -- --quiet": re.compile(r" --quiet\b"),
    "has -k 20 behind --": re.compile(r" -k 20$"),
    "the build type, which CTest gets with -C": re.compile(r"-C \w+ "),
    "whether a target is compiled with the sanitizer for undefined": re.compile(
        r"UBSAN_OPTIONS=\S+ "
    ),
}


def closure(named: Sequence[Step]) -> tuple[Step, ...]:
    """Return the steps of a run of these names, in the order of a run."""
    steps = set(named or Step)
    if not steps.isdisjoint(NEED_BUILD):
        steps.add(Step.BUILD)
    return tuple(step for step in Step if step in steps)


@dataclass(frozen=True)
class Expected:
    """What a case has to end with, as the requirements say it.

    Attributes:
        status: That of a real run.
        states: What becomes of each step of the run, in their order; none with status 2.
        dry_states: What a dry run says about each of them.
        known: The steps of the run that are left out before the first one begins.
        finding: Whether a finding of clang-tidy is shown.
        hidden: The variables of the caller that a notice has to name.
    """

    status: int
    states: Mapping[Step, State] = field(default_factory=dict)
    dry_states: Mapping[Step, State] = field(default_factory=dict)
    known: frozenset[Step] = frozenset()
    finding: bool = False
    hidden: tuple[str, ...] = ()


@dataclass(frozen=True)
class Case:
    """A command in folders that are ready for it.

    Attributes:
        run: Runs `check` with these arguments, in the current folder of the case.
        paste: Runs a line of a shell in the same folder and with the same variables.
        options: The options of the case, without the names of steps.
        names: The names of the steps of the case, as the user writes them.
        root: The folder that holds everything that a run could change.
        project: The folder of the project.
        compiled: Returns how often a compiler has been started so far.
        expected: What the model says.
        merged: Whether both outputs go into one.
        stale: Files that the folders of a build have from before; the runs that empty
            them remove them.
    """

    run: Callable[[Sequence[str]], Result]
    paste: Callable[[str], Result]
    options: Sequence[str]
    names: Sequence[str]
    root: Path
    project: Path
    compiled: Callable[[], int]
    expected: Expected
    merged: bool = False
    stale: Sequence[Path] = ()


def check_rules(case: Case) -> None:
    """Run a case, a dry run first, and check every rule."""
    words = [*case.options, *case.names]
    before = snapshot(case.root)
    dry = case.run([DRY, *words])
    check_unchanged(before, snapshot(case.root))
    assert case.compiled() == 0, "a dry run has started a compiler"
    _check_streams(case, dry)
    first = case.run(words)
    after = snapshot(case.root)
    _check_streams(case, first)
    expected = case.expected
    assert first.status == expected.status, (
        f"{first.status}, not {expected.status}: {first.err}"
    )
    if expected.status == Status.WRONG:
        check_stops(case, before, dry, first)
        return
    assert dry.status == 0, f"dry run: {dry.status}: {dry.err}"
    check_dry_lines(case, dry)
    check_end(case, first)
    check_finding(case, first)
    check_hidden(case, first)
    check_commands(case, dry, first)
    check_folders(case, before, after)
    check_defines(case)
    again = case.run(words)
    check_same(first, again)
    check_pasted(case, first)
    check_named_left_out(case)


def _check_streams(case: Case, result: Result) -> None:
    """Rule 8: no traceback, the last line has the mark, no secret, no detail."""
    out = "" if case.merged else result.out
    verbose = "--verbose" in case.options
    check_output(Result(result.status, out, result.err), verbose=verbose)


def check_stops(
    case: Case, before: Mapping[str, tuple[int, bytes]], dry: Result, first: Result
) -> None:
    """Rules 2 and 6: a wrong value ends both runs with 2 before anything happens."""
    assert dry.status == Status.WRONG, f"dry run: {dry.status}: {dry.err}"
    check_unchanged(before, snapshot(case.root))
    assert case.compiled() == 0, "a wrong value has started a compiler"
    assert dry.last == first.last, f"dry run:\n{dry.last}\nreal run:\n{first.last}"
    lines = first.err.splitlines()
    verbs = "begins|passed|failed|could not run|did not run|was left out"
    ran = [line for line in lines if re.match(rf"{MARK}(?:{_NAMES}) (?:{verbs})", line)]
    assert not ran, f"a step has begun: {ran}"


def check_end(case: Case, result: Result) -> None:
    """Rule 1: one line for each step, the last line names those that have not passed."""
    states = case.expected.states
    lines = result.err.splitlines()
    block = lines[-1 - len(states) : -1]
    for (step, state), line in zip(states.items(), block, strict=True):
        assert re.match(rf"{MARK}{step.value} {state.value}\b", line), (
            f"{line!r} is not the line of {step.value} {state.value}:\n{result.err}"
        )
    assert named_in_last(result.last) == {
        step: state for step, state in states.items() if state is not State.PASSED
    }, result.last
    passed = sum(state is State.PASSED for state in states.values())
    count = f"{passed} step{'' if passed == 1 else 's'} passed"
    assert (count if passed else "no step passed") in result.last, result.last
    assert "changed during the run" not in result.err, result.err


def named_in_last(last: str) -> dict[Step, State]:
    """Return which steps the last line names, each with what it says about it."""
    found: dict[Step, State] = {}
    for part in last.removeprefix(MARK).split("; "):
        if match := _NAMED_AS.fullmatch(part):
            for name in re.findall(_NAMES, match["names"]):
                assert Step(name) not in found, f"{name} twice: {last}"
                found[Step(name)] = _WORDS[match["words"]]
    return found


def check_dry_lines(case: Case, dry: Result) -> None:
    """A dry run says once what each step of the run would do, and ends with all."""
    above = "\n".join(dry.err.splitlines()[:-1])
    for step in Step:
        lines = re.findall(
            rf"^{MARK}{step.value} (?:would|could) .*$", above, re.MULTILINE
        )
        if (state := case.expected.dry_states.get(step)) is None:
            assert not lines, f"{step.value} is no step of this run: {dry.err}"
            continue
        assert len(lines) == 1, f"{step.value}: {lines}: {dry.err}"
        assert lines[0].startswith(f"{MARK}{step.value} {WOULD[state]}"), lines[0]


def check_finding(case: Case, result: Result) -> None:
    """Rule 8: a finding stands on standard output, once, and nowhere else."""
    out = [line for line in result.out.splitlines() if FINDING in line]
    assert len(out) == case.expected.finding, f"{out}: {result.err}"
    if not case.merged:
        assert FINDING not in result.err, result.err


def check_hidden(case: Case, result: Result) -> None:
    """A notice names the variables of the caller that do not count."""
    notices = [
        line
        for line in result.err.splitlines()
        if line.startswith(f"{MARK}notice: ") and "of the caller" in line
    ]
    for name in case.expected.hidden:
        assert any(re.search(rf"\b{name}\b", line) for line in notices), (
            f"no notice names {name}: {result.err}"
        )


def started(text: str) -> list[str]:
    """Return the commands of an output for folders, builds and tests.

    A command that is offered for later, below a line that says so, is none of them.
    """
    lines = text.splitlines()
    found = []
    for number, line in enumerate(lines):
        if number and lines[number - 1].startswith(_SUGGESTED):
            continue
        if line.startswith("find ") or cmake_lines(line) or ctest_lines(line):
            found.append(line)
    return found


def check_commands(case: Case, dry: Result, real: Result) -> None:
    """Rule 2: the dry run has printed each command that the real run starts."""
    foretold = started(dry.out)
    if not case.merged:
        assert foretold == dry.out.splitlines(), f"not only commands: {dry.out}"
        assert not started(real.out), f"a command on standard output: {real.out}"
    notices = dry.out if case.merged else dry.err
    open_ways = [more for words, more in _OPEN.items() if words in notices]

    def plain(line: str) -> str:
        for more in open_ways:
            line = more.sub("", line)
        return line.removesuffix(" --") if open_ways else line

    rest = [plain(line) for line in foretold]
    used = started(real.err)
    for line in used:
        assert plain(line) in rest, f"not foretold: {line}\n{dry.out}"
        del rest[: rest.index(plain(line)) + 1]
    states = case.expected.states.values()
    if not set(states) - {State.PASSED}:
        assert len(used) == len(foretold), f"{dry.out}\n{real.err}"


def check_folders(
    case: Case,
    before: Mapping[str, tuple[int, bytes]],
    after: Mapping[str, tuple[int, bytes]],
) -> None:
    """Rule 3: nothing changes but the folders of the builds of this run."""
    root = case.root
    build = case.project.relative_to(root) / "build"
    mine = [
        build / "check" / folder
        for step, folder in FOLDERS.items()
        if step in case.expected.states
    ]
    # The folders around them can be new, and get a new time with that.
    around = {str(build / "check"), str(build), str(build.parent)}
    changed = []
    for name in sorted(before.keys() | after.keys()):
        old, new = before.get(name), after.get(name)
        if old == new or any(Path(name).is_relative_to(one) for one in mine):
            continue
        if name in around and new is not None and (old is None or old[1] == new[1]):
            continue
        changed.append(name)
    assert not changed, f"changed outside of {mine}: {changed}"
    for file in case.stale:
        is_mine = any(file.relative_to(root).is_relative_to(one) for one in mine)
        assert file.exists() != is_mine, f"{file} and the builds {mine}"


def check_defines(case: Case) -> None:
    """Each build that has passed has the variables that `-D` has given."""
    for step, folder in FOLDERS.items():
        if case.expected.states.get(step) is State.PASSED:
            cache = read_cache(case.project / "build/check" / folder)
            check_defines_kept(case.options, cache)


def check_same(first: Result, again: Result) -> None:
    """Rule 4: the same command ends in the same way, with the same lines but for times."""
    assert again.status == first.status, f"{first.err}\nagain:\n{again.err}"
    assert _lines(again) == _lines(first), f"{first.err}\nagain:\n{again.err}"


def _lines(result: Result) -> list[str]:
    """Return the lines of the tool that every run has, without the times."""
    return [
        _TIME.sub("after N", line)
        for line in result.err.splitlines()
        if line.startswith(MARK) and not line.startswith(_EMPTIES)
    ]


def check_pasted(case: Case, first: Result) -> None:
    """Rule 5: the command of the last line ends the same way, with only what it names."""
    if first.status == 0:
        assert _AGAIN not in first.last, first.last
        return
    assert _AGAIN in first.last, first.last
    command = first.last.partition(_AGAIN)[2]
    words = shlex.split(command)
    assert words[:2] == ["devflow4qt", "check"], command
    known = {step.value for step in Step}
    named = tuple(Step(word) for word in words[2:] if word in known)
    options = [word for word in words[2:] if word not in known]
    assert sorted(options) == sorted(case.options), f"{command}: {case.options}"
    states = case.expected.states
    if State.FAILED in states.values() and states.get(Step.BUILD) is not State.FAILED:
        failed = {step for step, state in states.items() if state is State.FAILED}
        assert set(named) == failed, f"{command} for {failed}"
    pasted = case.paste(command)
    _check_streams(case, pasted)
    assert pasted.status == first.status, f"{first.err}\npasted:\n{pasted.err}"
    wanted = {step: states[step] for step in closure(named)} if named else dict(states)
    lines = pasted.err.splitlines()[-1 - len(wanted) : -1]
    for (step, state), line in zip(wanted.items(), lines, strict=True):
        assert re.match(rf"{MARK}{step.value} {state.value}\b", line), pasted.err


def check_named_left_out(case: Case) -> None:
    """Rule 7: a step that the whole run has left out does not pass when it is named."""
    if case.names:
        return
    states = case.expected.states
    left = [step for step, state in states.items() if state is State.LEFT_OUT]
    if not left:
        return
    step = left[0]
    result = case.run([*case.options, step.value])
    _check_streams(case, result)
    status = Status.WRONG if step in case.expected.known else Status.FAILED
    assert result.status == status, f"{step.value}: {result.status}: {result.err}"

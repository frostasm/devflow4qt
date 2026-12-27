"""The general rules of a command, for any combination of its options.

No rule needs a result that somebody has written by hand: each one compares runs of the
command with each other, with the folders before and after them, or with the options that
were given. A test prepares a `Case` and gives it to `check_rules()`.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from devflow4qt.cmake import is_not_found, read_cache
from devflow4qt.output import shown
from tests.support import Result, end, snapshot

type Snapshot = Mapping[str, tuple[int, bytes]]
# Returns the lines of an output with which a command starts programs.
type Commands = Callable[[str], list[str]]

DRY: Final = "--dry-run"
VERBOSE: Final = "--verbose"
# Behind it stand only names, also those that look like an option.
END_OF_OPTIONS: Final = "--"
# The statuses of adr-0002.
STATUSES: Final = (0, 1, 2, 3)
WRONG: Final = 2
# A variable of the caller that no output may show; a test gives it to every run.
SECRET_NAME: Final = "DEVFLOW4QT_TEST_SECRET"
SECRET: Final = "token-that-no-output-shows"
# What a developer can have in a build folder before the runs: a file, and a variable of
# CMake. Both have to be there afterwards.
NOTES: Final = "notes-of-the-developer.txt"
OWN_VARIABLE: Final = "DEVFLOW4QT_TEST_OWN"

_MARK: Final = "devflow4qt: "
_NOTICE: Final = f"{_MARK}notice: "
_DETAIL: Final = f"{_MARK}detail: "
_ENDED: Final = re.compile(
    r" ended with status (\d+) after \d+\.\d seconds$", re.MULTILINE
)
_ONLY: Final = "only a real run can find out"
_NO_PROGRAM: Final = f"{_ONLY} which program starts"
# What a dry run cannot know for certain: the notice that says so, and what the line of a
# real run can have more than that of the dry run.
_OPEN: Final = {
    f"{_ONLY} whether the command that builds ends with -- --quiet": re.compile(
        r" -- --quiet$"
    ),
    _NO_PROGRAM: re.compile(r" --target all \S+(?= |$)"),
    f"{_ONLY} the build type, which CTest gets with -C": re.compile(
        r"-C \w+ (?=--output-on-failure |-V )"
    ),
    f"{_ONLY} whether a target is compiled with the sanitizer for undefined behavior; "
    "CTest then gets halt_on_error=1 in UBSAN_OPTIONS": re.compile(
        r"(?:^env |(?<= ))UBSAN_OPTIONS=halt_on_error=1\S* (?=\S+/ctest )"
    ),
}
# What a command adds to the lines of CMake and Ninja when nobody watches.
_QUIET_ENDS: Final = (" --log-level=NOTICE", " -- --quiet")
# What CTest gets with `--verbose`, and in its place without it.
_LOUD_TESTS: Final = " -V "
_SHORT_TESTS: Final = " --output-on-failure "
# The variables of the cache with the folders of the packages of Qt.
_QT_PACKAGE: Final = re.compile(r"QT_DIR|Qt6\w*_DIR")


@dataclass(frozen=True)
class Case:
    """A command with its options, in folders that are ready for it.

    Attributes:
        run: Runs the command with these options, always in the same current folder and
            with the same variables.
        options: The options of the case; the long ones and their values are apart, as in
            `("-j", "4")`, and each `-D` has its value: `-DNAME=VALUE`. Names can stand
            between them and at the end, there also behind `--`.
        root: The folder that holds everything that a run could change, such as the
            project, HOME and a build folder outside of the project.
        cwd: The current folder of the runs.
        project: The folder of the project.
        build: The build folder of the options.
        commands: Returns the lines of an output with which the command starts programs.
        paste: Runs such lines in a shell in the folder of the project, and fails when one
            of them fails.
        wrong: Whether an option has a wrong value.
        refused: Whether a real run finds something that a dry run cannot know, such as a
            name that no test has. It can end with 2 then, although it has configured.
        starts: Whether a real run becomes a program of the project. Its status and its
            last line are then those of the program, and the last command that
            `commands` returns for it is the line with the program.
        stale: Whether the project has changed since the folder was configured, so that
            a dry run names another program than the real run starts. Only the command
            that configures is the same then.
        compares_verbose: Whether a second dry run has `--verbose` added or left out.
        pastes: Whether the printed lines are pasted after a success, and the command
            runs once more.
    """

    run: Callable[[Sequence[str]], Result]
    options: Sequence[str]
    root: Path
    cwd: Path
    project: Path
    build: Path
    commands: Commands
    paste: Callable[[list[str]], None]
    wrong: bool
    refused: bool = False
    starts: bool = False
    stale: bool = False
    compares_verbose: bool = True
    pastes: bool = True


def check_rules(case: Case) -> None:
    """Run a case and check every rule.

    A dry run, a real run and the same real run again follow each other, all with the same
    options. After a success the printed lines are pasted into a shell, and the command
    runs once more. A case can leave this out, and the second dry run.
    """
    own = _of_the_developer(case.build)
    options = _options_of(case.options)
    names = case.options[len(options) :]
    is_verbose = VERBOSE in options
    other = [option for option in options if option != VERBOSE]
    if not is_verbose:
        other.append(VERBOSE)

    before = snapshot(case.root)
    dry = case.run([DRY, *case.options])
    other_dry = case.run([DRY, *other, *names]) if case.compares_verbose else None
    check_unchanged(before, snapshot(case.root))
    first = case.run(case.options)
    after_first = snapshot(case.root)
    again = case.run(case.options)
    after_again = snapshot(case.root)

    check_output(dry, verbose=is_verbose)
    for result in (first, again):
        check_output(result, verbose=is_verbose, starts=case.starts)
    if other_dry:
        check_output(other_dry, verbose=not is_verbose)
    if case.wrong:
        check_wrong(dry, first, again)
        check_unchanged(before, after_first)
        check_unchanged(before, after_again)
        return
    for result in (dry, first, again):
        if result is dry or not (case.refused or case.starts):
            check_not_wrong(result)
        check_project_named(result, case.project, is_here=case.cwd == case.project)
    lines = check_dry_run(
        dry,
        first,
        case.commands,
        refused=case.refused,
        starts=case.starts,
        stale=case.stale,
    )
    if other_dry:
        check_verbose_changes_no_command(dry, other_dry)
    check_no_times(other_dry if other_dry and not is_verbose else dry)
    check_same_end(first, again)
    check_only_build_changed(before, after_first, case.root, case.build)
    check_only_build_changed(before, after_again, case.root, case.build)
    _check_programs(case, options, (first, again), verbose=is_verbose)
    check_nothing_lost(own, _of_the_developer(case.build))
    if first.status != 0 and not case.starts:
        return
    check_defines_kept(options, read_cache(case.build))
    check_named_qt(options, case.cwd, read_cache(case.build))
    if not case.pastes:
        return
    case.paste(lines)
    check_only_build_changed(before, snapshot(case.root), case.root, case.build)
    after_paste = case.run(case.options)
    check_output(after_paste, verbose=is_verbose, starts=case.starts)
    assert end(after_paste) == end(again), f"after the pasted lines: {after_paste.err}"
    check_nothing_lost(own, _of_the_developer(case.build))


def check_output(result: Result, *, verbose: bool, starts: bool = False) -> None:
    """Check what holds for the output of every run.

    Requirements of `cli`: "Exit status", "Errors name the next step", "Standard output"
    and "Details of a run".

    After the start of a program (`starts`) the status, the last line and standard output
    are those of the program, which can show a variable of the caller itself.
    """
    assert "Traceback" not in result.out + result.err, result.err
    shown_by_tool = result.err if starts else result.out + result.err
    assert SECRET not in shown_by_tool, "a variable of the caller is shown"
    lines = result.err.splitlines()
    assert lines, result
    if not starts:
        assert result.status in STATUSES, result
        assert lines[-1].startswith(_MARK), result.err
        assert not lines[-1].startswith((_NOTICE, _DETAIL)), result.err
    own = [line for line in result.out.splitlines() if line.startswith(_MARK)]
    assert not own, f"a line of the tool on standard output: {own}"
    if not verbose:
        assert not any(line.startswith(_DETAIL) for line in lines), result.err


def check_wrong(dry: Result, first: Result, again: Result) -> None:
    """Check the runs with a wrong value: status 2, and each says the same.

    Requirements of `cli`: "Dry run" and "Exit status".
    """
    assert dry.status == WRONG, dry.err
    assert first == dry, f"dry run:\n{dry.err}\nreal run:\n{first.err}"
    assert again == dry, f"dry run:\n{dry.err}\nsecond real run:\n{again.err}"


def check_not_wrong(result: Result) -> None:
    """Check that correct values do not end with 2.

    A requirement that ends with 2 for correct values belongs to what only a real run
    finds: "No such test", "Project without tests" and "Tests of an earlier run" of `test`,
    for which a case is `refused`. No case has another Qt than that of its folder so far.
    """
    assert result.status != WRONG, result.err


def check_dry_run(
    dry: Result,
    real: Result,
    commands: Commands,
    *,
    refused: bool = False,
    starts: bool = False,
    stale: bool = False,
) -> list[str]:
    """Check that a dry run has printed the commands of the real run after it.

    Requirement of `cli`: "Dry run". The real run prints them to standard error, the dry
    run to standard output; after a failure the real run has only the first of them, at
    least one: with correct values every case so far gets to start a program.

    Args:
        dry: The dry run.
        real: The real run after it.
        commands: Returns the lines of an output with which the command starts programs.
        refused: Whether the real run can end with 2 for what the dry run cannot know.
        starts: As in `Case`: the real run has done all commands, whatever its status.
        stale: As in `Case`.

    Returns:
        The commands of the real run; none when both runs end with 2.
    """
    if real.status == WRONG and not (refused or starts):
        assert dry == real, f"dry run:\n{dry.err}\nreal run:\n{real.err}"
        return []
    assert dry.status == 0, dry.err
    foretold = dry.out.splitlines()
    assert commands(dry.out) == foretold, f"not only commands: {dry.out}"
    assert not commands(real.out), f"a command on standard output: {real.out}"
    started = commands(real.err)
    assert started, real.err
    compared = foretold[:1] if stale else foretold
    if not stale:
        # A dry run that cannot know the program has not printed its line.
        unknown = 1 if starts and _NO_PROGRAM in dry.err else 0
        assert len(started) - unknown <= len(foretold), f"{dry.out}\n{real.err}"
        if real.status == 0 or starts:
            assert len(started) - unknown == len(foretold), f"{dry.out}\n{real.err}"
    for line, real_line in zip(compared, started, strict=False):
        assert line in _without_open(real_line, dry.err), f"{dry.out}\n{real.err}"
    return started


def check_verbose_changes_no_command(dry: Result, other: Result) -> None:
    """Check that `--verbose` changes a command only by what makes its output short.

    Requirements of `cli`: "Details of a run", of `build`: "Output of a build", and of
    `test`: "Output of the tests".

    Args:
        dry: A dry run.
        other: The same one with `--verbose` added or left out.
    """
    assert end(other) == end(dry), f"{dry.err}\n{other.err}"
    assert _loud(other.out) == _loud(dry.out), f"{dry.out}\n{other.out}"


def check_no_times(dry: Result) -> None:
    """Check that a dry run invents no status and no duration.

    Scenario of `cli`: "Details of a dry run".
    """
    assert not _ENDED.search(dry.err), dry.err


def check_same_end(first: Result, again: Result) -> None:
    """Check that the same command ends in the same way a second time."""
    assert end(again) == end(first), f"first:\n{first.err}\nagain:\n{again.err}"


def check_unchanged(before: Snapshot, after: Snapshot) -> None:
    """Check that nothing is new, gone or written.

    Requirement of `cli`: "Dry run". For a run with a wrong value the rule is the same.
    """
    names = sorted(
        name
        for name in before.keys() | after.keys()
        if before.get(name) != after.get(name)
    )
    assert not names, f"changed: {names}"


def check_only_build_changed(
    before: Snapshot, after: Snapshot, root: Path, build: Path
) -> None:
    """Check that real runs have changed nothing outside of their build folder.

    The folders around the build folder can be new, and get a new time with it.
    """
    inside = build.relative_to(root)
    around = {str(folder) for folder in inside.parents}
    names = []
    for name in sorted(before.keys() | after.keys()):
        old, new = before.get(name), after.get(name)
        if old == new or Path(name).is_relative_to(inside):
            continue
        if name in around and new is not None and (old is None or old[1] == new[1]):
            continue
        names.append(name)
    assert not names, f"changed outside of {inside}: {names}"


def check_nothing_lost(before: Mapping[str, str], after: Mapping[str, str]) -> None:
    """Check that the runs have kept what a developer had in the build folder.

    Requirements of `build`: "Build" and "Commands that remove a folder".
    """
    assert after == before, f"of the developer before: {before}, after: {after}"


def check_project_named(result: Result, project: Path, *, is_here: bool) -> None:
    """Check that a project elsewhere is named before anything else is done.

    Requirement of `cli`: "Project of a command".
    """
    lines = result.err.splitlines()
    if is_here:
        assert not any(line.startswith(f"{_NOTICE}project: ") for line in lines), (
            result.err
        )
        return
    named = (f"{_NOTICE}project: ", f"{_DETAIL}project ")
    assert lines[0].startswith(named), result.err
    assert shown(project) in lines[0], result.err


def check_jobs(options: Sequence[str], result: Result, commands: Commands) -> None:
    """Check that the printed commands have the number of jobs of the option, or none.

    Requirements of `cli`: "Number of jobs" and "Printed commands". The first command
    configures; each of the others, for building and for testing, has jobs.
    """
    lines = commands(result.err)
    given = _value_of("-j", options)
    if given is None:
        assert not any(" -j " in line for line in lines), result.err
    for line in lines[1:] if given else ():
        assert f" -j {given} " in f"{line} ", result.err


def check_statuses(result: Result, commands: Commands) -> None:
    """Check that `--verbose` tells the status of each program that was printed.

    Requirement of `cli`: "Details of a run". After a program that has failed, nothing
    else is started.
    """
    statuses = [int(status) for status in _ENDED.findall(result.err)]
    assert len(statuses) == len(commands(result.err)), result.err
    assert not any(statuses[:-1]), result.err
    if result.status == 0:
        assert not any(statuses), result.err


def check_defines_kept(options: Sequence[str], cache: Mapping[str, str]) -> None:
    """Check that the build folder has each `-D` of a run that was done.

    Requirement of `build`: "Variables of CMake".
    """
    for option in options:
        if option.startswith("-D"):
            name, _, value = option.removeprefix("-D").partition("=")
            assert cache.get(name.partition(":")[0]) == value, option


def check_named_qt(options: Sequence[str], cwd: Path, cache: Mapping[str, str]) -> None:
    """Check that a run that was done has taken Qt only from `--qt-path`.

    Requirements of `build`: "Qt of a new build folder" and "Qt of an existing build
    folder".
    """
    given = _value_of("--qt-path", options)
    if given is None:
        return
    folder = (cwd / given).resolve()
    taken = [
        value
        for name, value in cache.items()
        if _QT_PACKAGE.fullmatch(name) and not is_not_found(value)
    ]
    assert taken, f"no Qt in the cache although --qt-path {given} was given"
    assert all(Path(value).resolve().is_relative_to(folder) for value in taken), taken


def _of_the_developer(build: Path) -> dict[str, str]:
    """Return what a build folder has of a developer: the file and the variable."""
    found = {}
    if (notes := build / NOTES).is_file():
        found[NOTES] = notes.read_text(encoding="utf-8")
    if value := read_cache(build).get(OWN_VARIABLE):
        found[OWN_VARIABLE] = value
    return found


def _check_programs(
    case: Case, options: Sequence[str], results: Sequence[Result], *, verbose: bool
) -> None:
    """Check the jobs and the statuses of what the tool has started and waited for."""

    def commands(text: str) -> list[str]:
        # The last line of a run that starts is that of the program of the project.
        lines = case.commands(text)
        return lines[:-1] if case.starts else lines

    for result in results:
        check_jobs(options, result, commands)
        if verbose:
            check_statuses(result, commands)


def _options_of(words: Sequence[str]) -> list[str]:
    """Return the words of a case up to `--`, behind which stand only names."""
    end_of_options = (
        words.index(END_OF_OPTIONS) if END_OF_OPTIONS in words else len(words)
    )
    return list(words[:end_of_options])


def _value_of(option: str, options: Sequence[str]) -> str | None:
    """Return the value after an option; None when the option is not given."""
    return options[options.index(option) + 1] if option in options else None


def _without_open(line: str, notices: str) -> set[str]:
    """Return what the line of a real run could be in the dry run before it.

    Args:
        line: The line of the real run.
        notices: What the dry run has said, also about what it cannot know.
    """
    lines = {line}
    for notice, more in _OPEN.items():
        if notice in notices:
            lines |= {more.sub("", one, count=1) for one in lines}
    return lines


def _loud(commands: str) -> list[str]:
    """Return commands without what makes their output short."""
    lines = commands.replace(_SHORT_TESTS, _LOUD_TESTS).splitlines()
    for ending in _QUIET_ENDS:
        lines = [line.removesuffix(ending) for line in lines]
    return lines

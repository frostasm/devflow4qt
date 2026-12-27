"""Which program `devflow4qt run` starts, and what it says when it cannot know that."""

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import cli
from devflow4qt.output import Output
from devflow4qt.programs import Program
from tests.support import (
    ISOLATED,
    Result,
    end,
    fake_qt,
    plain_cmake,
    removes,
    run_as_user,
    write_project,
)

type Tool = Callable[..., Result]

DEV: Final = "build/dev"
# How a message about programs begins, because each build folder has its own.
OF_DEBUG: Final = "devflow4qt: for the build type Debug, "
SWITCH: Final = "an option of the project can switch programs on"
# The source of a program that writes down how it was started.
NOTES: Final = {
    "main.c": """\
#include <stdio.h>
int main(int count, char **arguments)
{
    FILE *file = fopen("started", "a");
    for (int i = 0; i < count; ++i)
        fprintf(file, "%s\\n", arguments[i]);
    return fclose(file);
}
"""
}


# The arguments.


@pytest.fixture
def given(monkeypatch: pytest.MonkeyPatch) -> list[argparse.Namespace]:
    """The arguments with which the command was started; nothing is built."""
    calls: list[argparse.Namespace] = []

    def command(arguments: argparse.Namespace, project: Path, output: Output) -> str:
        calls.append(arguments)
        return "done"

    monkeypatch.setattr(cli, "COMMANDS", {"run": command})
    return calls


@pytest.mark.parametrize(
    ("words", "names", "behind"),
    [
        ([], [], []),
        (["app"], ["app"], []),
        (["--"], [], []),
        (["--", "a"], [], ["a"]),
        (["app", "--", "a"], ["app"], ["a"]),
        (["-j", "2", "app"], ["app"], []),
        (["app", "-j", "2"], ["app"], []),
        (["--verbose", "app", "-j2", "--", "app", "-j3"], ["app"], ["app", "-j3"]),
        (
            ["app", "--", "--help", "", "--", "-x y"],
            ["app"],
            ["--help", "", "--", "-x y"],
        ),
        (
            ["--", "--dry-run", "--no-such-option"],
            [],
            ["--dry-run", "--no-such-option"],
        ),
        (["app", "--", "-host"], ["app"], ["-host"]),
        ([""], [""], []),
        (["run"], ["run"], []),
    ],
)
def test_a_name_and_arguments_of_the_program(
    *,
    words: list[str],
    names: list[str],
    behind: list[str],
    tool: Tool,
    given: list[argparse.Namespace],
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo")
    assert end(tool("run", *words, cwd=project)) == (0, "devflow4qt: done")
    (arguments,) = given
    assert (list(arguments.names), list(arguments.behind)) == (names, behind)
    assert not arguments.dry_run


BEHIND_DASHES: Final = "arguments of the program stand after --, as in devflow4qt run"


@pytest.mark.parametrize(
    ("words", "problem"),
    [
        (["app", "notes.txt"], f"notes.txt ({BEHIND_DASHES} app -- notes.txt)"),
        (["app", "--file"], f"--file ({BEHIND_DASHES} app -- --file)"),
        (["app", "-4"], f"-4 ({BEHIND_DASHES} app -- -4)"),
        (["app", "a", "-x", "b"], f"a -x b ({BEHIND_DASHES} app -- a -x b)"),
        (
            ["app", "-j2", "a b", "--", "c"],
            f"a b ({BEHIND_DASHES} --jobs 2 app -- 'a b' c)",
        ),
        (["-"], f"- ({BEHIND_DASHES} -- -)"),
        # The word can be the value of the option, and not the name of a program.
        (
            ["--file", "notes.txt", "--preset", "release"],
            f"--file notes.txt ({BEHIND_DASHES} --preset release -- --file notes.txt)",
        ),
        # Each word keeps its place, also one that is there twice, the value of an option
        # or the name of the command.
        (
            ["app", "--width", "2", "--height", "2"],
            f"--width 2 --height 2 ({BEHIND_DASHES} app -- --width 2 --height 2)",
        ),
        (["app", "a", "b", "a"], f"a b a ({BEHIND_DASHES} app -- a b a)"),
        (["-j", "2", "app", "2"], f"2 ({BEHIND_DASHES} --jobs 2 app -- 2)"),
        (
            ["--preset", "debug", "app", "debug", "--", "debug"],
            f"debug ({BEHIND_DASHES} --preset debug app -- debug debug)",
        ),
        (["app", "run"], f"run ({BEHIND_DASHES} app -- run)"),
        # Whoever pastes it still wants to change nothing.
        (
            ["--dry-run", "app", "--delete-all"],
            f"--delete-all ({BEHIND_DASHES} --dry-run app -- --delete-all)",
        ),
        (
            ["--dry", "app"],
            f"--dry app (did you mean --dry-run? {BEHIND_DASHES} --dry-run -- --dry app)",
        ),
        (
            ["app", "--verbos", "--dryrun"],
            "--verbos --dryrun (did you mean --verbose? "
            f"{BEHIND_DASHES} --dry-run app -- --verbos --dryrun)",
        ),
        # A message is one line, and so is a command in it.
        (["app", "a\nb"], "'a\\nb' (arguments of the program stand after --)"),
        (
            ["app", "--help-all"],
            f"--help-all (did you mean --help? {BEHIND_DASHES} app -- --help-all)",
        ),
        (
            ["app", "--verbos"],
            f"--verbos (did you mean --verbose? {BEHIND_DASHES} app -- --verbos)",
        ),
        (["app", "-host"], f"-host (did you mean -h? {BEHIND_DASHES} app -- -host)"),
        (["app", "-h=1"], f"-h=1 (did you mean -h? {BEHIND_DASHES} app -- -h=1)"),
    ],
)
def test_what_is_neither_an_option_nor_the_name(
    words: list[str],
    problem: str,
    tool: Tool,
    given: list[argparse.Namespace],
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo")
    result = tool("run", *words, cwd=project)
    assert end(result) == (
        2,
        f"devflow4qt: unrecognized arguments: {problem}; see devflow4qt run --help",
    )
    assert given == []


@pytest.mark.parametrize(
    ("words", "early"),
    [
        (["--zzz", "run", "app"], "--zzz"),
        (["--zzz", "--", "run", "app", "--", "x"], "--zzz"),
        (["--", "run", "--", "notes.txt"], "--"),
        (["-", "run"], "-"),
        (["--a\nb", "run"], "'--a\\nb'"),
    ],
)
def test_nothing_unknown_in_front_of_the_command(
    words: list[str],
    early: str,
    tool: Tool,
    given: list[argparse.Namespace],
    tmp_path: Path,
) -> None:
    """The words behind the command would be taken for something else."""
    project = write_project(tmp_path / "demo")
    assert end(tool(*words, cwd=project)) == (
        2,
        f"devflow4qt: {early} in front of run is no option of devflow4qt; "
        "see devflow4qt --help",
    )
    assert given == []


@pytest.mark.parametrize("word", ["--file", "notes.txt"])
@pytest.mark.scenario("run", "Forgotten dashes")
def test_forgotten_dashes(word: str, alone: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo")
    result = alone("run", "app", word, cwd=project)
    assert (*end(result), result.out) == (
        2,
        f"devflow4qt: unrecognized arguments: {word} ({BEHIND_DASHES} app -- {word}); "
        "see devflow4qt run --help",
        "",
    )
    assert not (project / "build").exists()


@pytest.mark.scenario("run", "Repeated words")
def test_repeated_words(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo")
    words = ("-j", "2", "--dry-run", "app", "--width", "2", "-host", "2")
    result = tool("run", *words, cwd=project)
    line = "devflow4qt run --jobs 2 --dry-run app -- --width 2 -host 2"
    assert (result.status, result.out) == (2, "")
    assert f" stand after --, as in {line}); " in result.last


def test_the_usage(tool: Tool, tmp_path: Path) -> None:
    text = tool("run", "--help", cwd=tmp_path, env={"COLUMNS": "80"}).out
    usage = " ".join(text.partition("\n\n")[0].split())
    assert usage.startswith("usage: devflow4qt run [-h] [--preset NAME] ")
    assert usage.endswith(" [--verbose] [NAME] [-- ARGUMENT ...]")


# The chosen program.


def started(folder: Path) -> list[str]:
    """Return the arguments of the programs that have run in a folder, and forget them."""
    notes = folder / "started"
    words = notes.read_text(encoding="utf-8").splitlines() if notes.exists() else []
    notes.unlink(missing_ok=True)
    return words


@pytest.mark.scenario("run", "Several programs")
def test_several_programs(tool: Tool, programs_home: Path, tmp_path: Path) -> None:
    body = """\
add_executable(a_test main.c)
add_executable(app main.c)
install(TARGETS app)
"""
    project = write_project(tmp_path / "demo", body, languages="C", files=NOTES)
    result = tool("run", "--", "notes.txt", cwd=project)
    line = "devflow4qt run app -- notes.txt"
    assert (*end(result), result.out) == (
        2,
        f"{OF_DEBUG}the project has the programs 'app' and 'a_test'; "
        f"name one of them: {line}",
        "",
    )
    assert not (project / DEV / "app").exists()
    assert started(project) == []
    run_as_user(line, project, programs_home)
    assert started(project) == [f"{DEV}/app", "notes.txt"]


AFTER_DASHES: Final = (
    "and arguments of the program stand after --; start one by its name"
)


@pytest.mark.scenario("run", "Misspelled name")
def test_a_misspelled_name(tool: Tool, programs_home: Path, tmp_path: Path) -> None:
    """At most three similar names, and ten of all: those that are installed first."""
    body = """\
foreach(name IN ITEMS cli gui)
    add_executable(${name} main.c)
endforeach()
install(TARGETS gui)
foreach(number RANGE 100 199)
    add_executable(test_${number} main.c)
endforeach()
"""
    project = write_project(tmp_path / "demo", body, languages="C", files=NOTES)
    tests = ", ".join(f"'test_{number}'" for number in range(100, 108))
    ten = f"'gui', 'cli', {tests} and 92 more"
    line = "devflow4qt run gui"
    for words, said in (
        (
            ["guj"],
            f"no program has the name 'guj' (similar: 'gui'), {AFTER_DASHES}: {line}",
        ),
        (
            ["guj", "-j", "2", "--", "a b", "--"],
            f"no program has the name 'guj' (similar: 'gui'), {AFTER_DASHES}: "
            "devflow4qt run --jobs 2 gui -- 'a b' --",
        ),
        (
            ["test"],
            "no program has the name 'test' "
            f"(similar: 'test_100', 'test_101', 'test_102'), {AFTER_DASHES}: "
            "devflow4qt run test_100",
        ),
        (
            ["notes.txt"],
            f"no program has the name 'notes.txt' (the project has {ten}), "
            f"{AFTER_DASHES}: {line}",
        ),
        # The name of a file or of a target that is no program.
        (
            ["all"],
            f"no program has the name 'all' (the project has {ten}), "
            f"{AFTER_DASHES}: {line}",
        ),
        ([], f"the project has the programs {ten}; name one of them: {line}"),
        # A command of more lines is not offered.
        (["--", "a\nb"], f"the project has the programs {ten}; name one of them"),
    ):
        assert end(tool("run", *words, cwd=project)) == (2, f"{OF_DEBUG}{said}")
    assert not (project / DEV / "gui").exists()
    run_as_user(line, project, programs_home)
    assert started(project) == [f"{DEV}/gui"]


def test_a_wrong_name_in_a_project_with_one_program(tool: Tool, tmp_path: Path) -> None:
    """Whoever forgets the dashes gets no program without the arguments."""
    body = "add_executable(app main.c)\n"
    project = write_project(tmp_path / "demo", body, languages="C", files=NOTES)
    assert end(tool("run", "notes.txt", cwd=project)) == (
        2,
        f"{OF_DEBUG}no program has the name 'notes.txt' (the project has 'app'), "
        f"{AFTER_DASHES}: devflow4qt run app",
    )
    assert started(project) == []


@pytest.mark.scenario("run", "Only a library")
def test_only_a_library(tool: Tool, tmp_path: Path) -> None:
    body = "add_library(parser STATIC parser.c)\n"
    files = {"parser.c": "int parse(void) { return 0; }\n"}
    project = write_project(tmp_path / "demo", body, languages="C", files=files)
    no_program = (
        f"devflow4qt: the project has no program for the build type Debug in {DEV}; "
        f"{SWITCH}"
    )
    assert end(tool("run", cwd=project)) == (2, no_program)
    assert end(tool("run", "parser", cwd=project)) == (
        2,
        f"{no_program}; arguments of the program stand after --",
    )
    assert not (project / DEV / "libparser.a").exists()


TAKEN_FOR_AN_OPTION: Final = (
    "devflow4qt: CMake would take the name '--clean-first' of a program for an option; "
    "rename its target"
)


@pytest.mark.parametrize("words", [[], ["clean-first"]], ids=["no name", "wrong name"])
def test_a_program_with_the_name_of_an_option(
    words: list[str], tool: Tool, tmp_path: Path
) -> None:
    """CMake would clean the folder, and not build the program."""
    body = "add_executable(--clean-first EXCLUDE_FROM_ALL main.c)\n"
    project = write_project(tmp_path / "demo", body, languages="C", files=NOTES)
    result = tool("run", *words, cwd=project)
    assert (*end(result), result.out) == (2, TAKEN_FOR_AN_OPTION, "")
    assert " --build " not in result.err


def test_the_name_of_an_option_among_others(tool: Tool, tmp_path: Path) -> None:
    """It is the first in the list, but not that of the offered command."""
    body = """\
add_executable(--clean-first main.c)
add_executable(app main.c)
install(TARGETS --clean-first)
"""
    project = write_project(tmp_path / "demo", body, languages="C", files=NOTES)
    line = "devflow4qt run app"
    both = "'--clean-first' and 'app'"
    for words, said in (
        ([], f"the project has the programs {both}; name one of them: {line}"),
        (
            ["clean-first"],
            f"no program has the name 'clean-first' (the project has {both}), "
            f"{AFTER_DASHES}: {line}",
        ),
    ):
        assert end(tool("run", *words, cwd=project)) == (2, f"{OF_DEBUG}{said}")


def test_a_folder_without_a_build_type(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Only plain CMake has configured it."""
    body = """\
option(PROGRAMS "" ON)
if(PROGRAMS)
    add_executable(one main.c)
    add_executable(two main.c)
endif()
"""
    project = write_project(tmp_path / "demo", body, languages="C", files=NOTES)
    assert plain_cmake(programs, project, "-G", "Ninja").returncode == 0
    assert end(tool("run", cwd=project)) == (
        2,
        "devflow4qt: the project has the programs 'one' and 'two'; "
        "name one of them: devflow4qt run one",
    )
    assert end(tool("run", "-DPROGRAMS=OFF", cwd=project)) == (
        2,
        f"devflow4qt: the project has no program in {DEV}; {SWITCH}",
    )


# The commands that `build` offers.


@pytest.mark.scenario("run", "Another Qt")
def test_another_qt(tool: Tool, tmp_path: Path) -> None:
    """The folder has to be removed, and with it a file that the program could need."""
    body = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n"
    project = write_project(tmp_path / "demo", body)
    old, new = (fake_qt(tmp_path / f"qt/{n}", n) for n in ("6.8.3", "6.10.1"))
    assert tool("build", "--qt-path", str(old), cwd=project).status == 0
    words = ("--qt-path", str(new), "app", "-j2", "--", f"{DEV}/notes.txt")
    result = tool("run", *words, cwd=project)
    line = result.last.partition(f", {removes()}: ")[2]
    assert (result.status, line) == (
        2,
        f"rm -rf {DEV} && devflow4qt build --qt-path {new} --jobs 2",
    )


def test_another_command_keeps_the_program(
    tool: Tool, home: Path, tmp_path: Path
) -> None:
    body = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n"
    project = write_project(tmp_path / "demo", body)
    qt = fake_qt(home / "Qt/6.8.3/gcc_64", "6.8.3")
    result = tool("run", "app", "--", "a b", cwd=project)
    assert result.status == 3
    line = f"devflow4qt run --qt-path {qt} app -- 'a b'"
    assert line in result.err.splitlines()

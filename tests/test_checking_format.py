"""The step `format` of `check`, with the real formatters."""

import os
import re
import shutil
import subprocess
import tarfile
from collections.abc import Mapping
from itertools import count
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import checking
from devflow4qt.programs import CLANG_FORMAT, GERSEMI, Program
from tests.samples_check import FORMATTED, PLAIN, line_of, told
from tests.samples_format import (
    CMAKE,
    CPP,
    CPP_DONE,
    HEAD,
    NOTHING_CHANGED,
    ONLY_CLANG,
    SETTINGS,
    Tool,
    not_installed,
    refused,
    run_gersemi,
    work_tree,
    write,
)
from tests.support import (
    Result,
    end,
    git,
    git_project,
    notices,
    run_as_user,
    snapshot,
)

BROKEN_CMAKE: Final = "SET( A   1 \n"  # a parenthesis is missing
NOT_INSTALLED: Final = {
    CLANG_FORMAT: not_installed("C and C++", CLANG_FORMAT),
    GERSEMI: not_installed("CMake", GERSEMI),
}
ALL_LEFT_OUT: Final = "the settings leave out every file of the project"
# How the last line of a failure of this step alone begins and ends.
FAILED: Final = "devflow4qt: format failed; no step passed; only format was checked; "
AGAIN: Final = "; to check again: devflow4qt check format"


@pytest.fixture(autouse=True)
def one_second(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let every step take a second, so that its line is known."""
    monkeypatch.setattr(checking, "monotonic", count().__next__)


@pytest.fixture
def versions(programs: Mapping[str, Program]) -> dict[str, str]:
    """The name and the version of each program, as a message has them."""
    return {name: f"{name} {program.version}" for name, program in programs.items()}


def failed(reason: str) -> tuple[int, str]:
    """Return the end of `check format` when the step has failed."""
    return 1, f"{FAILED}format: {reason}{AGAIN}"


def path_with(folder: Path, *names: str) -> str:
    """Return a PATH in which there are only these programs."""
    folder.mkdir()
    for name in names:
        found = shutil.which(os.environ.get("UV", "uv") if name == "uv" else name)
        assert found is not None
        (folder / name).symlink_to(found)
    return str(folder)


# --- The scenarios


@pytest.mark.scenario("check", "One step")
def test_one_step(tool: Tool, versions: Mapping[str, str], tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", FORMATTED)
    before = snapshot(project)
    path = path_with(tmp_path / "bin", "uv", "git")
    result = tool("check", "format", cwd=project, env={"PATH": path})
    assert result == (
        0,
        "",
        told(
            "format begins",
            f"format passed after 1 s: 2 files, {versions[CLANG_FORMAT]} and "
            f"{versions[GERSEMI]}",
            "1 step passed; only format was checked",
        ),
    )
    assert snapshot(project) == before


@pytest.mark.scenario("check", "File that is not formatted")
def test_a_file_that_is_not_formatted(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**FORMATTED, "src/a.cpp": CPP})
    before = work_tree(project)
    result = tool("check", "format", cwd=project)
    reason = "src/a.cpp is not formatted"
    helps = "format it with: devflow4qt format"
    assert result == (
        1,
        "",
        told("format begins", f"format failed after 1 s: {reason}; {helps}")
        + f"{failed(reason)[1]}\n",  # with one command, the one that checks again
    )
    assert work_tree(project) == before


@pytest.mark.scenario("check", "File that cannot be formatted")
def test_a_file_that_cannot_be_formatted(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    project = git_project(
        tmp_path / "demo", {**FORMATTED, "cmake/a.cmake": BROKEN_CMAKE}
    )
    message = run_gersemi(programs, project, "--check", "cmake/a.cmake").stderr.rstrip()
    assert "unbalanced parentheses" in message
    before = work_tree(project)
    result = tool("check", "format", cwd=project)
    assert f"{message}\n" in result.err
    assert line_of(result, "format") == (
        "format failed: cmake/a.cmake cannot be formatted; correct what is reported "
        "above, and format it with: devflow4qt format"
    )
    assert end(result) == failed("cmake/a.cmake cannot be formatted")
    assert work_tree(project) == before


@pytest.mark.scenario("check", "Named step without settings")
def test_a_named_step_without_settings(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**FORMATTED, "src/a.cpp": CPP})
    result = tool("check", "format", "clang-tidy", cwd=project)
    assert result == (
        2,
        "",
        told(
            f"the named step clang-tidy would be left out: no C or C++ source in {project} has "
            "settings for clang-tidy; put a .clang-tidy, such as one with the line "
            "Checks: 'bugprone-*', into this folder"
        ),
    )


@pytest.mark.scenario("check", "Archive without a repository")
def test_an_archive_without_a_repository(tool: Tool, tmp_path: Path) -> None:
    origin = git_project(tmp_path / "origin", {**PLAIN, **ONLY_CLANG, "a.cpp": CPP})
    archive = tmp_path / "demo.tar"
    git(origin, "archive", f"--output={archive}", "HEAD")
    project = tmp_path / "demo"
    with tarfile.open(archive) as packed:
        packed.extractall(project, filter="data")
    assert not any((folder / ".git").exists() for folder in (project, *project.parents))
    result = tool("check", cwd=project)
    assert line_of(result, "format") == (
        f"format was left out: {project} is in no git repository, and only git tells "
        "which files are those of the project"
    )
    last = "devflow4qt: 3 steps passed; format and clang-tidy were left out"
    assert end(result) == (0, last)


@pytest.mark.scenario("check", "Computer without git")
def test_a_computer_without_git(tool: Tool, tool_in_path: Path, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**PLAIN, **ONLY_CLANG})
    compiler = ("gcc", "g++", "as", "ld", "ar", "ranlib")
    path = path_with(tmp_path / "bin", "uv", *compiler)
    assert shutil.which("git", path=path) is None
    # The offered command names the tool only when it is there.
    result = tool("check", cwd=project, env={"PATH": f"{path}:{tool_in_path}"})
    assert end(result) == (
        3,
        "devflow4qt: format could not run; 3 steps passed; clang-tidy was left out; "
        "format: git is not there, and only git tells which files are those of the "
        f"project; install git{AGAIN}",
    )


# --- The files


def test_the_files_that_format_would_change(
    tool: Tool, versions: Mapping[str, str], tmp_path: Path
) -> None:
    """The same names as those of `format`, from the folder where the user is."""
    files = {
        **SETTINGS,
        "CMakeLists.txt": HEAD + CMAKE,
        "src/a.cpp": CPP,
        "src/b.cpp": CPP_DONE,
        "lib/c.cpp": CPP,
        "third_party/d.cpp": CPP,
        "third_party/.clang-format": "DisableFormat: true\n",
        "notes.txt": CPP,
    }
    project = git_project(tmp_path / "demo", files)
    (project / "src/new.h").write_text(CPP, encoding="utf-8")
    dry = tool("format", "--dry-run", cwd=project / "src")
    names = ["../CMakeLists.txt", "../lib/c.cpp", "a.cpp", "new.h"]
    assert dry.out.splitlines() == names
    result = tool("check", "format", cwd=project / "src")
    assert line_of(result, "format") == (
        "format failed: ../CMakeLists.txt, ../lib/c.cpp, a.cpp and new.h are not "
        "formatted; format them with: devflow4qt format"
    )
    assert end(result) == failed("4 files are not formatted")
    left_out = (
        "left out: ../third_party/d.cpp: its .clang-format has DisableFormat: true"
    )
    assert left_out in notices(dry.err)
    assert left_out in notices(result.err)


@pytest.mark.parametrize(
    ("number", "names"),
    [
        (8, "a.cpp, b.cpp, c.cpp, d.cpp, e.cpp, f.cpp, g.cpp and h.cpp"),
        (9, "a.cpp, b.cpp, c.cpp, d.cpp, e.cpp, f.cpp, g.cpp, h.cpp and 1 more"),
    ],
)
def test_at_most_ten_names(number: int, names: str, tool: Tool, tmp_path: Path) -> None:
    """Those that somebody has to correct first come first."""
    changed = {f"{letter}.cpp": CPP for letter in "abcdefghi"[:number]}
    broken = dict.fromkeys(("x.cmake", "y.cmake"), BROKEN_CMAKE)
    project = git_project(tmp_path / "demo", {**FORMATTED, **changed, **broken})
    result = tool("check", "format", cwd=project)
    assert line_of(result, "format") == (
        f"format failed: x.cmake, y.cmake, {names} are not formatted; 2 of them cannot "
        "be, correct what is reported above; format the others with: devflow4qt format"
    )
    assert end(result) == failed(
        f"{number + 2} files are not formatted, and 2 of them cannot be"
    )


def test_the_command_that_formats(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    """It names the project as the user has done it, and helps when it is pasted."""
    git_project(tmp_path / "a demo", {**FORMATTED, "src/a.cpp": CPP})
    arguments = ("check", "--project", "a demo", "--jobs", "2", "--verbose", "format")
    result = tool(*arguments, cwd=tmp_path)
    line = "devflow4qt format --project 'a demo' --verbose"
    assert line_of(result, "format") == (
        f"format failed: a demo/src/a.cpp is not formatted; format it with: {line}"
    )
    assert end(result) == (
        1,
        f"{FAILED}format: a demo/src/a.cpp is not formatted; to check again: "
        "devflow4qt check --project 'a demo' --jobs 2 --verbose format",
    )
    run_as_user(line, tmp_path, programs_home)
    assert tool(*arguments, cwd=tmp_path).status == 0


def test_a_command_that_does_not_fit_into_a_line(tool: Tool, tmp_path: Path) -> None:
    git_project(tmp_path / "a\nb", {**FORMATTED, "src/a.cpp": CPP})
    result = tool("check", "--project", "a\nb", "format", cwd=tmp_path)
    reason = "'a\\nb/src/a.cpp' is not formatted"
    assert line_of(result, "format") == f"format failed: {reason}; format it"
    assert end(result) == (1, f"{FAILED}format: {reason}")


# --- Settings


def test_a_project_without_settings(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {"src/a.cpp": CPP})
    result = tool("check", cwd=project)
    assert line_of(result, "format") == (
        "format was left out: no C or C++ file has a .clang-format, and no CMake file a "
        ".gersemirc, in its folder or above it in the repository"
    )
    helps = tool("format", cwd=project).last.removeprefix("devflow4qt: ")
    assert "put a .clang-format for C and C++, " in helps
    named = tool("check", "format", cwd=project)
    assert named == (2, "", told(f"the named step format would be left out: {helps}"))


def test_wrong_settings(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    files = {**FORMATTED, "src/.clang-format": "BasedOnStile: LLVM\n"}
    project = git_project(tmp_path / "demo", files)
    result = tool("check", "format", cwd=project)
    settings = project / "src/.clang-format"
    assert end(result) == (2, refused(settings, programs[CLANG_FORMAT]))
    assert "format begins" not in result.err


def test_settings_that_leave_out_everything(tool: Tool, tmp_path: Path) -> None:
    files = {".clang-format": "DisableFormat: true\n", "a.cpp": CPP}
    project = git_project(tmp_path / "demo", files)
    left_out = "left out: a.cpp: its .clang-format has DisableFormat: true"
    result = tool("check", cwd=project)
    assert f"devflow4qt: format was left out: {ALL_LEFT_OUT}" in result.err
    assert left_out in notices(result.err)
    named = tool("check", "format", cwd=project)
    assert end(named) == (
        2,
        f"devflow4qt: the named step format would be left out: {ALL_LEFT_OUT}",
    )
    assert left_out in notices(named.err)


def test_nothing_is_left_and_only_formatting_shows_it(
    tool: Tool, tmp_path: Path
) -> None:
    """Nobody has looked at a file, so the step has not passed."""
    files = {**ONLY_CLANG, ".clang-format-ignore": "*.cpp\n", "a.cpp": CPP}
    project = git_project(tmp_path / "demo", files)
    result = tool("check", cwd=project)
    assert f"devflow4qt: format was left out: {ALL_LEFT_OUT}" in result.err
    named = tool("check", "format", cwd=project)
    assert end(named) == failed(ALL_LEFT_OUT)
    assert f"devflow4qt: format failed after 1 s: {ALL_LEFT_OUT}" in named.err


def test_the_version_of_the_project(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    """As in `format`: a version that cannot be known ends the run with 2."""
    dev = '[dependency-groups]\ndev = ["clang-format==18.1.8"]\n'
    head = '[project]\nname = "demo"\nversion = "1"\nrequires-python = ">=3.12"\n'
    files = {**FORMATTED, "pyproject.toml": head + dev, "uv.lock": "version = 1\n"}
    project = git_project(tmp_path / "demo", files)
    expected = tool("format", cwd=project)
    assert expected.status == 2
    assert tool("check", "format", cwd=project).last == expected.last


# --- git


def test_without_git_and_without_settings(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {"src/a.cpp": CPP})
    path = path_with(tmp_path / "bin", "uv")
    result = tool("check", cwd=project, env={"PATH": path})
    reasons = {
        "format": f"{project} has no .clang-format and no .gersemirc",
        "clang-tidy": f"{project} has no .clang-tidy",
    }
    for step, reason in reasons.items():
        assert line_of(result, step) == f"{step} was left out: {reason}"
        assert tool("check", step, cwd=project, env={"PATH": path}).last == (
            f"devflow4qt: the named step {step} would be left out: {reason}; put one into this "
            "folder, and install git"
        )


REFUSES: Final = {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}


def refusal_of_git(project: Path) -> str:
    """Return what git says about a repository of somebody else."""
    text = subprocess.run(
        ["git", "ls-files"],
        cwd=project,
        env={**os.environ, **REFUSES},
        capture_output=True,
        text=True,
        check=False,
    ).stderr
    assert "detected dubious ownership" in text
    return text


def below_the_question(result: Result) -> str:
    """Return the standard error of a run that begins with a question to git."""
    question, _, rest = result.err.partition("\n")
    assert re.fullmatch(r"env .* \S*git .*ls-files .*", question)
    return rest


def test_git_refuses_the_repository(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    """Its message comes once, and nobody is told to name files."""
    project = git_project(
        tmp_path / "demo", {**FORMATTED, ".clang-tidy": "Checks: '*'"}
    )
    message = refusal_of_git(project)
    text = f"git cannot read the repository of {project}; see its message above"
    result = tool("check", "format", cwd=project, env=REFUSES)
    assert (result.status, result.out) == (1, "")
    last = f"format failed; no step passed; format: {text}{AGAIN}"
    assert below_the_question(result) == (
        f"{message}{told(f'format failed: {text}', last)}"
    )
    result = tool("check", "format", "clang-tidy", cwd=project, env=REFUSES)
    build, *_ = [line for line in result.err.splitlines() if " build passed " in line]
    lines = (f"format failed: {text}", build.removeprefix("devflow4qt: "))
    begin, _, rest = below_the_question(result).partition("env ")
    assert begin == f"{message}{told(lines[0], 'build begins')}"
    assert rest.endswith(
        told(
            *lines,
            f"clang-tidy failed: {text}",
            "format and clang-tidy failed; 1 step passed; only build was checked; "
            "to check again: devflow4qt check format clang-tidy",
        )
    )
    # Now there is a folder to empty, about which git has to answer too.
    result = tool("check", cwd=project, env=REFUSES)
    folder = project / "build/check/strict-gcc"
    last = (
        f"git does not say whether it knows a file in {folder}; see its message above"
    )
    assert (result.status, below_the_question(result)) == (1, f"{message}{told(last)}")


def test_a_build_needs_no_answer_of_git(tool: Tool, tmp_path: Path) -> None:
    """So nobody hears that git refuses, as long as there is no folder to empty."""
    project = git_project(tmp_path / "demo", FORMATTED)
    result = tool("check", "build", cwd=project, env=REFUSES)
    assert (result.status, result.err.partition("\n")[0]) == (
        0,
        "devflow4qt: build begins",
    )


# --- The rest


def test_the_temporary_folder_does_not_stay(
    tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project = git_project(tmp_path / "demo", {**FORMATTED, "src/a.cpp": CPP})
    place = tmp_path / "temporary"
    place.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr("tempfile.tempdir", str(place))
        assert tool("check", "format", cwd=project).status == 1
        write(project, {".clang-format": "BasedOnStile: LLVM\n"})
        assert tool("check", "format", cwd=project).status == 2
    assert list(place.iterdir()) == []


@pytest.mark.parametrize("arguments", [("format",), ()], ids=["named", "all"])
def test_a_dry_run(arguments: tuple[str, ...], tool: Tool, tmp_path: Path) -> None:
    """It looks at no file, so it does not say that one is not formatted."""
    project = git_project(tmp_path / "demo", {**FORMATTED, "src/a.cpp": CPP})
    before = snapshot(project)
    result = tool("check", "--dry-run", *arguments, cwd=project)
    assert result.status == 0
    assert result.out == "" or not arguments  # the builds have commands
    assert result.err.splitlines()[:2] == [
        "devflow4qt: notice: only a real run can find out whether the files are "
        "formatted",
        "devflow4qt: format would run",
    ]
    assert "src/a.cpp" not in result.err
    assert result.last.endswith(NOTHING_CHANGED)
    assert snapshot(project) == before


def test_a_dry_run_without_the_formatters(tool: Tool, tmp_path: Path) -> None:
    """It prints how a real run installs them, and installs nothing."""
    project = git_project(tmp_path / "demo", {**FORMATTED, "src/a.cpp": CPP})
    before = snapshot(project)
    data = tmp_path / "data"
    env = {"XDG_DATA_HOME": str(data)}
    result = tool("check", "format", "--dry-run", cwd=project, env=env)
    lines = result.out.splitlines()
    assert len(lines) == 2
    assert all(line.startswith("mkdir -p ") for line in lines)
    assert notices(result.err) == [
        *NOT_INSTALLED.values(),
        "only a real run can find out whether the files are formatted",
    ]
    last = f"devflow4qt: format would run; {NOTHING_CHANGED}"
    assert end(result) == (0, last)
    assert not data.exists()
    assert snapshot(project) == before

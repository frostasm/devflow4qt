"""`check` as a whole: all of its steps together, its dry run, and what its help says."""

import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.check_result import Step
from devflow4qt.cmake import read_cache
from tests.samples_check import (
    MAIN,
    PLAIN,
    TIDY_SETTINGS,
    WHOLE,
    line_of,
    run_in,
    told,
)
from tests.samples_format import NOTHING_CHANGED, ONLY_CLANG, SETTINGS, Tool
from tests.support import (
    ISOLATED,
    contents,
    end,
    fake_qt,
    git_project,
    snapshot,
    write_project,
)

NAMES: Final = tuple(step.value for step in Step)
STRICT: Final = "build/check/strict-gcc"
ASAN: Final = "build/check/asan"
DRY: Final = "--dry-run"
AGAIN: Final = "; to check again: "


def steps_that(ended: str, text: str) -> list[str]:
    """Return the names of the steps whose lines at the end have these words."""
    lines = text.splitlines()[-1 - len(NAMES) : -1]
    found = [re.match(rf"devflow4qt: (\S+) {ended}\b", line) for line in lines]
    return [match[1] for match in found if match]


def git_status(project: Path) -> str:
    command = ["git", "status", "--porcelain", "--ignored"]
    return subprocess.run(
        command, cwd=project, capture_output=True, text=True, check=True
    ).stdout


# --- All steps together


@pytest.mark.scenario("check", "All steps")
def test_all_steps(tool: Tool, tmp_path: Path) -> None:
    """Before it the dry run has the same commands, and changes nothing."""
    project = git_project(tmp_path / "demo", WHOLE)
    before = snapshot(project)
    dry = tool("check", DRY, cwd=project)
    assert snapshot(project) == before
    assert end(dry) == (
        0,
        "devflow4qt: format, build, test, asan and clang-tidy would run; "
        f"{NOTHING_CHANGED}",
    )
    assert git_status(project) == ""
    result = tool("check", cwd=project)
    assert end(result) == (0, "devflow4qt: 5 steps passed"), result.err
    assert steps_that("passed", result.err) == list(NAMES)
    assert git_status(project) == "!! build/\n"
    commands = [line for line in result.err.splitlines() if line.startswith("env ")]
    assert len(commands) == 6
    assert dry.out.splitlines() == commands


@pytest.mark.scenario("check", "Project without settings")
def test_a_project_without_settings(tool: Tool, tmp_path: Path) -> None:
    result = tool("check", cwd=git_project(tmp_path / "demo", PLAIN))
    assert end(result) == (
        0,
        "devflow4qt: 3 steps passed; format and clang-tidy were left out",
    )
    assert steps_that("passed", result.err) == ["build", "test", "asan"]


@pytest.mark.scenario("check", "Two failures")
def test_two_failures(tool: Tool, tmp_path: Path) -> None:
    """The steps between them and behind them run too."""
    # Not as clang-format leaves it, and a test that fails only without the assertions.
    source = "int  main() {\n#ifdef NDEBUG\n  return 1;\n#endif\n}\n"
    project = git_project(tmp_path / "demo", {**WHOLE, "main.cpp": source})
    result = tool("check", cwd=project)
    assert end(result) == (
        1,
        "devflow4qt: format and test failed; 3 steps passed; to check again: devflow4qt "
        "check format test",
    )
    assert steps_that("failed", result.err) == ["format", "test"]
    assert steps_that("passed", result.err) == ["build", "asan", "clang-tidy"]


@pytest.mark.scenario("check", "Last line of a success")
def test_the_last_line_of_a_success(tool: Tool, tmp_path: Path) -> None:
    result = tool("check", cwd=git_project(tmp_path / "demo", {**PLAIN, **SETTINGS}))
    last = "devflow4qt: 4 steps passed; clang-tidy was left out"
    assert end(result) == (0, last)


@pytest.mark.scenario("check", "After a failed build")
def test_after_a_failed_build(
    tool: Tool, programs_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    qt = fake_qt(tmp_path / "qt/6.8.3", "6.8.3")
    system = fake_qt(tmp_path / "qt/6.4.2", "6.4.2")
    monkeypatch.setenv("CMAKE_PREFIX_PATH", str(system))
    body = f"{ISOLATED}find_package(Qt6 REQUIRED)\nadd_executable(app main.cpp)\n"
    project = write_project(
        tmp_path / "demo", body, languages="CXX", files={"main.cpp": "int main() {\n"}
    )
    result = tool("check", "--qt-path", str(qt), cwd=project)
    assert result.status == 1
    assert line_of(result, "test") == "test did not run: build failed"
    (project / "main.cpp").write_text(MAIN, encoding="utf-8")
    line = result.last.partition(AGAIN)[2]
    assert line == f"devflow4qt check --qt-path {qt}"
    again = run_in(project, line, {"XDG_DATA_HOME": str(programs_home)})
    assert again.status == 0, again.err
    assert line_of(again, "build").startswith("build passed: ")
    assert read_cache(project / STRICT)["Qt6_DIR"].startswith(f"{qt}/")
    assert steps_that("was left out", again.err) == [
        "format",
        "test",
        "asan",
        "clang-tidy",
    ]


# --- The dry run


@pytest.mark.parametrize("files", [WHOLE, {**PLAIN, **ONLY_CLANG}], ids=["all", "one"])
@pytest.mark.scenario("check", "Preview")
def test_a_preview_without_the_programs(
    files: Mapping[str, str], tool: Tool, tmp_path: Path
) -> None:
    """With an earlier run, whose folders would be emptied."""
    project = git_project(tmp_path / "demo", files)
    assert tool("check", "build", cwd=project).status == 0
    before = snapshot(project)
    data = tmp_path / "data"
    dry = tool("check", DRY, cwd=project, env={"XDG_DATA_HOME": str(data)})
    assert dry.status == 0, dry.err
    assert snapshot(project) == before
    assert not data.exists()
    has_tidy = TIDY_SETTINGS in files
    run = NAMES if has_tidy else NAMES[:-1]
    left_out = "" if has_tidy else "clang-tidy would be left out; "
    last = f"{', '.join(run[:-1])} and {run[-1]} would run; {left_out}{NOTHING_CHANGED}"
    assert dry.last == f"devflow4qt: {last}"
    for name in run:
        assert f"devflow4qt: {name} would run" in dry.err
    if not has_tidy:  # the output has to say what switches it on
        assert "has a .clang-tidy" in line_of(dry, "clang-tidy")
    programs = ["clang-format", "gersemi", "cmake", "ninja", "clang-tidy"]
    wanted = programs if has_tidy else ["clang-format", "cmake", "ninja"]
    lines = dry.out.splitlines()
    assert re.findall(r" (\S+)==\S+ (?:pyyaml==\S+ )?&& mv ", dry.out) == wanted
    # In the order of the real run: the programs, the folders, then each build.
    kinds = [
        re.sub(r"^.*? (pip install|-B \S+|--build \S+|--test-dir \S+) .*", r"\1", line)
        for line in lines
    ]
    strict = project / STRICT
    assert kinds == [
        *["pip install"] * len(wanted),
        f"find {strict} -xdev -mindepth 1 '!' -path {strict}/devflow4qt-info.txt "
        "-delete",
        *(
            f"{option} {folder}"
            for folder in (STRICT, ASAN)
            for option in ("-B", "--build", "--test-dir")
        ),
    ]


@pytest.mark.scenario("check", "Preview with files of somebody else")
def test_a_preview_with_files_of_somebody_else(tool: Tool, tmp_path: Path) -> None:
    """Nor does it offer to empty the folder that is its own."""
    project = git_project(tmp_path / "demo", WHOLE)
    assert tool("check", "build", cwd=project).status == 0
    (project / ASAN).mkdir()
    (project / ASAN / "notes.txt").write_text("mine\n", encoding="utf-8")
    before = contents(project)
    dry = tool("check", DRY, cwd=project)
    assert dry == (
        2,
        "",
        told(
            f"{project / ASAN} is not empty, and no devflow4qt-info.txt in it says that a "
            "check has made it; look into it, and move it away or remove it"
        ),
    )
    assert contents(project) == before


# --- The help

# What nobody corrects: it is not formatted, has a warning, and clang-tidy finds something.
OF_OTHERS: Final = "int  *{}() {{ int unused; return 0; }}\n"


@pytest.mark.scenario("check", "Warnings of a library")
def test_the_warnings_of_a_library(tool: Tool, tmp_path: Path) -> None:
    """What the help says goes into the project word by word, and the library stays."""
    text = tool("check", "--help", cwd=tmp_path).out
    code = re.findall(r"^  (\w+\(.*\))$", text, re.MULTILINE)
    folder = code[1].removeprefix("add_subdirectory(").split()[0]
    settings = dict(re.findall(r"^  (\S+/\.\S+) +with (\S.*)$", text, re.MULTILINE))
    above = Path(folder).parent
    names = (".clang-tidy", ".clang-format", ".gersemirc")
    assert {str(above / name) for name in names} == settings.keys()
    link = "target_link_libraries(app PRIVATE others)\n"
    lists = "\n".join((PLAIN["CMakeLists.txt"], *code, link))
    library = {
        f"{folder}/CMakeLists.txt": "add_library(others STATIC  others.cpp)\n"
        "target_include_directories(others PUBLIC .)\n",
        f"{folder}/others.cpp": OF_OTHERS.format("others"),
        f"{folder}/others.h": f"inline {OF_OTHERS.format('head')}",
    }
    main = '#include "others.h"\n\nint main() { return head() ? 1 : 0; }\n'
    files = {**WHOLE, "CMakeLists.txt": lists, "main.cpp": main, **library}
    only_code = git_project(tmp_path / "only code", files)
    assert tool("check", "build", cwd=only_code).status == 0
    files |= {name: f"{line}\n" for name, line in settings.items()}
    result = tool("check", cwd=git_project(tmp_path / "all", files))
    assert end(result) == (0, "devflow4qt: 5 steps passed"), result.err
    assert "; warnings are no errors in others" in line_of(result, "build")
    # Without the code the warning is an error, and without the settings the others fail.
    lists = f"{PLAIN['CMakeLists.txt']}\n{code[1]}\n{link}"
    files = {**WHOLE, "CMakeLists.txt": lists, "main.cpp": main, **library}
    result = tool("check", cwd=git_project(tmp_path / "nothing", files))
    assert steps_that("failed", result.err) == ["format", "build"]

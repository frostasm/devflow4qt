"""Which files `format` takes, their settings and what it leaves out, as a user sees it."""

import os
import shlex
import shutil
import subprocess
import tarfile
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.output import shown
from devflow4qt.programs import CLANG_FORMAT, GERSEMI, Program
from tests.processes import LIMIT_S
from tests.samples_format import (
    CLANG_SETTINGS,
    CMAKE,
    CMAKE_DONE,
    CPP,
    CPP_DONE,
    HEAD,
    LISTS,
    LISTS_DONE,
    NO_PROJECT,
    OTHER_KIND,
    SETTINGS,
    Start,
    Tool,
    clang_formatted,
    formatted,
    read,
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
    plain_cmake,
    snapshot,
)

NOTHING_LEFT: Final = (
    "devflow4qt: there is nothing to format; what was named is left out"
)
# Why something is left out, as a user reads it.
OUTSIDE: Final = "outside of the project"
REMOVED: Final = "known to git, but not on the disk"
NO_FILE_IN_FOLDER: Final = (
    "it has no C, C++ or CMake file, or git ignores it; see .gitignore"
)
GENERATED: Final = (
    "not tracked by git, and below a folder with a CMakeCache.txt; name the build "
    "folder in .gitignore, or add the files to git"
)


def git_says(folder: Path, *arguments: str) -> bytes:
    """Return what git answers; the fixture `home` keeps the settings of the user away."""
    return subprocess.run(
        ["git", *arguments], cwd=folder, capture_output=True, check=True
    ).stdout


def left_out(result: Result) -> list[str]:
    """Return the notices about what is left out, whatever their order is."""
    return sorted(text for text in notices(result.err) if text.startswith("left out: "))


def without_settings(project: Path) -> str:
    return (
        f"devflow4qt: no file in {project} has settings for its formatter; put a "
        ".clang-format for C and C++, such as one with the line BasedOnStyle: LLVM, or a "
        ".gersemirc, which can be empty, for CMake into this folder"
    )


@pytest.mark.usefixtures("home")
def test_the_samples_of_these_tests(
    programs: Mapping[str, Program], tmp_path: Path
) -> None:
    """The formatters change each sample into what the tests expect, and only that."""
    write(tmp_path, {**SETTINGS, "a.cpp": CPP, "done.cpp": CPP_DONE})
    assert clang_formatted(programs, tmp_path / "a.cpp") == CPP_DONE.encode()
    assert clang_formatted(programs, tmp_path / "done.cpp") == CPP_DONE.encode()
    for text, done in ((CMAKE, CMAKE_DONE), (LISTS, LISTS_DONE), (HEAD, HEAD)):
        run = run_gersemi(programs, tmp_path, "-", text=text)
        assert (run.returncode, run.stdout, run.stderr) == (0, done, "")


# --- Files of the project


@pytest.mark.scenario("format", "New and generated files")
def test_new_and_generated_files(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**SETTINGS, ".gitignore": "build/\n"})
    write(project, {"src/new.cpp": CPP, "build/moc_main.cpp": CPP})
    status = git_says(
        project, "status", "--porcelain", "--untracked-files=all", "--ignored"
    )
    assert status == b"?? src/new.cpp\n!! build/moc_main.cpp\n"
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 2), "src/new.cpp\n")
    assert read(project, "src/new.cpp", "build/moc_main.cpp") == {
        "src/new.cpp": CPP_DONE,
        "build/moc_main.cpp": CPP,
    }


@pytest.mark.scenario("format", "Build folder that git does not ignore")
def test_a_build_folder_that_git_does_not_ignore(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    project = git_project(tmp_path / "demo", {**SETTINGS, "src/a.cpp": CPP})
    assert plain_cmake(programs, project).returncode == 0
    # More than ten, so that their number stands for their names.
    write(
        project / "build/dev", {f"generated/{number}.cpp": CPP for number in range(11)}
    )
    untracked = git_says(
        project, "ls-files", "-z", "--others", "--exclude-standard", "--", "build/dev"
    ).split(b"\0")
    by_name = [name for name in untracked if name.endswith((b".cpp", b".cmake"))]
    assert (project / "build/dev/CMakeCache.txt").is_file()
    assert len(by_name) > 11  # CMake has made files of its own that count by name
    before = snapshot(project / "build")
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 2), "src/a.cpp\n")
    assert snapshot(project / "build") == before
    assert left_out(result) == [f"left out: {len(by_name)} files: {GENERATED}"]
    assert read(project, "src/a.cpp") == {"src/a.cpp": CPP_DONE}


@pytest.mark.scenario("format", "Data of the tool in the project")
def test_data_of_the_tool_in_the_project(alone: Tool, tmp_path: Path) -> None:
    """It needs a real installation, which makes this folder."""
    project = git_project(tmp_path / "demo", {**SETTINGS, "CMakeLists.txt": LISTS})
    data = project / ".cache"
    env = {"XDG_DATA_HOME": str(data)}
    result = alone("format", cwd=project, env=env)
    assert (*end(result), result.out) == (0, formatted(1, 1), "CMakeLists.txt\n")
    # Such as a module of the CMake that a build has installed there.
    module = "devflow4qt/programs/cmake-4/Modules/FindQt.cmake"
    write(data, {module: CMAKE})
    result = alone("format", cwd=project, env=env)
    last = "devflow4qt: 1 file is formatted already"
    assert (*end(result), result.out) == (0, last, "")
    assert notices(result.err) == []
    # Pasted lines, or a cache of an older version, have no ignore file there.
    (data / "devflow4qt/programs/.gitignore").unlink()
    assert module in git_says(project, "ls-files", "--others", ".cache").decode()
    result = alone("format", cwd=project, env=env)
    assert (*end(result), result.out, notices(result.err)) == (0, last, "", [])
    assert read(data, module) == {module: CMAKE}


@pytest.mark.scenario("format", "Submodule")
def test_a_submodule(tool: Tool, tmp_path: Path) -> None:
    library = git_project(tmp_path / "library", {"lib.cpp": CPP, "a.cmake": CMAKE})
    project = git_project(tmp_path / "demo", {**SETTINGS, "src/a.cpp": CPP})
    allow = ("-c", "protocol.file.allow=always")
    git(project, *allow, "submodule", "--quiet", "add", str(library), "vendor/lib")
    git(project, "commit", "--quiet", "--message", "submodule")
    # The mode of a submodule in the index.
    assert git_says(project, "ls-files", "--stage", "vendor/lib").startswith(b"160000 ")
    before = work_tree(project / "vendor")
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 2), "src/a.cpp\n")
    assert work_tree(project / "vendor") == before


@pytest.mark.scenario("format", "Unusual names")
def test_unusual_names(start: Start, tmp_path: Path) -> None:
    """A process of its own, so that the bytes of standard output are seen."""
    cpp = ("a b.cpp", "a\nb.cpp", "-a.cpp", "a[1].cpp", os.fsdecode(b"\xff.cpp"))
    not_utf_8 = os.fsdecode(b"\xfe.cmake")
    cmake = ("b c.cmake", "b\nc.cmake", "-b.cmake", "c[1].cmake", not_utf_8)
    files = {**dict.fromkeys(cpp, CPP), **dict.fromkeys(cmake, CMAKE)}
    names = list(files)
    # Some that git tracks, and some that it would add.
    project = git_project(
        tmp_path / "demo", {**SETTINGS, **{name: files[name] for name in names[::2]}}
    )
    write(project, {name: files[name] for name in names[1::2]})
    listed = git_says(project, "ls-files", "-z", "--cached", "--others").split(b"\0")
    assert {os.fsencode(name) for name in names} <= set(listed)
    pipe = subprocess.PIPE
    process = start("format", cwd=project, stdout=pipe, stderr=pipe)
    out, err = process.communicate(timeout=LIMIT_S)
    assert process.returncode == 0, err.decode(errors="replace")
    in_order = sorted(names, key=os.fsencode)
    assert out == "".join(f"{shown(name)}\n" for name in in_order).encode()
    # Ten of these, and the `CMakeLists.txt` of the project.
    assert err.splitlines()[-1] == formatted(10, 11).encode()
    assert read(project, *names) == {
        name: CPP_DONE if name in cpp else CMAKE_DONE for name in names
    }


@pytest.mark.scenario("format", "Hook in a worktree")
def test_a_hook_in_a_linked_worktree(
    home: Path,
    programs_home: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    files = {
        "CMakeLists.txt": NO_PROJECT,
        "app/CMakeLists.txt": LISTS,
        "app/src/a.cpp": CPP,
        "lib/b.cpp": CPP,
        "tool.cmake": CMAKE,
    }
    repository = git_project(tmp_path / "all", {**SETTINGS, **files})
    worktree = tmp_path / "worktree"
    git(repository, "worktree", "add", "--quiet", str(worktree))
    told = {name: tmp_path / name for name in ("variables", "out", "err", "status")}
    quoted = {name: shlex.quote(str(path)) for name, path in told.items()}
    hook = repository / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(
        "#!/bin/sh\n"
        f"env | grep '^GIT_' >{quoted['variables']}\n"
        f"devflow4qt format --project app >{quoted['out']} 2>{quoted['err']}\n"
        f"echo $? >{quoted['status']}\n",
        encoding="utf-8",
    )
    hook.chmod(0o755)
    monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))
    before = work_tree(repository)
    git(worktree, "commit", "--quiet", "--allow-empty", "--message", "with the hook")
    said = {name: path.read_text(encoding="utf-8") for name, path in told.items()}
    folder = repository / ".git/worktrees/worktree"
    assert f"GIT_DIR={folder}" in said["variables"].splitlines()
    assert said["status"] == "0\n", said["err"]
    assert said["out"] == "app/CMakeLists.txt\napp/src/a.cpp\n"
    assert said["err"].splitlines()[-1] == formatted(2, 2)
    assert read(worktree, *files) == {
        **files,
        "app/CMakeLists.txt": LISTS_DONE,
        "app/src/a.cpp": CPP_DONE,
    }
    assert work_tree(repository) == before


@pytest.mark.scenario("format", "Removed file")
def test_a_removed_file(tool: Tool, tmp_path: Path) -> None:
    files = {**SETTINGS, "src/a.cpp": CPP, "src/gone.cpp": CPP}
    project = git_project(tmp_path / "demo", files)
    (project / "src/gone.cpp").unlink()
    assert git_says(project, "ls-files", "--deleted") == b"src/gone.cpp\n"
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 2), "src/a.cpp\n")
    assert read(project, "src/a.cpp") == {"src/a.cpp": CPP_DONE}
    assert not (project / "src/gone.cpp").exists()


# --- Named files and folders, wrong paths, without a list of git


@pytest.mark.scenario("format", "Files of a commit")
def test_the_files_of_a_commit(tool: Tool, tmp_path: Path) -> None:
    files = {"CMakeLists.txt": LISTS, "src/a.cpp": CPP, "src/b.cpp": CPP}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    result = tool("format", "src/a.cpp", "CMakeLists.txt", cwd=project)
    assert (*end(result), result.out) == (
        0,
        formatted(2, 2),
        "CMakeLists.txt\nsrc/a.cpp\n",
    )
    assert read(project, *files) == {
        "CMakeLists.txt": LISTS_DONE,
        "src/a.cpp": CPP_DONE,
        "src/b.cpp": CPP,
    }


@pytest.mark.scenario("format", "Folder")
def test_the_current_folder(tool: Tool, tmp_path: Path) -> None:
    below = {"src/a.cpp": CPP, "src/c.cmake": CMAKE, "src/deep/b.cpp": CPP}
    beside = {"CMakeLists.txt": LISTS, "d.cpp": CPP, "srcs/e.cpp": CPP}
    project = git_project(tmp_path / "demo", {**SETTINGS, **below, **beside})
    result = tool("format", ".", cwd=project / "src")
    assert (*end(result), result.out) == (
        0,
        formatted(3, 3),
        "a.cpp\nc.cmake\ndeep/b.cpp\n",
    )
    assert read(project, *below, *beside) == {
        "src/a.cpp": CPP_DONE,
        "src/c.cmake": CMAKE_DONE,
        "src/deep/b.cpp": CPP_DONE,
        **beside,
    }


def test_after_the_dashes_every_argument_is_a_path(tool: Tool, tmp_path: Path) -> None:
    files = {"--dry-run.cpp": CPP, "-a.cpp": CPP, "b.cpp": CPP}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    result = tool("format", "--", "-a.cpp", "--dry-run.cpp", cwd=project)
    assert (*end(result), result.out) == (
        0,
        formatted(2, 2),
        "--dry-run.cpp\n-a.cpp\n",
    )
    assert read(project, *files) == {
        "--dry-run.cpp": CPP_DONE,
        "-a.cpp": CPP_DONE,
        "b.cpp": CPP,
    }


@pytest.mark.scenario("format", "Misspelled path")
def test_a_misspelled_path(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**SETTINGS, "src/a.cpp": CPP})
    before = work_tree(project)
    result = tool("format", "src/a.cpp", "src/bb.cpp", cwd=project)
    assert (*end(result), result.out) == (
        2,
        "devflow4qt: src/bb.cpp does not exist, and git does not show that it was "
        "removed; correct the path, or leave it out",
        "",
    )
    assert work_tree(project) == before


@pytest.mark.scenario("format", "Link to a folder of somebody else")
def test_a_link_to_a_folder_of_somebody_else(tool: Tool, tmp_path: Path) -> None:
    somebody = tmp_path / "somebody"
    write(somebody, {".clang-format": CLANG_SETTINGS, "a.cpp": CPP})
    project = git_project(tmp_path / "demo", SETTINGS)
    (project / "external").symlink_to(somebody)
    before = work_tree(project), snapshot(somebody)
    result = tool("format", "external/a.cpp", cwd=project)
    assert (*end(result), result.out) == (
        2,
        f"devflow4qt: external/a.cpp is outside of the project {project}: it is "
        f"{somebody / 'a.cpp'}; name files of the project, or choose another one with "
        "--project",
        "",
    )
    assert (work_tree(project), snapshot(somebody)) == before


@pytest.mark.scenario("format", "Archive without git")
def test_an_archive_without_git(tool: Tool, tmp_path: Path) -> None:
    files = {**SETTINGS, "src/a.cpp": CPP, "src/b.cpp": CPP}
    origin = git_project(tmp_path / "origin", files)
    archive = tmp_path / "demo.tar"
    git(origin, "archive", f"--output={archive}", "HEAD")
    project = tmp_path / "demo"
    with tarfile.open(archive) as packed:
        packed.extractall(project, filter="data")
    assert not any((folder / ".git").exists() for folder in (project, *project.parents))
    before = work_tree(project)
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (
        2,
        f"devflow4qt: {project} is in no git repository, and only git tells which "
        "files of a folder count; name the files to format",
        "",
    )
    assert work_tree(project) == before
    result = tool("format", "src/a.cpp", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 1), "src/a.cpp\n")
    assert read(project, "src/a.cpp", "src/b.cpp") == {
        "src/a.cpp": CPP_DONE,
        "src/b.cpp": CPP,
    }


@pytest.mark.scenario("format", "Computer without git")
def test_a_computer_without_git(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**SETTINGS, "src/a.cpp": CPP})
    # All that the tool could still need from PATH is there.
    programs_of_the_computer = tmp_path / "bin"
    programs_of_the_computer.mkdir()
    uv = shutil.which(os.environ.get("UV", "uv"))
    assert uv is not None
    (programs_of_the_computer / "uv").symlink_to(uv)
    path = str(programs_of_the_computer)
    assert shutil.which("git", path=path) is None
    before = work_tree(project)
    result = tool("format", cwd=project, env={"PATH": path})
    assert (*end(result), result.out) == (
        3,
        "devflow4qt: git is not there, and only git tells which files of a folder "
        "count; install git, or name the files to format",
        "",
    )
    dry = tool("format", "--dry-run", cwd=project, env={"PATH": path})
    assert (*end(dry), dry.out) == (
        0,
        result.last.replace("devflow4qt: ", "devflow4qt: a real run would fail: "),
        "",
    )
    assert work_tree(project) == before


# --- Settings of the project


@pytest.mark.scenario("format", "Settings outside of the repository")
def test_settings_outside_of_the_repository(
    tool: Tool, programs: Mapping[str, Program], home: Path
) -> None:
    write(home, {".clang-format": CLANG_SETTINGS})
    project = git_project(home / "demo", {"src/a.cpp": CPP, "CMakeLists.txt": LISTS})
    # clang-format itself takes the file of the home folder.
    assert clang_formatted(programs, project / "src/a.cpp") == CPP_DONE.encode()
    before = work_tree(project)
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (2, without_settings(project), "")
    assert work_tree(project) == before


@pytest.mark.scenario("format", "Language without settings")
def test_a_language_without_settings(
    tool: Tool, programs: Mapping[str, Program], home: Path
) -> None:
    write(home, {".clang-format": CLANG_SETTINGS})
    files = {".clang-format": "Language: C\nIndentWidth: 8\n", "a.c": CPP, "b.cpp": CPP}
    project = git_project(home / "demo", files)
    # clang-format itself goes on to the file of the home folder.
    assert clang_formatted(programs, project / "b.cpp") == CPP_DONE.encode()
    result = tool("format", "a.c", "b.cpp", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 1), "a.c\n")
    assert left_out(result) == [
        "left out: b.cpp: clang-format sees a language in it for which its "
        ".clang-format has no section, such as Objective-C in a header"
    ]
    assert read(project, "a.c", "b.cpp") == {"a.c": CPP_DONE, "b.cpp": CPP}


@pytest.mark.scenario("format", "Project in a larger repository")
def test_a_project_in_a_larger_repository(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    settings = (
        "BasedOnStyle: LLVM\nIndentWidth: 8\nAllowShortFunctionsOnASingleLine: None\n"
    )
    source = "int  f() {\nreturn 1;\n}\n"
    done = "int f() {\n        return 1;\n}\n"
    ours = {"apps/editor/src/a.cpp": source, "apps/editor/src/b.h": source}
    others = {"apps/viewer/c.cpp": source, "lib/d.cpp": source}
    repository = git_project(
        tmp_path / "all",
        {
            ".clang-format": settings,
            "CMakeLists.txt": NO_PROJECT,
            "apps/editor/CMakeLists.txt": LISTS,
            **ours,
            **others,
        },
    )
    project = repository / "apps/editor"
    assert clang_formatted(programs, project / "src/a.cpp") == done.encode()
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (0, formatted(2, 2), "src/a.cpp\nsrc/b.h\n")
    assert read(repository, *ours, *others) == {**dict.fromkeys(ours, done), **others}
    assert read(project, "CMakeLists.txt") == {"CMakeLists.txt": LISTS}
    assert left_out(result) == [
        "left out: CMakeLists.txt: no .gersemirc for CMake in the folder or above it, "
        f"up to {repository}"
    ]


@pytest.mark.scenario("format", "Code of others")
def test_code_of_others(tool: Tool, tmp_path: Path) -> None:
    theirs = {
        "third_party/.clang-format": "DisableFormat: true\n",
        "third_party/.gersemirc": "disable_formatting: true\n",
        "third_party/CMakeLists.txt": CMAKE,
        "third_party/b.cpp": CPP,
        "third_party/deep/c.cpp": CPP,
    }
    ours = {"CMakeLists.txt": LISTS, "src/a.cpp": CPP}
    project = git_project(tmp_path / "demo", {**SETTINGS, **theirs, **ours})
    before = snapshot(project / "third_party")
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (
        0,
        formatted(2, 2),
        "CMakeLists.txt\nsrc/a.cpp\n",
    )
    assert snapshot(project / "third_party") == before
    assert read(project, *ours) == {
        "CMakeLists.txt": LISTS_DONE,
        "src/a.cpp": CPP_DONE,
    }
    said = left_out(result)
    mark = "left out: third_party/CMakeLists.txt: "
    (cmake,) = [text for text in said if text.startswith(mark)]
    assert ".gersemirc" in cmake.removeprefix(mark)
    assert [text for text in said if text != cmake] == [
        "left out: third_party/b.cpp, third_party/deep/c.cpp: its .clang-format has "
        "DisableFormat: true"
    ]


# --- Wrong settings


@pytest.mark.scenario("format", "Broken settings")
def test_broken_settings(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    files = {
        "CMakeLists.txt": LISTS,
        "b.cpp": CPP,
        "src/.clang-format": "Nonsense: 1\n",
        "src/a.cpp": CPP,
    }
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    before = work_tree(project)
    result = tool("format", cwd=project)
    settings = project / "src/.clang-format"
    assert (*end(result), result.out) == (
        2,
        refused(settings, programs[CLANG_FORMAT]),
        "",
    )
    assert f"{settings}:1:1: error: unknown key 'Nonsense'" in result.err.splitlines()
    assert work_tree(project) == before


@pytest.mark.scenario("format", "Settings that this run does not need")
def test_settings_that_this_run_does_not_need(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    files = {"CMakeLists.txt": LISTS, "src/a.cpp": CPP}
    project = git_project(
        tmp_path / "demo", {**SETTINGS, ".gersemirc": "nonsense: [\n", **files}
    )
    assert run_gersemi(programs, project, "--check", "CMakeLists.txt").returncode != 0
    result = tool("format", "src/a.cpp", cwd=project)
    assert (*end(result), result.out) == (0, formatted(1, 1), "src/a.cpp\n")
    assert read(project, *files) == {"CMakeLists.txt": LISTS, "src/a.cpp": CPP_DONE}


def test_settings_that_gersemi_cannot_read(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    files = {"CMakeLists.txt": LISTS, "src/a.cpp": CPP}
    project = git_project(
        tmp_path / "demo", {**SETTINGS, ".gersemirc": "nonsense: [\n", **files}
    )
    before = work_tree(project)
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (
        2,
        refused(project / ".gersemirc", programs[GERSEMI]),
        "",
    )
    assert work_tree(project) == before


@pytest.mark.scenario("format", "Misspelled exclusion")
def test_a_misspelled_exclusion(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    files = {
        "CMakeLists.txt": LISTS,
        "src/a.cpp": CPP,
        "third_party/.gersemirc": "disable_formating: true\n",
        "third_party/CMakeLists.txt": CMAKE,
    }
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    warned = run_gersemi(programs, project, "third_party/CMakeLists.txt")
    assert (warned.returncode, warned.stdout) == (0, CMAKE_DONE)
    assert "disable_formating" in warned.stderr
    before = work_tree(project)
    result = tool("format", cwd=project)
    assert (*end(result), result.out) == (
        2,
        refused(project / "third_party/.gersemirc", programs[GERSEMI]),
        "",
    )
    assert "disable_formating" in "\n".join(result.err.splitlines()[:-1])
    assert work_tree(project) == before


# --- What is left out


@pytest.mark.scenario("format", "Kind without settings")
def test_a_kind_without_settings(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    cmake = {"CMakeLists.txt": LISTS, "cmake/a.cmake": CMAKE}
    cpp = {"src/a.cpp": CPP, "src/b.cpp": CPP}
    project = git_project(
        tmp_path / "demo", {".clang-format": CLANG_SETTINGS, **cmake, **cpp}
    )
    data = tmp_path / "data"  # a computer on which the tool has installed nothing
    result = tool("format", cwd=project, env={"XDG_DATA_HOME": str(data)})
    assert (*end(result), result.out) == (
        0,
        formatted(2, 2),
        "src/a.cpp\nsrc/b.cpp\n",
    )
    assert read(project, *cmake, *cpp) == {**cmake, **dict.fromkeys(cpp, CPP_DONE)}
    assert left_out(result) == [
        "left out: CMakeLists.txt, cmake/a.cmake: no .gersemirc for CMake in the "
        f"folder or above it, up to {project}"
    ]
    installed = [path.name for path in (data / "devflow4qt/programs").glob("[!.]*")]
    assert installed == [f"clang-format-{programs[CLANG_FORMAT].version}"]


@pytest.mark.scenario("format", "Ignored by clang-format")
def test_ignored_by_clang_format(
    tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    files = {".clang-format-ignore": "src/table.cpp\n", "src/table.cpp": CPP}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    assert clang_formatted(programs, project / "src/table.cpp") == b""
    before = work_tree(project)
    result = tool("format", "src/table.cpp", cwd=project)
    assert (*end(result), result.out) == (0, NOTHING_LEFT, "")
    assert left_out(result) == [
        "left out: src/table.cpp: clang-format gives nothing for it, as for a file "
        "that .clang-format-ignore names"
    ]
    assert work_tree(project) == before


@pytest.mark.scenario("format", "Changed files of all kinds")
def test_changed_files_of_all_kinds(tool: Tool, tmp_path: Path) -> None:
    files = {
        "CMakeLists.txt": NO_PROJECT,
        "README.md": "# All\n",
        "app/CMakeLists.txt": LISTS,
        "app/Main.qml": "Item {  }\n",
        "app/src/a.cpp": CPP,
        "app/src/old.cpp": CPP,
    }
    repository = git_project(tmp_path / "all", {**SETTINGS, **files})
    git(repository, "rm", "--quiet", "app/src/old.cpp")
    assert git_says(repository, "status", "--porcelain") == b"D  app/src/old.cpp\n"
    names = ("README.md", "app/src/old.cpp", "app/src/a.cpp", "app/Main.qml")
    result = tool("format", "--project", "app", *names, cwd=repository)
    assert (*end(result), result.out) == (0, formatted(1, 1), "app/src/a.cpp\n")
    assert left_out(result) == [
        f"left out: README.md: {OUTSIDE}",
        f"left out: app/Main.qml: {OTHER_KIND}",
        f"left out: app/src/old.cpp: {REMOVED}",
    ]
    del files["app/src/old.cpp"]
    assert read(repository, *files) == {**files, "app/src/a.cpp": CPP_DONE}
    assert not (repository / "app/src/old.cpp").exists()


@pytest.mark.scenario("format", "Folder without a file that counts")
def test_a_folder_without_a_file_that_counts(tool: Tool, tmp_path: Path) -> None:
    files = {"qml/Main.qml": "Item {  }\n", "qml/Button.qml": "Item {  }\n"}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files, "src/a.cpp": CPP})
    before = work_tree(project)
    result = tool("format", "qml", cwd=project)
    assert (*end(result), result.out) == (0, NOTHING_LEFT, "")
    assert left_out(result) == [f"left out: qml: {NO_FILE_IN_FOLDER}"]
    assert work_tree(project) == before


@pytest.mark.parametrize("count", [10, 11])
def test_more_than_ten_files_left_out(count: int, tool: Tool, tmp_path: Path) -> None:
    names = [f"{number:02}.txt" for number in range(count)]
    project = git_project(tmp_path / "demo", {**SETTINGS, **dict.fromkeys(names, "")})
    result = tool("format", *names, cwd=project)
    assert (*end(result), result.out) == (0, NOTHING_LEFT, "")
    said = ", ".join(names) if count == 10 else "11 files"
    assert left_out(result) == [f"left out: {said}: {OTHER_KIND}"]


@pytest.mark.scenario("format", "Extension of gersemi")
@pytest.mark.parametrize("dry_run", [False, True], ids=["real", "dry run"])
def test_an_extension_of_gersemi(
    dry_run: bool,
    tool: Tool,
    programs: Mapping[str, Program],
    tmp_path: Path,
) -> None:
    ran = tmp_path / "ran"
    extension = (
        "from pathlib import Path\n"
        f"Path({str(ran)!r}).touch()\n"
        "command_definitions = {}\n"
    )
    cmake = {"CMakeLists.txt": LISTS, "cmake/a.cmake": CMAKE}
    cpp = {"src/a.cpp": CPP, "src/b.cpp": CPP}
    project = git_project(
        tmp_path / "demo",
        {
            **SETTINGS,
            ".gersemirc": "extensions: [./format.py]\n",
            "format.py": extension,
            **cmake,
            **cpp,
        },
    )
    run_gersemi(programs, project, "--check", "CMakeLists.txt")
    assert ran.exists()  # gersemi itself runs it
    ran.unlink()
    before = work_tree(project)
    options = ["--dry-run"] if dry_run else []
    result = tool("format", *options, cwd=project)
    assert not ran.exists()
    last = (
        "devflow4qt: a real run would format 2 of 2 files; this dry run has changed "
        "nothing"
        if dry_run
        else formatted(2, 2)
    )
    assert (*end(result), result.out) == (0, last, "src/a.cpp\nsrc/b.cpp\n")
    if dry_run:
        assert work_tree(project) == before
    else:
        assert read(project, *cmake, *cpp) == {**cmake, **dict.fromkeys(cpp, CPP_DONE)}
    (notice,) = left_out(result)
    mark = "left out: CMakeLists.txt, cmake/a.cmake: "
    assert notice.startswith(mark)
    reason = notice.removeprefix(mark)
    assert "gersemi" in reason
    assert "program" in reason

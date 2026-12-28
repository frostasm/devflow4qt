"""Which files `format` is about, in real repositories of git, and their settings."""

import os
import shutil
import signal
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import sources
from devflow4qt.output import Output, Status, Stopped, ToolError
from devflow4qt.process import Command, ask_bytes, stop_by_signals
from devflow4qt.sources import (
    C_AND_CPP,
    HEADERS,
    MODULES,
    Group,
    Kind,
    Language,
    LeftOut,
    NoRepositoryError,
    NoSettingsError,
    Selection,
    files_of_the_project,
    files_that_count,
    git_of,
    has_settings_without_git,
    is_c_or_cpp,
    select,
    select_for,
    would_add,
)
from tests.samples_push import complaint
from tests.support import (
    PATHSPEC_VARIABLES,
    git,
    git_project,
    not_as_root,
    write_project,
)

pytestmark = pytest.mark.usefixtures("home")

C, CXX, CMAKE = Language.C, Language.CXX, Language.CMAKE
SETTINGS: Final = {".clang-format": "", ".gersemirc": ""}

# Why something is left out, as a user reads it.
OUTSIDE: Final = "outside of the project"
LINK: Final = "links are not followed; name the file or the folder itself"
FOREIGN: Final = "in another git repository, such as a submodule"
OTHER_KIND: Final = "neither C, C++ nor CMake by the name"
NO_FILE: Final = "no regular file"
REMOVED: Final = "known to git, but not on the disk"
EMPTY: Final = "it has no C, C++ or CMake file, or git ignores it; see .gitignore"
GENERATED: Final = (
    "not tracked by git, and below a folder with a CMakeCache.txt; name the build "
    "folder in .gitignore, or add the files to git"
)
CORRECT_IT: Final = (
    "does not exist, and git does not show that it was removed; correct the path, or "
    "leave it out"
)

# Names that a shell, git or a text file with one name in a line could take for more.
UNUSUAL: Final = (
    "a b.cpp",
    "a\nb.cpp",
    "-a.cpp",
    "a[1].cpp",
    "a*.cpp",
    ":a.cpp",
    '"a".cpp',
    os.fsdecode(b"\xff.cpp"),
)

type Files = dict[tuple[str, Language], list[str]]


def without_c(root: Path) -> str:
    return (
        "no .clang-format or _clang-format for C and C++ in the folder or above it, "
        f"up to {root}"
    )


def without_cmake(root: Path) -> str:
    return f"no .gersemirc for CMake in the folder or above it, up to {root}"


def files(selection: Selection, project: Path) -> Files:
    """Return the files of each settings file and language, as paths in the project."""
    found = {
        (os.path.relpath(settings, project), language): [
            os.path.relpath(path, project) for path in paths
        ]
        for settings, language, paths in selection.groups
    }
    assert len(found) == len(selection.groups)
    return found


def left_out(selection: Selection, project: Path) -> dict[str, list[str]]:
    """Return what is left out for each reason, as paths in the project."""
    found = {
        reason: [os.path.relpath(path, project) for path in paths]
        for reason, paths in selection.left_out
    }
    assert len(found) == len(selection.left_out)
    return found


def failure(project: Path, names: Sequence[str] | None = None) -> tuple[Status, str]:
    with pytest.raises(ToolError) as error:
        select(project, names, Output())
    return error.value.status, str(error.value)


def write(folder: Path, *names: str) -> None:
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).touch()


def add_submodule(project: Path, name: str, library: Path) -> None:
    """Add a repository with `lib.cpp` to a project, and commit it."""
    git_project(library, {"lib.cpp": ""})
    allow = ("-c", "protocol.file.allow=always")
    git(project, *allow, "submodule", "--quiet", "add", str(library), name)
    git(project, "commit", "--quiet", "--message", "submodule")


@pytest.fixture
def demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project in a repository with settings for both formatters; the current folder."""
    project = git_project(tmp_path / "demo", {**SETTINGS, "src/a.cpp": ""})
    monkeypatch.chdir(project)
    return project


# --- The files of a project


def test_the_names_that_count(tmp_path: Path) -> None:
    """Those of `docs/project-interface.md`, and none that is only similar."""
    c_plus_plus = (
        *("a.C", "a.cc", "a.cpp", "a.cppm", "a.cxx", "a.h", "a.hh", "a.hpp", "a.hxx"),
        *("a.inl", "a.ipp", "a.ixx", "a.tpp", "b.in.h"),
    )
    others = (
        *("a.CPP", "a.H", "a.cpp.in", "a.qml", "cpp", "a.cmake.in", "a.c~", "a.txt"),
        *("README.md", "cmakelists.txt", "CMakeLists.txt.in", "x/MyCMakeLists.txt"),
    )
    names = (*c_plus_plus, *others, "a.c", "a.cmake", "x/CMakeLists.txt")
    project = git_project(tmp_path / "demo", {**SETTINGS, **dict.fromkeys(names, "")})
    assert select(project, None, Output()) == Selection(
        (
            Group(
                project / ".gersemirc",
                CMAKE,
                (
                    project / "CMakeLists.txt",
                    project / "a.cmake",
                    project / "x/CMakeLists.txt",
                ),
            ),
            Group(
                project / ".clang-format",
                CXX,
                tuple(project / name for name in c_plus_plus),
            ),
            Group(project / ".clang-format", C, (project / "a.c",)),
        )
    )


def test_files_that_git_tracks_or_would_add(demo: Path) -> None:
    write(demo, "gen/tracked.cpp", "old.cpp")
    git(demo, "add", "--all")
    (demo / ".gitignore").write_text("gen/\n", encoding="utf-8")
    write(demo, "gen/moc_a.cpp", "src/new.cpp")
    (demo / "old.cpp").unlink()  # still in the index
    selection = select(demo, None, Output())
    assert files(selection, demo) == {
        (".clang-format", CXX): ["gen/tracked.cpp", "src/a.cpp", "src/new.cpp"],
        (".gersemirc", CMAKE): ["CMakeLists.txt"],
    }
    assert selection.left_out == ()


def test_a_project_behind_a_link(demo: Path, tmp_path: Path) -> None:
    """Its files have their real paths."""
    (tmp_path / "link").symlink_to(demo)
    for names in (None, [f"{tmp_path}/link/"]):
        selection = select(tmp_path / "link", names, Output())
        assert files(selection, demo) == {
            (".gersemirc", CMAKE): ["CMakeLists.txt"],
            (".clang-format", CXX): ["src/a.cpp"],
        }


def test_the_names_of_a_conflict(demo: Path) -> None:
    """Git has three versions of such a file in its index, and names it three times."""
    text = demo / "src/a.cpp"
    git(demo, "switch", "--quiet", "--create", "other")
    text.write_text("int b;\n", encoding="utf-8")
    git(demo, "commit", "--quiet", "--all", "--message", "b")
    git(demo, "switch", "--quiet", "-")
    text.write_text("int c;\n", encoding="utf-8")
    git(demo, "commit", "--quiet", "--all", "--message", "c")
    with pytest.raises(subprocess.CalledProcessError):
        git(demo, "merge", "--quiet", "other")
    selection = select(demo, None, Output())
    assert files(selection, demo)[".clang-format", CXX] == ["src/a.cpp"]


def test_unusual_names(demo: Path) -> None:
    write(demo, *UNUSUAL[:4])
    git(demo, "add", "--all")
    write(demo, *UNUSUAL[4:])
    write(demo, *(f"src/{name}" for name in UNUSUAL))
    everything = sorted([*UNUSUAL, *(f"src/{name}" for name in UNUSUAL), "src/a.cpp"])
    selection = select(demo, None, Output())
    assert files(selection, demo)[".clang-format", CXX] == everything
    assert files(select(demo, UNUSUAL, Output()), demo) == {
        (".clang-format", CXX): sorted(UNUSUAL)
    }


@pytest.mark.parametrize("name", ["a b", "a\nb", "-a", "a[1]", "a*", ":a", "\udcff"])
def test_a_folder_with_an_unusual_name(name: str, demo: Path) -> None:
    """A folder `a1` is not that of `a[1]`, nor of `a*`."""
    write(demo, f"{name}/b.cpp", "a1/c.cpp")
    assert files(select(demo, [name], Output()), demo) == {
        (".clang-format", CXX): [f"{name}/b.cpp"]
    }


def test_links_are_not_followed(demo: Path, tmp_path: Path) -> None:
    write(tmp_path / "other", "a.cpp", "b.cpp")
    write(demo, "lib/a.cpp")
    (demo / "link.cpp").symlink_to("src/a.cpp")
    (demo / "dangling.cpp").symlink_to("nothing")
    (demo / "folder").symlink_to(tmp_path / "other")
    git(demo, "add", "--all")
    shutil.rmtree(demo / "lib")
    (demo / "lib").symlink_to(tmp_path / "other")  # git still names lib/a.cpp
    (demo / "new.cpp").symlink_to("src/a.cpp")
    selection = select(demo, None, Output())
    assert files(selection, demo)[".clang-format", CXX] == ["src/a.cpp"]
    assert selection.left_out == ()


def test_what_is_no_regular_file(demo: Path) -> None:
    write(demo, "a.cmake/b.cpp", "c.cpp")
    git(demo, "add", "--all")
    (demo / "c.cpp").unlink()
    os.mkfifo(demo / "c.cpp")
    selection = select(demo, None, Output())
    assert files(selection, demo) == {
        (".clang-format", CXX): ["a.cmake/b.cpp", "src/a.cpp"],
        (".gersemirc", CMAKE): ["CMakeLists.txt"],
    }


def test_other_repositories(demo: Path, tmp_path: Path) -> None:
    add_submodule(demo, "sub", tmp_path / "library")
    git_project(demo / "new.cmake", {"b.cpp": ""})
    write(demo, "both/c.cpp")
    git(demo, "add", "both")
    git(demo / "both", "init", "--quiet")  # its files are still those of the outer one
    selection = select(demo, None, Output())
    assert files(selection, demo)[".clang-format", CXX] == ["src/a.cpp"]
    assert left_out(selection, demo) == {FOREIGN: ["both/c.cpp"]}


def test_repositories_that_cannot_be_looked_at(demo: Path, tmp_path: Path) -> None:
    """Their `.git` leads to a closed place or to nothing, and their files are theirs."""
    closed = tmp_path / "closed"
    closed.mkdir()
    write(demo, "x/a.cpp", "y/a.cpp")
    (demo / "x/.git").symlink_to(closed / "git")
    (demo / "y/.git").symlink_to("nothing")
    names = ["x/a.cpp", "y/a.cpp"]
    closed.chmod(0)
    try:
        selection = select(demo, names, Output())
        # As a project each of them has its own root, and no settings below it.
        alone = [select(demo / name, [f"{name}/a.cpp"], Output()) for name in "xy"]
    finally:
        closed.chmod(0o700)
    assert (selection.groups, left_out(selection, demo)) == ((), {FOREIGN: names})
    assert [left_out(selection, demo) for selection in alone] == [
        {without_c(demo / name): [f"{name}/a.cpp"]} for name in "xy"
    ]


def test_a_submodule_as_the_project(demo: Path, tmp_path: Path) -> None:
    """Its root is its own, so the settings of the outer project do not count."""
    add_submodule(demo, "sub", tmp_path / "library")
    write(demo, "sub/.gersemirc")
    selection = select(demo / "sub", None, Output())
    assert files(selection, demo) == {("sub/.gersemirc", CMAKE): ["sub/CMakeLists.txt"]}
    assert left_out(selection, demo) == {without_c(demo / "sub"): ["sub/lib.cpp"]}


def test_files_that_are_not_checked_out(demo: Path) -> None:
    write(demo, "docs/a.cpp")
    git(demo, "add", "--all")
    git(demo, "commit", "--quiet", "--message", "docs")
    git(demo, "sparse-checkout", "set", "src")
    assert not (demo / "docs").exists()
    selection = select(demo, None, Output())
    assert files(selection, demo)[".clang-format", CXX] == ["src/a.cpp"]
    named = select(demo, ["docs/a.cpp", "src"], Output())
    assert files(named, demo) == {(".clang-format", CXX): ["src/a.cpp"]}
    assert left_out(named, demo) == {REMOVED: ["docs/a.cpp"]}


def test_a_repository_without_a_commit(tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", files={**SETTINGS, "a.cpp": ""})
    git(project, "init", "--quiet")
    git(project, "add", "a.cpp")
    assert files(select(project, None, Output()), project) == {
        (".clang-format", CXX): ["a.cpp"],
        (".gersemirc", CMAKE): ["CMakeLists.txt"],
    }


# --- Build folders


def test_a_build_folder_that_git_does_not_ignore(demo: Path) -> None:
    write(demo, "build/dev/tracked.cpp")
    git(demo, "add", "--all")
    write(demo, "build/dev/CMakeCache.txt", "build/dev/x/moc_a.cpp", "build/dev/a.txt")
    write(demo, "build/cmake_install.cmake")
    selection = select(demo, None, Output())
    assert files(selection, demo) == {
        (".clang-format", CXX): ["build/dev/tracked.cpp", "src/a.cpp"],
        (".gersemirc", CMAKE): ["CMakeLists.txt", "build/cmake_install.cmake"],
    }
    assert left_out(selection, demo) == {GENERATED: ["build/dev/x/moc_a.cpp"]}
    # A folder counts like the project, and what the user names counts by its name.
    names = ["build/dev", "build/dev/x/moc_a.cpp"]
    named = select(demo, names[:1], Output())
    assert files(named, demo) == {(".clang-format", CXX): ["build/dev/tracked.cpp"]}
    assert left_out(named, demo) == {GENERATED: ["build/dev/x/moc_a.cpp"]}
    assert files(select(demo, names[1:], Output()), demo) == {
        (".clang-format", CXX): ["build/dev/x/moc_a.cpp"]
    }


def test_a_file_that_is_named_beside_its_build_folder(demo: Path) -> None:
    write(demo, "build/CMakeCache.txt", "build/a.cpp", "build/b.cpp")
    selection = select(demo, ["build", "build/a.cpp"], Output())
    assert files(selection, demo) == {(".clang-format", CXX): ["build/a.cpp"]}
    assert left_out(selection, demo) == {GENERATED: ["build/b.cpp"]}


@pytest.mark.parametrize("place", ["", "apps/editor/"])
def test_a_build_in_a_folder_of_the_sources(place: str, tmp_path: Path) -> None:
    """Also in the root of a repository above the project."""
    root = git_project(tmp_path / "all", {**SETTINGS, "apps/editor/CMakeLists.txt": ""})
    write(root, f"{place}CMakeCache.txt", "apps/editor/new.cpp")
    selection = select(root / "apps/editor", None, Output())
    assert files(selection, root) == {
        (".gersemirc", CMAKE): ["apps/editor/CMakeLists.txt"]
    }
    assert left_out(selection, root) == {GENERATED: ["apps/editor/new.cpp"]}


# --- The programs of the tool in the project


@pytest.mark.parametrize("place", [".cache", "../link/.cache"])
def test_the_programs_of_the_tool_in_the_project(
    place: str, demo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also without a `.gitignore` in them, and when git tracks some."""
    (tmp_path / "link").symlink_to(demo)
    monkeypatch.setenv("XDG_DATA_HOME", f"{demo}/{place}")
    programs = ".cache/devflow4qt/programs"
    write(demo, f"{programs}/cmake-3/tracked.cmake")
    git(demo, "add", "--all")
    module = f"{programs}/cmake-4/Modules/FindQt.cmake"
    write(demo, module, ".cache/devflow4qt/a.cmake", ".cache/devflow4qt/programs.cmake")
    selection = select(demo, None, Output())
    assert files(selection, demo) == {
        (".gersemirc", CMAKE): [
            ".cache/devflow4qt/a.cmake",
            ".cache/devflow4qt/programs.cmake",
            "CMakeLists.txt",
        ],
        (".clang-format", CXX): ["src/a.cpp"],
    }
    assert selection.left_out == ()
    # As in a build folder, what the user names counts by its name.
    assert files(select(demo, [module], Output()), demo) == {
        (".gersemirc", CMAKE): [module]
    }


# --- Named files and folders


def test_named_files(demo: Path) -> None:
    (demo / ".gitignore").write_text("gen/\n", encoding="utf-8")
    write(demo, "gen/b.cpp", "src/c.cpp", "src/d.c")
    names = ["gen/b.cpp", "src/d.c", "CMakeLists.txt", "src/a.cpp"]
    selection = select(demo, names, Output())
    assert files(selection, demo) == {
        (".clang-format", CXX): ["gen/b.cpp", "src/a.cpp"],
        (".clang-format", C): ["src/d.c"],
        (".gersemirc", CMAKE): ["CMakeLists.txt"],
    }
    assert selection.left_out == ()


def test_each_file_counts_once(demo: Path) -> None:
    (demo / "link").symlink_to("src")
    names = ["src/a.cpp", "./src//a.cpp", str(demo / "src/a.cpp"), "src/../src/a.cpp"]
    names += ["link/a.cpp", "src", "."]
    assert files(select(demo, names, Output()), demo) == {
        (".clang-format", CXX): ["src/a.cpp"],
        (".gersemirc", CMAKE): ["CMakeLists.txt"],
    }


@pytest.mark.parametrize("name", [".", "../src", "", "../link/"])
def test_a_folder_counts_from_the_current_one(
    name: str, demo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A slash at the end leads through a link, as everywhere in the system."""
    write(demo, "src/b/c.cpp", "src/d.txt")
    (demo / "link").symlink_to("src")
    monkeypatch.chdir(demo / "src")
    selection = select(demo, [name or str(demo / "src")], Output())
    assert files(selection, demo) == {
        (".clang-format", CXX): ["src/a.cpp", "src/b/c.cpp"]
    }
    assert selection.left_out == ()


@pytest.mark.parametrize(
    ("name", "expected"),
    [("link/../a.cpp", ["x/a.cpp"]), ("link/..", ["x/a.cpp", "x/y/b.cpp"])],
)
def test_dots_behind_a_link(name: str, expected: list[str], demo: Path) -> None:
    """They lead to the folder above the one where the link leads."""
    write(demo, "x/y/b.cpp", "x/a.cpp", "a.cpp")
    (demo / "link").symlink_to("x/y")
    selection = select(demo, [name], Output())
    assert files(selection, demo) == {(".clang-format", CXX): expected}


def test_named_paths_that_are_left_out(demo: Path, tmp_path: Path) -> None:
    add_submodule(demo, "sub", tmp_path / "library")
    write(demo, "README.md", "qml/Main.qml", "x/a.txt", "ignored/a.cpp")
    (demo / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    (demo / "link.cpp").symlink_to("src/a.cpp")
    (demo / "link").symlink_to("src")
    (demo / "nowhere.txt").symlink_to("nothing")
    os.mkfifo(demo / "pipe.cpp")
    os.mkfifo(demo / "pipe")
    names = ["sub", "sub/lib.cpp", "link.cpp", "link", "nowhere.txt", "pipe.cpp"]
    names += ["README.md", "pipe", "README.md", "qml/Main.qml", "x", "qml", "ignored"]
    selection = select(demo, names, Output())
    assert selection == Selection(
        (),
        (
            LeftOut(FOREIGN, (demo / "sub", demo / "sub/lib.cpp")),
            LeftOut(LINK, (demo / "link", demo / "link.cpp", demo / "nowhere.txt")),
            LeftOut(NO_FILE, (demo / "pipe", demo / "pipe.cpp")),
            LeftOut(OTHER_KIND, (demo / "README.md", demo / "qml/Main.qml")),
            LeftOut(EMPTY, (demo / "ignored", demo / "qml", demo / "x")),
        ),
    )


def test_a_folder_with_files_that_have_no_settings(demo: Path) -> None:
    """The reason of the files is enough: the folder is not named besides."""
    (demo / ".clang-format").unlink()
    selection = select(demo, ["src"], Output())
    assert selection.groups == ()
    assert left_out(selection, demo) == {without_c(demo): ["src/a.cpp"]}


@pytest.fixture
def larger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository with the project `app` in it; its root is the current folder."""
    names = ("app/CMakeLists.txt", "app/src/a.cpp", "app/src/old.cpp", "app/Main.qml")
    texts = {**SETTINGS, **dict.fromkeys(names, ""), "lib/b.cpp": "", "README.md": ""}
    root = git_project(tmp_path / "all", texts)
    monkeypatch.chdir(root)
    return root


def test_a_project_in_a_larger_repository(larger: Path) -> None:
    """The settings of the root count, and only the files of the project."""
    expected = {
        (".clang-format", CXX): ["app/src/a.cpp", "app/src/old.cpp"],
        (".gersemirc", CMAKE): ["app/CMakeLists.txt"],
    }
    selection = select(larger / "app", None, Output())
    assert (files(selection, larger), selection.left_out) == (expected, ())
    # A folder that holds the project stands for the files of the project in it.
    selection = select(larger / "app", ["."], Output())
    assert (files(selection, larger), selection.left_out) == (expected, ())


def test_changed_files_of_all_kinds(larger: Path) -> None:
    git(larger, "rm", "--quiet", "app/src/old.cpp", "README.md")
    names = ["README.md", "app/src/old.cpp", "app/src/a.cpp", "app/Main.qml"]
    selection = select(larger / "app", [*names, "lib/b.cpp", "lib"], Output())
    assert files(selection, larger) == {(".clang-format", CXX): ["app/src/a.cpp"]}
    assert left_out(selection, larger) == {
        OTHER_KIND: ["app/Main.qml"],
        OUTSIDE: ["lib", "lib/b.cpp"],
        REMOVED: ["README.md", "app/src/old.cpp"],
    }


# --- Wrong paths


def test_an_empty_path(demo: Path) -> None:
    assert failure(demo, ["src/a.cpp", ""]) == (
        Status.WRONG,
        "a PATH is empty; leave it out, or give the variable behind it a value",
    )


@pytest.mark.parametrize(
    "name",
    [
        "src/bb.cpp",
        "missing/../src/a.cpp",
        "src/a.cpp/",
        "src/a.cpp/../a.cpp",
        "src/a[1].cpp",
        "src/*.cpp",
        "src/a",
        "nowhere/a.cpp",
        "sub/gone.cpp",
        "a\nb.cpp",
        "missing/..",
        "missing/../",
        "src/a.cpp/../..",
        "../demo/missing/../src/..",
    ],
)
def test_a_path_that_is_not_there(name: str, demo: Path, tmp_path: Path) -> None:
    write(demo, "src/a1.cpp")
    git(demo, "add", "--all")
    add_submodule(demo, "sub", tmp_path / "library")
    (demo / "nowhere").symlink_to("nothing")
    shown = name if name.isprintable() else repr(name)
    assert failure(demo, ["src/a.cpp", name, "other"]) == (
        Status.WRONG,
        f"{shown} {CORRECT_IT}",
    )


def test_a_path_that_cannot_be_looked_at(demo: Path) -> None:
    (demo / "loop").symlink_to("loop")
    assert failure(demo, ["loop/a.cpp"]) == (
        Status.WRONG,
        "cannot look at loop/a.cpp: Too many levels of symbolic links; correct the "
        "path, or allow reading its folder",
    )


def test_the_project_by_a_link(
    demo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such as `"$PWD"` in a folder that was reached through one."""
    link = tmp_path / "link"
    link.symlink_to(demo)
    monkeypatch.chdir(link)
    everything = select(demo, None, Output())
    assert select(demo, [str(link)], Output()) == everything
    assert select(demo, [f"{link}/"], Output()) == everything
    # One that leads elsewhere in the project is left out or outside, as before.
    (tmp_path / "below").symlink_to(demo / "src")
    assert failure(demo, [str(tmp_path / "below")])[0] == Status.WRONG


@pytest.mark.parametrize("target", ["app", "."])
def test_the_project_by_a_link_in_its_repository(
    target: str, larger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such as `"$PWD"` in a folder of the repository that is a link to the project."""
    (larger / "link").symlink_to(target)
    monkeypatch.chdir(larger / "link")
    everything = select(larger / "app", None, Output())
    assert select(larger / "app", [str(larger / "link")], Output()) == everything
    # One below the project is a link as any other.
    (larger / "app/self").symlink_to(".")
    selection = select(larger / "app", [str(larger / "app/self")], Output())
    assert left_out(selection, larger) == {LINK: ["app/self"]}


def test_a_missing_folder_before_a_link_to_the_project(
    demo: Path, tmp_path: Path
) -> None:
    """The system finds nothing there, so it is not `"$PWD"` in a folder behind a link."""
    (tmp_path / "alias").symlink_to(demo)
    name = "../missing/../alias"
    assert failure(demo, [name]) == (
        Status.WRONG,
        f"{name} is outside of the project {demo}: it is {tmp_path / 'alias'}; name "
        "files of the project, or choose another one with --project",
    )


@pytest.mark.parametrize("depth", [1010, 2040])
def test_a_long_path_that_is_not_there(depth: int, demo: Path) -> None:
    """The second one is too long for the system when it begins at the root."""
    name = f"{'x/' * depth}a.cpp"
    assert failure(demo, [name]) == (Status.WRONG, f"{name} {CORRECT_IT}")


@pytest.mark.parametrize("name", ["external/a.cpp", "../other/a.cpp", "..", "../gone"])
def test_a_path_outside_of_the_repository(
    name: str, demo: Path, tmp_path: Path
) -> None:
    write(tmp_path, "other/a.cpp")
    (demo / "external").symlink_to(tmp_path / "other")
    places = {"..": tmp_path, "../gone": tmp_path / "gone"}
    place = places.get(name, tmp_path / "other/a.cpp")
    assert failure(demo, ["src/a.cpp", name]) == (
        Status.WRONG,
        f"{name} is outside of the project {demo}: it is {place}; name files of the "
        "project, or choose another one with --project",
    )


# --- Removed files


def test_removed_files_and_folders(demo: Path) -> None:
    """Git has them in its index, in the last commit, or in both."""
    unusual = [f"{folder}/{name}" for folder in ("both", "commit") for name in UNUSUAL]
    write(demo, *unusual, "both/x/README.md")
    git(demo, "add", "--all")
    git(demo, "commit", "--quiet", "--message", "second")
    git(demo, "rm", "--quiet", "-r", "commit")
    write(demo, "index/b.cpp")
    git(demo, "add", "index")
    for name in ("both", "index"):
        shutil.rmtree(demo / name)
    names = [*unusual, "both/x/README.md", "both/x", "both", "commit", "index"]
    names.append("index/b.cpp")
    selection = select(demo, [*names, "src/a.cpp"], Output())
    assert files(selection, demo) == {(".clang-format", CXX): ["src/a.cpp"]}
    found = left_out(selection, demo)
    assert (list(found), sorted(found[REMOVED])) == ([REMOVED], sorted(names))


def test_a_file_whose_folder_is_a_file_now(demo: Path) -> None:
    shutil.rmtree(demo / "src")
    write(demo, "src")
    selection = select(demo, ["src/a.cpp"], Output())
    assert left_out(selection, demo) == {REMOVED: ["src/a.cpp"]}


def test_a_missing_file_without_a_commit(tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo")
    git(project, "init", "--quiet")
    name = str(project / "a.cpp")
    assert failure(project, [name]) == (Status.WRONG, f"{name} {CORRECT_IT}")


# --- Without git, and a git that refuses


def test_a_project_in_no_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = write_project(tmp_path / "demo", files={**SETTINGS, "src/a.cpp": ""})
    monkeypatch.chdir(project)
    assert files(select(project, ["src/a.cpp"], Output()), project) == {
        (".clang-format", CXX): ["src/a.cpp"]
    }
    expected = (
        Status.WRONG,
        f"{project} is in no git repository, and only git tells which files of a folder "
        "count; name the files to format",
    )
    assert [failure(project), failure(project, ["src"])] == [expected, expected]
    assert failure(project, ["b.cpp"]) == (Status.WRONG, f"b.cpp {CORRECT_IT}")
    status, message = failure(project, [".."])
    assert (status, message.partition(":")[0]) == (
        Status.WRONG,
        f".. is outside of the project {project}",
    )


def test_a_computer_without_git(demo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (demo / "src/b.cpp").touch()
    monkeypatch.setenv("PATH", str(demo / "empty"))
    assert files(select(demo, ["src/a.cpp", "src/b.cpp"], Output()), demo) == {
        (".clang-format", CXX): ["src/a.cpp", "src/b.cpp"]
    }
    expected = (
        Status.MISSING,
        "git is not there, and only git tells which files of a folder count; install "
        "git, or name the files to format",
    )
    assert [failure(demo), failure(demo, ["src"])] == [expected, expected]
    (demo / "src/b.cpp").unlink()
    assert failure(demo, ["src/b.cpp"]) == (Status.WRONG, f"src/b.cpp {CORRECT_IT}")


def test_the_git_of_the_caller(demo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A folder in PATH without a slash is one below the current folder."""
    real = shutil.which("git")
    assert real is not None
    (demo.parent / "bin").mkdir()
    (demo.parent / "bin/git").symlink_to(real)
    mark = demo / ".git/started"
    (demo / "bin").mkdir()
    (demo / "bin/git").write_text(f"#!/bin/sh\ntouch '{mark}'\n", encoding="utf-8")
    (demo / "bin/git").chmod(0o755)
    monkeypatch.chdir(demo.parent)
    monkeypatch.setenv("PATH", "bin")
    assert files(select(demo, None, Output()), demo)[".clang-format", CXX] == [
        "src/a.cpp"
    ]
    assert not mark.exists()


def damage_the_index(project: Path) -> None:
    (project / ".git/index").write_bytes(b"no index")


def damage_the_last_commit(project: Path) -> None:
    """The branch names a commit that is not there."""
    (branch,) = (project / ".git/refs/heads").iterdir()
    branch.write_text(f"{'0123456789' * 4}\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("damage", "names", "message"),
    [
        (damage_the_index, None, "index file smaller than expected"),
        (damage_the_index, ["gone.cpp"], "index file smaller than expected"),
        (damage_the_last_commit, ["gone.cpp"], "fatal: not a tree object"),
    ],
    ids=["files", "removed file", "last commit"],
)
def test_a_damaged_repository(
    damage: Callable[[Path], None],
    names: Sequence[str] | None,
    message: str,
    demo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The line above the message shows it again."""
    damage(demo)
    assert failure(demo, names) == (
        Status.FAILED,
        f"git cannot read the repository of {demo}; see its message above, or name only "
        "files that are there",
    )
    out, err = capsys.readouterr()
    line, _, told = err.partition("\n")
    assert (out, message in told) == ("", True)
    again = subprocess.run(
        ["sh", "-c", line], cwd=demo, capture_output=True, text=True, check=False
    )
    assert (again.returncode, again.stdout, again.stderr) == (128, "", told)
    # What is there needs no git.
    assert files(select(demo, ["src/a.cpp"], Output()), demo) == {
        (".clang-format", CXX): ["src/a.cpp"]
    }


def test_a_repository_of_somebody_else(
    demo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Git tells how to allow it, so its message is enough."""
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    assert failure(demo)[0] == Status.FAILED
    assert f"git config --global --add safe.directory {demo}" in capsys.readouterr().err


@not_as_root
def test_a_folder_that_cannot_be_read(
    demo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """What git tracks is left to the one who reads it, and git names a new folder."""
    write(demo, "old/a.cpp", "link/a.cpp")
    git(demo, "add", "--all")
    shutil.rmtree(demo / "link")
    (demo / "link").symlink_to("old")
    write(demo, "new/a.cpp")
    for name in ("old", "new"):
        (demo / name).chmod(0)
    try:
        selection = select(demo, None, Output())
    finally:
        for name in ("old", "new"):
            (demo / name).chmod(0o700)
    assert files(selection, demo)[".clang-format", CXX] == ["old/a.cpp", "src/a.cpp"]
    told = [
        f"devflow4qt: notice: git says: warning: could not open directory '{name}/': "
        "Permission denied"
        for name in ("new", "old")
    ]
    assert sorted(capsys.readouterr().err.splitlines()) == told


@not_as_root
@pytest.mark.parametrize("name", [".gitignore", "src/.gitignore", "../excludes"])
def test_ignored_files_that_git_does_not_know(
    name: str,
    demo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """It only warns, and names what this file would leave out."""
    monkeypatch.setenv("LC_ALL", "")
    git(demo, "config", "core.excludesFile", str(demo.parent / "excludes"))
    write(demo, "src/generated.cpp")
    (demo / name).write_text("generated.cpp\n", encoding="utf-8")
    (demo / name).chmod(0)
    said = str(demo.parent / "excludes") if name.startswith("..") else name
    try:
        for names in (None, ["src"]):
            assert failure(demo, names) == (
                Status.FAILED,
                f"git cannot read what it has to ignore: warning: unable to access "
                f"'{said}': Permission denied; correct this, or name only files that are "
                "there",
            )
        # What the user names needs no such list.
        assert files(select(demo, ["src/a.cpp"], Output()), demo) == {
            (".clang-format", CXX): ["src/a.cpp"]
        }
    finally:
        (demo / name).chmod(0o644)
    assert capsys.readouterr() == ("", "")
    selection = select(demo, None, Output())
    assert files(selection, demo)[".clang-format", CXX] == ["src/a.cpp"]


def test_a_link_that_says_what_to_ignore(
    demo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Git does not follow it, so its files are ignored for nobody, and that stays so."""
    write(demo, "src/generated.cpp")
    (demo / "ignored").write_text("generated.cpp\n", encoding="utf-8")
    (demo / ".gitignore").unlink(missing_ok=True)
    (demo / ".gitignore").symlink_to("ignored")
    selection = select(demo, None, Output())
    assert files(selection, demo)[".clang-format", CXX] == [
        "src/a.cpp",
        "src/generated.cpp",
    ]
    assert capsys.readouterr().err == (
        "devflow4qt: notice: git says: warning: unable to access '.gitignore': "
        "Too many levels of symbolic links\n"
    )


# --- How git is asked


def test_the_language_of_git(demo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its warnings are read, so they may not be in that of the caller."""
    for name in ("LC_ALL", "LANG", "LANGUAGE"):
        monkeypatch.setenv(name, "de")
    languages = []

    def ask(
        command: Command, *, limit: float, helps: str
    ) -> subprocess.CompletedProcess[bytes]:
        languages.append(command.environment(os.environ)["LC_ALL"])
        return ask_bytes(command, limit=limit, helps=helps)

    monkeypatch.setattr(sources, "ask_bytes", ask)
    select(demo, None, Output())
    assert languages == ["C", "C"]


def test_a_hook_in_a_linked_worktree(
    larger: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its variables name the folder of git; from a subfolder the names would be wrong."""
    worktree = tmp_path / "worktree"
    git(larger, "worktree", "add", "--quiet", str(worktree))
    write(worktree, "app/new.cpp")
    monkeypatch.chdir(worktree)
    folder = larger / ".git/worktrees/worktree"
    variables = {
        "GIT_DIR": str(folder),
        "GIT_INDEX_FILE": str(tmp_path / "index"),
        "GIT_WORK_TREE": str(larger),
        "GIT_COMMON_DIR": str(larger / ".git"),
        "GIT_PREFIX": "lib/",
    }
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    (worktree / "app/src/old.cpp").unlink()
    selection = select(worktree / "app", ["app", "app/src/old.cpp"], Output())
    assert files(selection, worktree) == {
        (".clang-format", CXX): ["app/new.cpp", "app/src/a.cpp"],
        (".gersemirc", CMAKE): ["app/CMakeLists.txt"],
    }
    assert left_out(selection, worktree) == {REMOVED: ["app/src/old.cpp"]}


@pytest.mark.parametrize("variable", PATHSPEC_VARIABLES)
def test_a_variable_that_changes_how_git_reads_a_name(
    variable: str, demo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git refuses each of them beside `--literal-pathspecs`."""
    expected = select(demo, ["src"], Output())
    monkeypatch.setenv(variable, "1")
    assert select(demo, ["src"], Output()) == expected


def test_a_program_that_the_settings_of_git_name(demo: Path) -> None:
    """Git starts the one of `core.fsmonitor` to look for changes."""
    program, mark = demo / ".git/monitor", demo / ".git/started"
    program.write_text(f"#!/bin/sh\ntouch '{mark}'\n", encoding="utf-8")
    program.chmod(0o755)
    git(demo, "config", "core.fsmonitor", str(program))
    git(demo, "status")
    assert mark.exists()  # so git would start it
    mark.unlink()
    write(demo, "new.cpp")
    (demo / "src/a.cpp").unlink()
    selection = select(demo, ["src/a.cpp", "."], Output())
    assert files(selection, demo)[".clang-format", CXX] == ["new.cpp"]
    assert left_out(selection, demo) == {REMOVED: ["src/a.cpp"]}
    assert not mark.exists()


def test_git_is_asked_once_for_all(demo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(demo, *(f"src/{number}/{number}.cpp" for number in range(20)))
    git(demo, "add", "--all")
    git(demo, "commit", "--quiet", "--message", "many")
    git(demo, "rm", "--quiet", "-r", "src/1", "src/2")
    asked = []

    def ask(
        command: Command, *, limit: float, helps: str
    ) -> subprocess.CompletedProcess[bytes]:
        asked.append(
            [part for part in command.args if part.startswith(("ls-", "--c", "--o"))]
        )
        return ask_bytes(command, limit=limit, helps=helps)

    monkeypatch.setattr(sources, "ask_bytes", ask)
    select(demo, ["src/a.cpp", "CMakeLists.txt"], Output())
    assert asked == []
    names = ["src/1/1.cpp", "src/2/2.cpp", "src/3", "src/4", "src/a.cpp"]
    selection = select(demo, names, Output())
    assert len(selection.groups[0].files) == 3
    assert asked == [
        ["ls-files", "--cached"],
        ["ls-tree"],
        ["ls-files", "--cached"],
        ["ls-files", "--others"],
    ]


@pytest.mark.usefixtures("signals")
def test_a_signal_between_two_files(demo: Path) -> None:
    heard = []

    def stop() -> None:
        with stop_by_signals():
            signal.raise_signal(signal.SIGTERM)
            with pytest.raises(Stopped):
                select(demo, ["src/a.cpp"], Output())
            heard.append(True)

    with pytest.raises(Stopped):
        stop()
    assert heard == [True]


# --- Settings


def test_the_nearest_settings_count(tmp_path: Path) -> None:
    names = ("a/b/c.cpp", "a/d.cpp", "a/e.c", "a/f.cmake", "g/h.h", "g/i.cmake")
    settings = (".clang-format", "a/_clang-format", "a/b/.clang-format", "g/.gersemirc")
    project = git_project(tmp_path / "demo", dict.fromkeys((*names, *settings), ""))
    selection = select(project, None, Output())
    assert files(selection, project) == {
        ("a/b/.clang-format", CXX): ["a/b/c.cpp"],
        ("a/_clang-format", CXX): ["a/d.cpp"],
        ("a/_clang-format", C): ["a/e.c"],
        (".clang-format", CXX): ["g/h.h"],
        ("g/.gersemirc", CMAKE): ["g/i.cmake"],
    }
    assert left_out(selection, project) == {
        without_cmake(project): ["CMakeLists.txt", "a/f.cmake"]
    }


def test_both_names_in_one_folder(demo: Path) -> None:
    """clang-format reads the one with the dot."""
    write(demo, "_clang-format")
    selection = select(demo, ["src/a.cpp"], Output())
    assert files(selection, demo) == {(".clang-format", CXX): ["src/a.cpp"]}


def test_settings_that_are_links(demo: Path, tmp_path: Path) -> None:
    """The name counts. A link to nothing and a folder are no settings."""
    write(tmp_path, "shared/.clang-format")
    for name in ("x", "y", "z"):
        write(demo, f"{name}/b.cpp")
    (demo / "x/.clang-format").symlink_to(tmp_path / "shared/.clang-format")
    (demo / "y/.clang-format").symlink_to("nothing")
    (demo / "z/.clang-format").mkdir()
    selection = select(demo, ["x/b.cpp", "y/b.cpp", "z/b.cpp"], Output())
    assert files(selection, demo) == {
        ("x/.clang-format", CXX): ["x/b.cpp"],
        (".clang-format", CXX): ["y/b.cpp", "z/b.cpp"],
    }


@not_as_root
def test_settings_that_cannot_be_looked_at(demo: Path, tmp_path: Path) -> None:
    """Their formatter will say why. They change nothing else that is known."""
    closed = tmp_path / "closed"
    write(closed, "settings")
    write(demo, "x/a.cpp", "x/a.cmake", "x/.gersemirc", "y/CMakeCache.txt", "y/a.cmake")
    for name in ("x", "y"):
        (demo / name / ".clang-format").symlink_to(closed / "settings")
    git_project(demo / "z", {"a.cmake": ""})
    (demo / "z/_clang-format").symlink_to(closed / "settings")
    closed.chmod(0)
    try:
        selection = select(demo, ["x", "y", "z/a.cmake"], Output())
    finally:
        closed.chmod(0o700)
    assert files(selection, demo) == {
        ("x/.gersemirc", CMAKE): ["x/a.cmake"],
        ("x/.clang-format", CXX): ["x/a.cpp"],
    }
    assert left_out(selection, demo) == {
        FOREIGN: ["z/a.cmake"],
        GENERATED: ["y/a.cmake"],
    }


def test_settings_above_the_root(tmp_path: Path) -> None:
    write(tmp_path, *SETTINGS)
    project = git_project(tmp_path / "demo", {"a.cpp": ""})
    assert failure(project) == (
        Status.WRONG,
        f"no file in {project} has settings for its formatter; put a .clang-format for "
        "C and C++, such as one with the line BasedOnStyle: LLVM, or a .gersemirc, which "
        "can be empty, for CMake into this folder",
    )
    selection = select(project, [str(project)], Output())
    assert selection.groups == ()
    assert left_out(selection, project) == {
        without_cmake(project): ["CMakeLists.txt"],
        without_c(project): ["a.cpp"],
    }


def test_settings_above_a_project_without_a_repository(tmp_path: Path) -> None:
    write(tmp_path, *SETTINGS)
    project = write_project(tmp_path / "demo")
    selection = select(project, [str(project / "CMakeLists.txt")], Output())
    assert selection == Selection(
        (), (LeftOut(without_cmake(project), (project / "CMakeLists.txt",)),)
    )


# --- A whole project of which no file counts


@pytest.mark.parametrize(
    ("more", "reason"),
    [({".gitignore": "/app/\n"}, EMPTY), ({"app/CMakeCache.txt": ""}, GENERATED)],
    ids=["ignored", "build folder"],
)
def test_no_file_counts(more: Mapping[str, str], reason: str, tmp_path: Path) -> None:
    root = git_project(tmp_path / "all", {**SETTINGS, **more})
    project = write_project(root / "app")
    expected = f"no file in {project} counts: {reason}"
    assert failure(project) == (Status.WRONG, expected)


# --- The sources for clang-tidy

TIDY: Final = ".clang-tidy"
NO_TIDY_SETTINGS: Final = (
    "has settings for clang-tidy; put a .clang-tidy, such as one with the line "
    "Checks: 'bugprone-*', into this folder"
)
# How the error of a project without settings begins, in a few words.
ABOVE: Final = "in its folder or above it in the repository"


def refusal_for(project: Path, kind: Kind) -> ToolError:
    with pytest.raises(ToolError) as error:
        select_for(project, kind, Output())
    return error.value


def test_the_sources_for_clang_tidy(tmp_path: Path) -> None:
    """Those that a compiler gets: no header, nothing of CMake, no module."""
    sources_of_a_compiler = ("a.C", "a.c", "a.cc", "a.cpp", "a.cxx", "x/b.cpp")
    others = (
        *("a.h", "a.hh", "a.hpp", "a.hxx", "a.inl", "a.ipp", "a.tpp", "a.ixx"),
        *("a.cppm", "a.cmake", "a.CPP", "a.qml"),
    )
    names = (TIDY, f"x/{TIDY}", *sources_of_a_compiler, *others)
    project = git_project(tmp_path / "demo", {**SETTINGS, **dict.fromkeys(names, "")})
    assert select_for(project, Kind.CLANG_TIDY, Output()) == Selection(
        (
            Group(
                project / TIDY,
                CXX,
                tuple(project / name for name in ("a.C", "a.cc", "a.cpp", "a.cxx")),
            ),
            Group(project / TIDY, C, (project / "a.c",)),
            Group(project / "x" / TIDY, CXX, (project / "x/b.cpp",)),
        )
    )


def test_the_files_for_format_are_those_of_select(demo: Path) -> None:
    write(demo, TIDY, "src/b.h")
    assert select_for(demo, Kind.FORMAT, Output()) == select(demo, None, Output())


def test_the_places_of_the_sources_for_clang_tidy(tmp_path: Path) -> None:
    """The same as for `format`: links, other repositories, builds, ignored files."""
    project = git_project(tmp_path / "demo", {f"src/{TIDY}": "", "src/a.cpp": ""})
    add_submodule(project, "src/sub", tmp_path / "library")
    (project / "src/link.cpp").symlink_to("a.cpp")
    (project / ".gitignore").write_text("gen/\n", encoding="utf-8")
    write(project, "build/CMakeCache.txt", "build/moc_a.cpp", "gen/b.cpp", "c.cpp")
    selection = select_for(project, Kind.CLANG_TIDY, Output())
    assert files(selection, project) == {(f"src/{TIDY}", CXX): ["src/a.cpp"]}
    assert left_out(selection, project) == {
        GENERATED: ["build/moc_a.cpp"],
        f"no {TIDY} for C and C++ in the folder or above it, up to {project}": [
            "c.cpp"
        ],
    }


def test_no_source_has_settings_for_clang_tidy(tmp_path: Path) -> None:
    """Also when only a folder above the repository has some."""
    write(tmp_path, TIDY)
    project = git_project(tmp_path / "demo", {**SETTINGS, "a.cpp": ""})
    error = refusal_for(project, Kind.CLANG_TIDY)
    assert (error.status, str(error)) == (
        Status.WRONG,
        f"no C or C++ source in {project} {NO_TIDY_SETTINGS}",
    )
    assert isinstance(error, NoSettingsError)
    assert error.reason == f"no C or C++ source has a .clang-tidy {ABOVE}"


def test_no_source_at_all_for_clang_tidy(tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {TIDY: "", "a.h": ""})
    error = refusal_for(project, Kind.CLANG_TIDY)
    text = (
        f"no file in {project} counts: it has no C or C++ source, or git ignores it; "
        "see .gitignore"
    )
    assert (error.status, str(error)) == (Status.WRONG, text)
    assert isinstance(error, NoSettingsError)
    assert error.reason == text


@pytest.mark.parametrize(
    ("files_of_it", "reason"),
    [
        (
            {},
            "no file in {} counts: it has no C, C++ or CMake file, or git ignores it; "
            "see .gitignore",
        ),
        (
            {"a.cpp": ""},
            "no C or C++ file has a .clang-format, and no CMake file a .gersemirc, "
            f"{ABOVE}",
        ),
    ],
    ids=["none", "no settings"],
)
def test_format_says_that_there_are_no_settings(
    files_of_it: Mapping[str, str], reason: str, tmp_path: Path
) -> None:
    """By an error of its own, with the same words."""
    project = git_project(tmp_path / "demo", files_of_it)
    (project / "CMakeLists.txt").unlink()
    if files_of_it:
        write(project, "CMakeLists.txt")
    error = refusal_for(project, Kind.FORMAT)
    assert (str(error), error.status) == (failure(project)[1], Status.WRONG)
    assert isinstance(error, NoSettingsError)
    assert error.reason == reason.format(project)


# Nobody can name a file for a run that `select_for()` serves, so no message advises it.


@pytest.mark.parametrize("kind", Kind)
def test_an_error_of_its_own_outside_of_a_repository(
    kind: Kind, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", files={**SETTINGS, TIDY: ""})
    error = refusal_for(project, kind)
    assert (type(error), error.status, str(error)) == (
        NoRepositoryError,
        Status.WRONG,
        f"{project} is in no git repository, and only git tells which files of a folder "
        "count",
    )


@pytest.mark.parametrize("kind", Kind)
def test_the_whole_project_on_a_computer_without_git(
    kind: Kind, demo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(demo / "empty"))
    error = refusal_for(demo, kind)
    assert (type(error), error.status, str(error)) == (
        ToolError,
        Status.MISSING,
        "git is not there, and only git tells which files of a folder count; install "
        "git",
    )


@pytest.mark.parametrize("kind", Kind)
def test_the_whole_project_in_a_damaged_repository(kind: Kind, demo: Path) -> None:
    damage_the_index(demo)
    error = refusal_for(demo, kind)
    assert (type(error), error.status, str(error)) == (
        ToolError,
        Status.FAILED,
        f"git cannot read the repository of {demo}; see its message above",
    )


# --- Settings without git

# A settings file of each name, and the kinds of run that it switches on.
SWITCHES: Final = {
    ".clang-format": {Kind.FORMAT},
    "_clang-format": {Kind.FORMAT},
    ".gersemirc": {Kind.FORMAT},
    TIDY: {Kind.CLANG_TIDY},
    ".clang-format-ignore": set[Kind](),
}


def switched_on(project: Path) -> set[Kind]:
    return {kind for kind in Kind if has_settings_without_git(project, kind)}


@pytest.mark.parametrize(("name", "kinds"), SWITCHES.items())
@pytest.mark.parametrize("place", ["", "src/deep/", "../"])
def test_settings_that_are_found_without_git(
    name: str,
    kinds: set[Kind],
    place: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In the project and below it, and above it in its repository."""
    root = tmp_path / "repository"
    project = write_project(root / "app", files={"src/deep/a.cpp": ""})
    git(root, "init", "--quiet")
    write(project, f"{place}{name}")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert switched_on(project) == kinds


@pytest.mark.parametrize(
    "place",
    [
        "../../",  # above the repository
        "build/dev/",  # in a build
        "build/dev/x/",
        "sub/",  # in another repository
        "link/",  # behind a link
        ".git/",
    ],
)
def test_settings_that_do_not_count_without_git(place: str, tmp_path: Path) -> None:
    root = tmp_path / "repository"
    project = write_project(root / "app")
    git(root, "init", "--quiet")
    write(project, "build/dev/CMakeCache.txt")
    git_project(project / "sub")
    (tmp_path / "other").mkdir()
    (project / "link").symlink_to(tmp_path / "other")
    write(project, f"{place}.clang-format", f"{place}{TIDY}")
    assert switched_on(project) == set()


def test_settings_of_a_build_in_the_folder_of_the_sources(tmp_path: Path) -> None:
    """Git could name its files that it tracks."""
    project = write_project(tmp_path / "demo")
    write(project, "CMakeCache.txt", TIDY)
    assert switched_on(project) == {Kind.CLANG_TIDY}


def test_settings_behind_a_link_to_a_file(tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo")
    write(tmp_path, "shared")
    (project / "src").mkdir()
    (project / "src" / TIDY).symlink_to(tmp_path / "shared")
    assert switched_on(project) == {Kind.CLANG_TIDY}


def test_no_settings_in_the_programs_of_the_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = write_project(tmp_path / "demo")
    monkeypatch.setenv("XDG_DATA_HOME", str(project / "data"))
    write(project, f"data/devflow4qt/programs/x/{TIDY}")
    assert switched_on(project) == set()


# --- All files of a project


def test_all_files_that_git_names(tmp_path: Path) -> None:
    """Of the project, tracked or not ignored, and none below its folder `build`.

    Also those of a build in another folder, which a run can have changed.
    """
    root = git_project(tmp_path / "repository", {"beside.txt": ""})
    project = write_project(root / "app", files={"gone.txt": "", "tracked.log": ""})
    write(project, "build/tracked.txt")
    git(root, "add", "--all")
    (project / ".gitignore").write_text("*.log\n", encoding="utf-8")
    (project / "gone.txt").unlink()
    write(project, "new.txt", "new.log", "build/new.txt", "src/build/a.txt", "a\nb")
    write(project, "out/CMakeCache.txt", "out/made.h")
    names = (
        *(".gitignore", "CMakeLists.txt", "a\nb", "gone.txt", "new.txt"),
        *("out/CMakeCache.txt", "out/made.h", "src/build/a.txt", "tracked.log"),
    )
    assert files_of_the_project(project, Output()) == frozenset(
        project / name for name in names
    )


def test_the_files_whose_findings_count(tmp_path: Path) -> None:
    """All but what a build has made, whatever the folders are called."""
    root = git_project(tmp_path / "repository", {"build/beside.txt": ""})
    project = write_project(root / "app")
    tracked = ("build/a.h", "build/check/a.h", "build/dev/a.h", "out/a.h")
    write(project, *tracked)
    git(root, "add", "--all")
    new = ("b.cpp", "build/b.h", "build/deep/check/b.h", "src/build/check/b.h")
    write(project, *new)
    write(project, "build/dev/CMakeCache.txt", "build/dev/b.h", "build/dev/deep/b.h")
    write(project, "out/CMakeCache.txt", "out/b.h")
    # Those of the tool have no such file yet, or not any more.
    write(project, *(f"build/{name}/b.h" for name in ("check", "install", "pre-push")))
    names = ("CMakeLists.txt", *tracked, *new)
    assert files_that_count(project, Output()) == frozenset(
        project / name for name in names
    )


def test_the_files_whose_findings_count_behind_a_link(
    demo: Path, tmp_path: Path
) -> None:
    (tmp_path / "link").symlink_to(demo)
    names = (".clang-format", ".gersemirc", "CMakeLists.txt", "src/a.cpp")
    found = files_that_count(tmp_path / "link", Output())
    assert found == frozenset(demo / name for name in names)


def test_no_new_file_counts_in_a_project_below_a_build(tmp_path: Path) -> None:
    """The folder with the `CMakeCache.txt` can be above the project."""
    root = git_project(tmp_path / "repository", {"out/app/CMakeLists.txt": ""})
    write(root, "out/CMakeCache.txt", "out/app/new.cpp")
    project = root / "out/app"
    assert files_that_count(project, Output()) == {project / "CMakeLists.txt"}


def test_all_files_of_a_project_behind_a_link(demo: Path, tmp_path: Path) -> None:
    (tmp_path / "link").symlink_to(demo)
    names = (".clang-format", ".gersemirc", "CMakeLists.txt", "src/a.cpp")
    found = files_of_the_project(tmp_path / "link", Output())
    assert found == frozenset(demo / name for name in names)


def test_no_list_of_files_without_a_repository(tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo")
    with pytest.raises(NoRepositoryError) as error:
        files_of_the_project(project, Output())
    assert str(error.value).startswith(f"{project} is in no git repository, and only ")


def test_no_list_of_files_without_git(
    demo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(demo / "empty"))
    with pytest.raises(ToolError) as error:
        files_of_the_project(demo, Output())
    assert error.value.status == Status.MISSING


def test_no_list_of_files_in_a_damaged_repository(demo: Path) -> None:
    damage_the_index(demo)
    with pytest.raises(ToolError) as error:
        files_of_the_project(demo, Output())
    assert str(error.value) == (
        f"git cannot read the repository of {demo}; see its message above"
    )


# --- Questions of other modules


def test_the_endings_of_c_and_cpp() -> None:
    """Those of `docs/project-interface.md`; the hook for a commit names them too."""
    endings = (
        *(".c", ".cc", ".cpp", ".cxx", ".C", ".h", ".hh", ".hpp", ".hxx"),
        *(".inl", ".ipp", ".tpp", ".ixx", ".cppm"),
    )
    assert sorted(C_AND_CPP) == sorted(endings)
    assert sorted(HEADERS) == sorted(endings[5:12])
    assert sorted(MODULES) == sorted(endings[12:])
    assert all(is_c_or_cpp(Path(f"src/a{ending}")) for ending in endings)
    others = ("CMakeLists.txt", "a.cmake", "a.CPP", "a.cpp.in", ".cpp", "cpp", "a.qml")
    assert not any(is_c_or_cpp(Path(name)) for name in others)


def test_the_top_of_a_repository(demo: Path, tmp_path: Path) -> None:
    """It is that of the nearest repository, with the links in its path resolved."""
    add_submodule(demo, "sub", tmp_path / "library")
    write(demo, "sub/app/a.cpp")
    git(demo, "worktree", "add", "--quiet", str(tmp_path / "tree"))
    (tmp_path / "link").symlink_to(demo)
    tops = {
        demo: demo,
        demo / "src": demo,
        demo / "sub/app": demo / "sub",
        tmp_path / "tree/src": tmp_path / "tree",
        tmp_path / "link/src": demo,
    }
    assert {place: git_of(place, Output()).root for place in tops} == tops
    with pytest.raises(NoRepositoryError):
        git_of(tmp_path, Output())


def test_an_answer_of_git(demo: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """Its bytes stay; what it says besides is a notice, and a failure ends the run."""
    questions = git_of(demo, Output())
    assert questions.read("ls-files", "-z", "src") == b"src/a.cpp\0"
    assert questions.read("version", variables={"GIT_TRACE": "1"}).startswith(b"git ")
    assert "devflow4qt: notice: git says: " in capfd.readouterr().err
    with pytest.raises(ToolError) as error:
        questions.read("rev-list", "none")
    assert str(error.value) == (
        f"git cannot read the repository of {demo}; see its message above"
    )
    assert complaint(demo, "rev-list", "none") in capfd.readouterr().err


def test_something_that_git_does_not_find(demo: Path) -> None:
    """Git then ends with 1. Every other failure ends the run."""
    questions = git_of(demo, Output())
    head = questions.commit("HEAD")
    assert head is not None
    assert questions.find("merge-base", "--is-ancestor", head, head) == b""
    git(demo, "commit", "--quiet", "--allow-empty", "--message", "next")
    assert questions.find("merge-base", "--is-ancestor", "HEAD", head) is None
    assert questions.commit("HEAD~1") == head
    assert questions.commit("HEAD^{tree}") is None
    assert questions.commit("none") is None
    with pytest.raises(ToolError):
        questions.find("merge-base", "--is-ancestor", "none", head)


def test_a_question_leaves_the_index_as_it_is(demo: Path) -> None:
    """Git writes down there what it has seen, unless nobody else may have to wait."""
    os.utime(demo / "src/a.cpp", (1, 1))
    index = (demo / ".git/index").read_bytes()
    assert git_of(demo, Output()).read("status", "--porcelain") == b""
    assert (demo / ".git/index").read_bytes() == index
    git(demo, "status")
    assert (demo / ".git/index").read_bytes() != index


def test_what_git_would_add(tmp_path: Path) -> None:
    """In the whole repository, but not what a build has made."""
    root = git_project(tmp_path / "all", {".gitignore": "*.o\n", "app/a.cpp": ""})
    kept = ("new.txt", "a b\nc.h", "app/.clang-tidy", "app/build/a.txt", "lib/b.cpp")
    write(root, *kept, "a.o", "app/b.o")
    write(root, "out/CMakeCache.txt", "out/gen/ui_a.h", "lib/build/dev/CMakeCache.txt")
    write(root, *(f"app/build/{name}/x.h" for name in ("check", "install", "pre-push")))
    git_project(root / "other", {"c.h": ""})
    questions = git_of(root / "app", Output())
    assert would_add(questions, root / "app", root) == {
        root / name for name in (*kept, "other")
    }
    assert would_add(questions, root / "app", root / "app") == {
        root / name for name in kept if name.startswith("app/")
    }

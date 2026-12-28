"""Which folder is the project of a command."""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from devflow4qt.output import Status, ToolError
from devflow4qt.project import command_names, find_project

LISTS = "CMakeLists.txt"
CHOOSE = "several folders from here up are projects; run again with"
NAME_IT = "name the folder of the project with --project FOLDER"


def write_lists(folder: Path, text: str = "project(a)\n") -> Path:
    """Make `folder` with a `CMakeLists.txt` and return it."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / LISTS).write_text(text, encoding="utf-8")
    return folder


def failure(start: Path, named: Path | None = None) -> tuple[Status, str]:
    """Return the status and the message of a search that ends the command."""
    with pytest.raises(ToolError) as error:
        find_project(start, named)
    return error.value.status, str(error.value)


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("project(a)", ["project"]),
        ("PROJECT (a)", ["project"]),
        ("if(X)\nproject(a)\nendif()", ["if", "project", "endif"]),
        ("# project(a)", []),
        ("#[[ project(a) ]]", []),
        ("#[==[ ]] project(a) ]==]", []),
        ("#[ not a bracket\nproject(a)", ["project"]),
        ('message("project(a)")', ["message"]),
        ("message([[project(a)]])", ["message"]),
        ("message([=[ ]] ) ]=])\nproject(a)", ["message", "project"]),
        ("set(X project(a))", ["set"]),
        ("my_project(a)", ["my_project"]),
        (r'message("\"project(a)")', ["message"]),
        ("set(X (a) b)\nproject(a)", ["set", "project"]),
        ("set(X (a (b)) project(c))", ["set"]),
        ("project#[[ c ]](a)", ["project"]),
        ("set(X \\))\nproject(a)", ["set", "project"]),
        ("set(X \\()\nproject(a)", ["set", "project"]),
        ("set(X # )\nproject(a))", ["set"]),
        ("set(X #[[ ) ]] y)\nproject(a)", ["set", "project"]),
        # A bracket or a quote inside of an argument without quotes is its text.
        ("set(X a[[)\nproject(a)", ["set", "project"]),
        ('add_definitions(-DA=")")\nproject(a)', ["add_definitions", "project"]),
        # Unclosed, or closed once too often.
        ("project(a", ["project"]),
        ('message("project(a)', ["message"]),
        ("#[[ project(a)", []),
        ("#[[\nproject(a)", []),
        ('set(X a)\n"project', ["set"]),
        ("message([[ project(a)", ["message"]),
        (")\nproject(a)", ["project"]),
    ],
)
def test_names_of_commands(text: str, names: list[str]) -> None:
    assert list(command_names(text)) == names


@pytest.mark.parametrize("below", [".", "src", "src/deep/er"])
def test_the_search_finds_the_folder_itself_or_one_above(
    below: str, tmp_path: Path
) -> None:
    write_lists(tmp_path)
    (tmp_path / below).mkdir(parents=True, exist_ok=True)
    assert find_project(tmp_path / below, None) == tmp_path


def test_a_folder_without_a_call_is_passed(tmp_path: Path) -> None:
    write_lists(tmp_path)
    examples = write_lists(tmp_path / "examples", "# project(e)\nadd_subdirectory(a)\n")
    assert find_project(examples, None) == tmp_path


@pytest.mark.parametrize(
    ("names", "helps"),
    [
        (["app"], "run again with --project app"),
        (["my app"], "run again with --project 'my app'"),
        (["b", "a"], "run again with --project a or --project b"),
        (["a", "b", "c", "d"], NAME_IT),
    ],
)
def test_projects_right_below(names: list[str], helps: str, tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    write_lists(tmp_path / "data", "add_library(a)\n")
    write_lists(tmp_path / "deep" / "er")
    write_lists(tmp_path / ".hidden")
    for name in names:
        write_lists(tmp_path / name)
    (tmp_path / "closed").mkdir(mode=0)
    assert failure(tmp_path) == (
        Status.WRONG,
        f"no CMakeLists.txt with project() in {tmp_path}; {helps}",
    )


@pytest.mark.parametrize("make", [Path.mkdir, Path.touch], ids=["folder", "file"])
def test_the_search_ends_at_the_first_git(
    make: Callable[[Path], None], tmp_path: Path
) -> None:
    write_lists(tmp_path)
    checkout = tmp_path / "checkout"
    (checkout / "src").mkdir(parents=True)
    make(checkout / ".git")
    assert failure(checkout / "src") == (
        Status.WRONG,
        f"no CMakeLists.txt with project() in {checkout / 'src'} or above it, "
        f"up to {checkout}; {NAME_IT}",
    )
    write_lists(checkout)
    assert find_project(checkout / "src", None) == checkout


def test_without_git_the_search_goes_up_to_the_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Whatever is above the folder on this computer.
    with monkeypatch.context() as patch:
        patch.setattr(Path, "exists", lambda path: False)
        patch.setattr(Path, "is_file", lambda path: False)
        found = failure(tmp_path)
    assert found == (
        Status.WRONG,
        f"no CMakeLists.txt with project() in {tmp_path} or above it, up to /; {NAME_IT}",
    )


def test_no_project_in_the_only_folder(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    assert failure(tmp_path) == (
        Status.WRONG,
        f"no CMakeLists.txt with project() in {tmp_path}; {NAME_IT}",
    )


@pytest.mark.parametrize(
    ("below", "values"),
    [
        ("examples/consumer", "--project . or --project ../.."),
        ("examples/consumer/src", "--project .. or --project ../../.."),
    ],
)
def test_several_projects(below: str, values: str, tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    write_lists(tmp_path)
    write_lists(tmp_path / "examples" / "consumer")
    (tmp_path / below).mkdir(exist_ok=True)
    assert failure(tmp_path / below) == (Status.WRONG, f"{CHOOSE} {values}")


@pytest.mark.parametrize(
    "content",
    [b"# \xe9\nproject(a)\n", b"\xef\xbb\xbfproject(a)\n"],
    ids=["latin-1", "byte order mark"],
)
def test_the_encoding_of_cmake_lists(content: bytes, tmp_path: Path) -> None:
    (tmp_path / LISTS).write_bytes(content)
    assert find_project(tmp_path, None) == tmp_path


@pytest.mark.parametrize("named", ["other", "other/../other"])
def test_a_named_project_counts_from_the_current_folder(
    named: str, tmp_path: Path
) -> None:
    write_lists(tmp_path)
    other = write_lists(tmp_path / "work" / "other", "find_package(Qt6)\n")
    assert find_project(tmp_path / "work", Path(named)) == other
    assert find_project(tmp_path, other) == other


@pytest.mark.parametrize(
    ("named", "lacks"),
    [
        ("missing", "does not exist"),
        ("file", "is not a folder"),
        ("empty", "has no CMakeLists.txt"),
    ],
)
def test_a_named_folder_without_a_project(
    named: str, lacks: str, tmp_path: Path
) -> None:
    write_lists(tmp_path)
    (tmp_path / "file").touch()
    (tmp_path / "empty").mkdir()
    assert failure(tmp_path, Path(named)) == (
        Status.WRONG,
        f"the folder {tmp_path / named} {lacks}; "
        "give --project a folder with a CMakeLists.txt",
    )


def test_a_folder_with_the_name_of_cmake_lists(tmp_path: Path) -> None:
    project = write_lists(tmp_path / "project")
    (tmp_path / "project/below" / LISTS).mkdir(parents=True)
    below = tmp_path / "project/below"
    assert find_project(below, None) == project
    assert failure(project, Path("below")) == (
        Status.WRONG,
        f"the folder {below} has no CMakeLists.txt; "
        "give --project a folder with a CMakeLists.txt",
    )


def test_a_name_that_is_too_long(tmp_path: Path) -> None:
    named = tmp_path / ("x" * 300)
    assert failure(tmp_path, named) == (
        Status.WRONG,
        f"cannot read {named}: File name too long; "
        "allow reading it, or name another folder with --project",
    )


def test_a_message_stays_one_line(tmp_path: Path) -> None:
    status, message = failure(tmp_path, Path("a\nb"))
    assert status == Status.WRONG
    assert message.startswith(f"the folder '{tmp_path}/a\\nb' does not exist; ")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
@pytest.mark.parametrize(
    ("closed", "named"),
    [(LISTS, None), (".", Path())],
    ids=["a file in the search", "a folder that is named"],
)
def test_what_cannot_be_read(closed: str, named: Path | None, tmp_path: Path) -> None:
    project = write_lists(tmp_path / "project")
    (project / closed).chmod(0)
    try:
        status, message = failure(project, named)
    finally:
        (project / closed).chmod(0o700)
    assert (status, message) == (
        Status.WRONG,
        f"cannot read {project / LISTS}: Permission denied; "
        "allow reading it, or name another folder with --project",
    )

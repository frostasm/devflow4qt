"""What `devflow4qt test` shows of CTest, and what it says when it is stopped."""

import os
import pty
import re
import subprocess
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Final

import pytest

from tests.processes import LIMIT_S, marked, unique_mark, wait_until
from tests.support import Result, end, read_terminal, write_project

type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

MARK: Final = "devflow4qt: "
IN_DEV: Final = "in build/dev (Debug) without Qt 6"
# `io` needs the fixture that `start` sets up, and prints a text.
PASSING: Final = """\
enable_testing()
add_test(NAME start COMMAND true)
add_test(NAME io COMMAND sh -c "echo this is io")
add_test(NAME net COMMAND true)
set_tests_properties(start PROPERTIES FIXTURES_SETUP server)
set_tests_properties(io PROPERTIES FIXTURES_REQUIRED server)
"""
# What a test prints so that it does not fit into a pipe.
LOUD_LINES: Final = 200_000
LOUD: Final = f'add_test(NAME loud COMMAND sh -c "seq {LOUD_LINES}; exit 1")\n'
# Notes the number of CTest, starts a server and waits for it. $1 is the mark of the test.
NET: Final = """\
echo "$PPID" >ctest
sh "$(dirname "$0")/server.sh" "$1" &
wait
"""
SERVER: Final = """\
touch ready
exec sleep "$1"
"""


@pytest.fixture
def mark() -> Generator[str]:
    """The mark of a test in the arguments of what it lets wait."""
    with unique_mark() as number:
        yield number


def of_ctest(out: str, project: Path) -> str:
    """Return the output of CTest, which follows that of CMake."""
    folder = project / "build/dev"
    _, written, rest = out.partition(f"-- Build files have been written to: {folder}\n")
    assert written, out
    start = f"Test project {folder}\n"
    assert rest.startswith(start), rest
    return rest.removeprefix(start)


def waiting_project(folder: Path, mark: str, body: str = "") -> Path:
    """Write a project with the test `net`, which waits together with its server.

    Args:
        folder: The folder of the project.
        mark: The mark of the test, which both have in their arguments.
        body: The tests before it.
    """
    return write_project(
        folder,
        f"enable_testing()\n{body}"
        f"add_test(NAME net COMMAND sh ${{CMAKE_SOURCE_DIR}}/net.sh {mark})\n",
        files={"net.sh": NET, "server.sh": SERVER},
    )


def stopped(process: subprocess.Popen[bytes]) -> tuple[int, str]:
    """Ask the tool to stop, and return its status and its last line."""
    process.terminate()
    errors = process.communicate(timeout=LIMIT_S)[1].decode()
    return process.returncode, errors.splitlines()[-1]


# What is shown.


@pytest.mark.parametrize("into", ["pipe", "file"])
@pytest.mark.parametrize(("words", "count"), [([], 3), (["io"], 2)])
def test_a_success_in_a_pipe(
    words: list[str], count: int, into: str, start: Start, tmp_path: Path
) -> None:
    """Also the lines of a fixture that CTest has added are left out."""
    project = write_project(tmp_path / "demo", PASSING)
    file = tmp_path / "out"
    with file.open("wb") as stream:
        stdout = subprocess.PIPE if into == "pipe" else stream.fileno()
        process = start("test", *words, cwd=project, stdout=stdout, stderr=-1)
        out, errors = process.communicate(timeout=LIMIT_S)
    text = of_ctest((out or file.read_bytes()).decode(), project)
    assert re.sub(r"\d+\.\d+ sec", "N sec", text) == (
        f"\n100% tests passed out of {count}\n\nTotal Test time (real) =   N sec\n"
    )
    assert (process.returncode, errors.decode().splitlines()[-1]) == (
        0,
        f"{MARK}{count} tests passed {IN_DEV}",
    )


@pytest.mark.scenario("test", "One failure among many")
def test_one_failure_among_many(tool: Tool, tmp_path: Path) -> None:
    body = f"""\
enable_testing()
foreach(number RANGE 1 49)
    add_test(NAME a${{number}} COMMAND true)
endforeach()
{LOUD}\
foreach(number RANGE 51 100)
    add_test(NAME b${{number}} COMMAND true)
endforeach()
"""
    project = write_project(tmp_path / "demo", body)
    result = tool("test", "-j", "4", cwd=project)
    assert end(result) == (
        1,
        f"{MARK}1 test failed, 99 passed {IN_DEV}; correct it and run it again: "
        "devflow4qt test --jobs 4 loud",
    )
    text = "".join(f"{number}\n" for number in range(1, LOUD_LINES + 1))
    before, found, after = of_ctest(result.out, project).partition(text)
    assert re.fullmatch(
        r" *\d+/100 Test +#50: loud \.+\*\*\*Failed +\d+\.\d\d sec\n", before
    )
    assert found == text
    assert re.sub(r"\d+\.\d+ sec", "N sec", after) == (
        "\n\n99% tests passed, 1 tests failed out of 100\n\n"
        "Total Test time (real) =   N sec\n\n"
        "The following tests FAILED:\n\t 50 - loud (Failed)\n"
    )


def test_the_bytes_of_a_failure(start: Start, tmp_path: Path) -> None:
    """They are no text in UTF-8, and the last line has no end."""
    says = r"printf 'a\\377b\\n\\n  c'; exit 1"
    body = f'enable_testing()\nadd_test(NAME io COMMAND sh -c "{says}")\n'
    project = write_project(tmp_path / "demo", body)
    process = start("test", cwd=project, stdout=subprocess.PIPE, stderr=-1)
    out = process.communicate(timeout=LIMIT_S)[0]
    assert process.returncode == 1
    assert re.search(rb"io \.+\*\*\*Failed +\d\.\d\d sec\na\xffb\n\n  c\n", out)


@pytest.mark.scenario("test", "Output that looks like CTest")
def test_output_that_looks_like_ctest(tool: Tool, tmp_path: Path) -> None:
    starts = r"\"${CMAKE_CTEST_COMMAND}\" --test-dir ${CMAKE_SOURCE_DIR}/inner; exit 1"
    body = f'enable_testing()\nadd_test(NAME outer COMMAND sh -c "{starts}")\n'
    files = {"inner/CTestTestfile.cmake": "add_test(inner true)\n"}
    project = write_project(tmp_path / "demo", body, files=files)
    result = tool("test", cwd=project)
    assert result.status == 1
    lines = result.out.splitlines()
    assert "    Start 1: inner" in lines
    result_of_inner = re.compile(r"1/1 Test #1: inner \.+   Passed +\d\.\d\d sec")
    assert len(list(filter(result_of_inner.fullmatch, lines))) == 1
    assert "    Start 1: outer" not in lines


def test_the_line_of_a_test_that_does_not_run(tool: Tool, tmp_path: Path) -> None:
    """A test that is neither chosen nor a fixture cannot start in this run."""
    body = """
enable_testing()
add_test(NAME outer COMMAND sh -c "echo '    Start 2: inner'; exit 1")
add_test(NAME inner COMMAND true)
add_test(NAME start COMMAND true)
add_test(NAME stop COMMAND true)
add_test(NAME net COMMAND true)
set_tests_properties(start PROPERTIES FIXTURES_SETUP server)
set_tests_properties(stop PROPERTIES FIXTURES_CLEANUP server)
set_tests_properties(net inner PROPERTIES FIXTURES_REQUIRED server)
"""
    project = write_project(tmp_path / "demo", body)
    result = tool("test", "outer", "net", cwd=project)
    assert result.status == 1
    assert re.findall(r"^ +Start.*$", result.out, re.MULTILINE) == [
        "    Start 2: inner"
    ]


@pytest.mark.scenario("test", "Everything")
def test_everything(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", PASSING)
    assert "this is io" not in tool("test", cwd=project).out
    result = tool("test", "--verbose", cwd=project)
    assert end(result) == (0, f"{MARK}3 tests passed {IN_DEV}")
    assert "\n2: this is io\n" in result.out
    passed = r"^\d/3 Test #\d: (\w+) \.+   Passed +\d\.\d\d sec$"
    assert re.findall(passed, result.out, re.MULTILINE) == ["start", "io", "net"]


def test_a_terminal_shows_what_ctest_prints(start: Start, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", PASSING)
    reader, writer = pty.openpty()
    with os.fdopen(reader), os.fdopen(writer, "w") as terminal:
        process = start("test", cwd=project, stdout=writer, stderr=writer)
        terminal.close()
        text = b"".join(read_terminal(reader)).decode().replace("\r\n", "\n")
    assert process.wait(timeout=LIMIT_S) == 0
    assert re.findall(r"^    Start \d: (\w+)$", text, re.MULTILINE) == [
        *("start", "io", "net")
    ]
    passed = r"^\d/3 Test #\d: (\w+) \.+   Passed +\d\.\d\d sec$"
    assert re.findall(passed, text, re.MULTILINE) == ["start", "io", "net"]


# A run that ends early.


@pytest.mark.scenario("test", "Stopped during a test")
def test_stopped_during_a_test(start: Start, mark: str, tmp_path: Path) -> None:
    body = "add_test(NAME io COMMAND true)\n"
    project = waiting_project(tmp_path / "demo", mark, body)
    folder = project / "build/dev"
    process = start("test", cwd=project, stdout=subprocess.PIPE, stderr=-1)
    wait_until((folder / "ready").exists)
    # `net` and its server, which has no arguments to see while it becomes `sleep`.
    wait_until(lambda: len(marked(mark)) == 2)
    ctest = Path("/proc", (folder / "ctest").read_text(encoding="utf-8").strip())
    assert (ctest / "comm").read_text(encoding="utf-8") == "ctest\n"
    assert stopped(process) == (
        1,
        f"{MARK}stopped by SIGTERM; still running: net",
    )
    assert (marked(mark), ctest.exists()) == ([], False)


def test_stopped_during_many_tests(start: Start, mark: str, tmp_path: Path) -> None:
    """The last line stays one, and as short as somebody can read it."""
    body = f"""\
enable_testing()
foreach(name "two\nlines" b c d e f g h i j k l)
    add_test(NAME "${{name}}" COMMAND sh -c "echo >>ready; exec sleep {mark}")
endforeach()
"""
    project = write_project(tmp_path / "demo", body)
    ready = project / "build/dev/ready"
    process = start("test", "-j", "12", cwd=project, stdout=-1, stderr=-1)
    wait_until(lambda: ready.exists() and len(ready.read_bytes()) == 12)
    assert stopped(process) == (
        1,
        f"{MARK}stopped by SIGTERM; still running: "
        "'two\\nlines', b, c, d, e, f, g, h, i, j and 2 more",
    )


def test_stopped_with_all_lines(start: Start, mark: str, tmp_path: Path) -> None:
    """The lines of CTest say already which test was running."""
    project = waiting_project(tmp_path / "demo", mark)
    process = start("test", "--verbose", cwd=project, stdout=-1, stderr=-1)
    wait_until((project / "build/dev/ready").exists)
    assert stopped(process) == (1, f"{MARK}stopped by SIGTERM")


def test_stopped_after_the_last_test(start: Start, mark: str, tmp_path: Path) -> None:
    """CTest runs a script of the project then, which waits."""
    body = f"""\
enable_testing()
add_test(NAME io COMMAND true)
file(WRITE ${{CMAKE_BINARY_DIR}}/CTestCustom.cmake
    "set(CTEST_CUSTOM_POST_TEST \\"sh ${{CMAKE_SOURCE_DIR}}/server.sh {mark}\\")\\n")
"""
    project = write_project(tmp_path / "demo", body, files={"server.sh": SERVER})
    process = start("test", cwd=project, stdout=-1, stderr=-1)
    wait_until((project / "build/dev/ready").exists)
    assert stopped(process) == (1, f"{MARK}stopped by SIGTERM")


@pytest.mark.parametrize("count", [1, 8], ids=["of CMake", "of a test"])
def test_a_reader_that_takes_a_few_lines(
    count: int, start: Start, mark: str, tmp_path: Path
) -> None:
    """As in `devflow4qt test | head -1`: the run ends, although `net` would wait."""
    project = waiting_project(tmp_path / "demo", mark, LOUD)
    process = start("test", cwd=project, stdout=subprocess.PIPE, stderr=-1)
    assert process.stdout is not None
    with subprocess.Popen(
        ["head", "-n", str(count)], stdin=process.stdout, stdout=subprocess.PIPE
    ) as head:
        process.stdout.close()  # now only `head` can read it
        lines = head.communicate(timeout=LIMIT_S)[0].splitlines()
    assert len(lines) == count
    errors = process.communicate(timeout=LIMIT_S)[1]
    assert (process.returncode, marked(mark)) == (1, [])
    assert b"Traceback" not in errors


def test_an_output_that_is_full(start: Start, mark: str, tmp_path: Path) -> None:
    project = waiting_project(tmp_path / "demo", mark)
    with Path("/dev/full").open("wb") as full:
        process = start("test", cwd=project, stdout=full.fileno(), stderr=-1)
        errors = process.communicate(timeout=LIMIT_S)[1].decode()
    assert (process.returncode, marked(mark)) == (1, [])
    assert errors.splitlines()[-1] == (
        f"{MARK}cannot write to standard output: No space left on device; "
        "make room, or lead it to another place"
    )

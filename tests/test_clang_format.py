"""clang-format as `format` uses it: its settings, its results and what it refuses."""

import os
import shlex
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import clang_format
from devflow4qt.clang_format import ClangFormat
from devflow4qt.formatters import Refusal, Result
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import NoAnswerError
from devflow4qt.programs import CLANG_FORMAT, Program, find_programs
from devflow4qt.sources import Group, Language, LeftOut, Selection
from tests.samples import CYRILLIC
from tests.support import lock, snapshot, write_pyproject

LLVM: Final = "BasedOnStyle: LLVM\n"
# One file with other widths for the two languages.
BOTH_LANGUAGES: Final = (
    "---\nLanguage: Cpp\nIndentWidth: 2\nAllowShortFunctionsOnASingleLine: None\n"
    "---\nLanguage: C\nIndentWidth: 8\nAllowShortFunctionsOnASingleLine: None\n...\n"
)
UNFORMATTED: Final = b"int   a ;\n"
FORMATTED: Final = b"int a;\n"
NOTHING_GIVEN: Final = (
    "clang-format gives nothing for it, as for a file that .clang-format-ignore names"
)
# A limit that the real program never reaches, and that a test can wait for.
SHORT_LIMIT: Final = 3.0  # seconds


@pytest.fixture
def project(tmp_path: Path) -> Path:
    # The space shows whether a printed command quotes its paths.
    folder = tmp_path / "the project"
    folder.mkdir()
    return folder


@pytest.fixture
def formatter(programs: Mapping[str, Program]) -> ClangFormat:
    return ClangFormat(programs[CLANG_FORMAT], Output())


def write(path: Path, content: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        content = content.encode()
    path.write_bytes(content)
    return path


def group(settings: Path, *files: Path, language: Language = Language.CXX) -> Group:
    return Group(settings, language, files)


def changed(result: Result) -> dict[Path, bytes]:
    return {change.original.path: change.content for change in result.changes}


def stand_in(tmp_path: Path, script: str) -> ClangFormat:
    """Return a formatter whose program is this shell script."""
    program = write(tmp_path / "stand-in/clang-format", f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)
    return ClangFormat(Program(CLANG_FORMAT, "23.1.8", program, "devflow4qt"), Output())


def pasted(line: str, folder: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", "-c", line], cwd=folder, capture_output=True, text=True, check=False
    )


# --- Settings


def test_each_language_has_its_section(formatter: ClangFormat, project: Path) -> None:
    settings = write(project / ".clang-format", BOTH_LANGUAGES)
    source = b"int f(void) {\nreturn 1;\n}\n"
    c = write(project / "a.c", source)
    cxx = write(project / "a.cpp", source)
    groups = (
        group(settings, c, language=Language.C),
        group(settings, cxx),
    )
    assert formatter.check(groups) == Selection(groups)
    result = formatter.format(groups)
    assert changed(result) == {
        c: b"int f(void) {\n        return 1;\n}\n",
        cxx: b"int f(void) {\n  return 1;\n}\n",
    }
    assert (result.looked_at, result.refusals, result.left_out) == (2, (), ())


def test_headers_of_a_project_only_in_c(formatter: ClangFormat, project: Path) -> None:
    """Nothing in their names says C, and settings only for C count for them too."""
    settings = write(project / ".clang-format", "Language: C\n")
    header = write(project / "a.h", b"int f(void) {\nreturn 1;\n}\n")
    groups = (group(settings, header),)
    assert formatter.check(groups) == Selection(groups)
    assert changed(formatter.format(groups)) == {header: b"int f(void) { return 1; }\n"}


@pytest.mark.parametrize("name", [".clang-format", "_clang-format"])
def test_settings_that_switch_the_format_off(
    name: str,
    formatter: ClangFormat,
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    on = write(project / name, LLVM)
    off = write(project / "third_party" / name, "DisableFormat: true\n")
    ours = group(on, write(project / "a.cpp", UNFORMATTED))
    theirs = write(project / "third_party/b.cpp", UNFORMATTED)
    assert formatter.check((group(off, theirs), ours)) == Selection(
        (ours,), (LeftOut(f"its {name} has DisableFormat: true", (theirs,)),)
    )
    assert capsys.readouterr() == ("", "")


def test_the_format_switched_off_for_one_language(
    formatter: ClangFormat, project: Path
) -> None:
    settings = write(
        project / ".clang-format",
        "---\nLanguage: Cpp\n---\nLanguage: C\nDisableFormat: true\n...\n",
    )
    c = group(settings, project / "a.c", language=Language.C)
    cxx = group(settings, project / "a.cpp")
    assert formatter.check((c, cxx)) == Selection(
        (cxx,),
        (LeftOut("its .clang-format has DisableFormat: true", (project / "a.c",)),),
    )


def test_an_unknown_key(
    formatter: ClangFormat,
    programs: Mapping[str, Program],
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = write(project / "src/.clang-format", "Nonsense: 1\n")
    with pytest.raises(ToolError) as error:
        formatter.check((group(settings, project / "src/a.cpp"),))
    assert error.value.status == Status.WRONG
    assert str(error.value) == (
        f"clang-format 23.1.8 does not accept {settings}; correct what is reported "
        "above, or choose another version: name clang-format in the group dev of "
        "pyproject.toml, and run uv lock"
    )
    out, err = capsys.readouterr()
    line, *message = err.splitlines()
    assert out == ""
    assumed = shlex.quote(f"--assume-filename={project}/src/file.cpp")
    assert line == f"{programs[CLANG_FORMAT].path} --dump-config {assumed}"
    assert message == [
        f"{settings}:1:1: error: unknown key 'Nonsense'",
        "Nonsense: 1",
        "^~~~~~~~",
        f"Error reading {settings}: Invalid argument",
    ]
    again = pasted(line, project)
    assert (again.returncode, again.stdout) == (1, "")
    assert again.stderr.splitlines() == message


def test_settings_that_inherit_those_above(
    formatter: ClangFormat, project: Path
) -> None:
    write(project / ".clang-format", "IndentWidth: 8\n")
    settings = write(
        project / "src/.clang-format",
        "BasedOnStyle: InheritParentConfig\nAllowShortFunctionsOnASingleLine: None\n",
    )
    source = write(project / "src/a.cpp", "int f() {\nreturn 1;\n}\n")
    groups = (group(settings, source),)
    assert formatter.check(groups) == Selection(groups)
    assert changed(formatter.format(groups)) == {
        source: b"int f() {\n        return 1;\n}\n"
    }


# --- Results


def test_only_what_changes_is_a_change(formatter: ClangFormat, project: Path) -> None:
    settings = write(project / ".clang-format", LLVM)
    done = write(project / "done.cpp", FORMATTED)
    empty = write(project / "empty.cpp", b"")
    wanted = write(project / "wanted.cpp", UNFORMATTED)
    result = formatter.format((group(settings, done, empty, wanted),))
    assert changed(result) == {wanted: FORMATTED}
    assert result.changes[0].original.content == UNFORMATTED
    assert result == Result(3, result.changes)


@pytest.mark.parametrize("absolute", [False, True], ids=["relative", "absolute"])
def test_an_ignored_file_is_left_out(
    absolute: bool, formatter: ClangFormat, project: Path
) -> None:
    settings = write(project / ".clang-format", LLVM)
    pattern = f"{project}/src/table.cpp" if absolute else "src/table.cpp"
    write(project / ".clang-format-ignore", f"{pattern}\n")
    table = write(project / "src/table.cpp", UNFORMATTED)
    other = write(project / "src/other.cpp", UNFORMATTED)
    result = formatter.format((group(settings, other, table),))
    assert changed(result) == {other: FORMATTED}
    assert result.left_out == (LeftOut(NOTHING_GIVEN, (table,)),)
    assert (result.looked_at, result.refusals) == (1, ())


def test_a_file_with_only_spaces_keeps_them(
    formatter: ClangFormat, project: Path
) -> None:
    settings = write(project / ".clang-format", LLVM)
    # With a line end clang-format gives one; without it, nothing at all.
    spaces = write(project / "spaces.cpp", "    ")
    result = formatter.format((group(settings, spaces),))
    assert result == Result(0, left_out=(LeftOut(NOTHING_GIVEN, (spaces,)),))


def test_line_ends_and_bytes_stay(
    formatter: ClangFormat, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LC_ALL", "C")
    settings = write(project / ".clang-format", LLVM)
    mark = b"\xef\xbb\xbf"
    comment = f"// {CYRILLIC} ".encode() + b"\xff"
    source = write(
        project / "a.cpp", mark + b"int   a ;  " + comment + b"\r\nint   b ;\r\n"
    )
    result = formatter.format((group(settings, source),))
    assert changed(result) == {source: mark + b"int a; " + comment + b"\r\nint b;\r\n"}


def test_unusual_names(formatter: ClangFormat, project: Path) -> None:
    settings = write(project / ".clang-format", LLVM)
    names = ("-a.cpp", "@a.cpp", "a\nb.cpp", os.fsdecode(b"a\xff.cpp"), "a[1] b.cpp")
    files = [write(project / name, UNFORMATTED) for name in names]
    result = formatter.format((group(settings, *files),))
    assert changed(result) == dict.fromkeys(files, FORMATTED)
    assert result.refusals == ()


def test_the_order_of_the_results(tmp_path: Path, project: Path) -> None:
    """The first file is done last, and still comes first."""
    formatter = stand_in(
        tmp_path, 'case "$2" in */c.cpp) sleep 0.5 ;; esac\necho "of $2"'
    )
    c, a, b = (write(project / name, UNFORMATTED) for name in ("c.cpp", "a.c", "b.h"))
    result = formatter.format(
        (
            group(project / ".clang-format", c),
            group(project / ".clang-format", a, language=Language.C),
            group(project / "x/.clang-format", b),
        )
    )
    assert [change.original.path for change in result.changes] == [c, a, b]
    assert [change.content for change in result.changes] == [
        f"of {path}\n".encode() for path in (c, a, b)
    ]


def test_the_project_is_not_written(formatter: ClangFormat, project: Path) -> None:
    settings = write(project / ".clang-format", "Language: Cpp\n")
    write(project / ".clang-format-ignore", "ignored.cpp\n")
    files = [
        write(project / name, content)
        for name, content in (
            ("a.cpp", UNFORMATTED),
            ("ignored.cpp", UNFORMATTED),
            ("objc.h", "@interface A\n@end\n"),
        )
    ]
    before = snapshot(project)
    groups = formatter.check((group(settings, *files),)).groups
    result = formatter.format(groups)
    assert (len(result.changes), len(result.left_out)) == (1, 2)
    assert snapshot(project) == before


# --- What is refused


def test_a_header_with_objective_c(formatter: ClangFormat, project: Path) -> None:
    """Such as one for macOS, in a project whose settings are only for C++."""
    settings = write(project / ".clang-format", "Language: Cpp\n")
    header = write(project / "a.h", "@interface A\n@end\n")
    other = write(project / "b.h", UNFORMATTED)
    groups = (group(settings, header, other),)
    assert formatter.check(groups) == Selection(groups)
    result = formatter.format(groups)
    reason = "its settings have no section for Objective-C"
    assert result == Result(1, result.changes, left_out=(LeftOut(reason, (header,)),))
    assert changed(result) == {other: FORMATTED}


def test_a_file_that_cannot_be_read(formatter: ClangFormat, project: Path) -> None:
    settings = write(project / ".clang-format", LLVM)
    gone = project / "gone.cpp"
    other = write(project / "other.cpp", UNFORMATTED)
    result = formatter.format((group(settings, gone, other),))
    assert result.refusals == (Refusal(gone, "No such file or directory"),)
    assert changed(result) == {other: FORMATTED}
    assert result.looked_at == 2


def test_a_program_that_is_killed(tmp_path: Path, project: Path) -> None:
    formatter = stand_in(tmp_path, "kill -KILL $$")
    source = write(project / "a.cpp", UNFORMATTED)
    result = formatter.format((group(project / ".clang-format", source),))
    line = f"{tmp_path}/stand-in/clang-format -- {shlex.quote(str(source))}"
    message = "clang-format ended with status 137 and no message"
    assert result == Result(1, refusals=(Refusal(source, message, line),))


def test_a_program_that_gives_no_answer(
    programs: Mapping[str, Program],
    tmp_path: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(clang_format, "_LIMIT", SHORT_LIMIT)
    real = shlex.quote(str(programs[CLANG_FORMAT].path))
    formatter = stand_in(
        tmp_path,
        f'case "$2" in */slow.cpp) exec sleep 600 ;; esac\nexec {real} "$@"',
    )
    settings = write(project / ".clang-format", LLVM)
    slow = write(project / "slow.cpp", UNFORMATTED)
    other = write(project / "other.cpp", UNFORMATTED)
    result = formatter.format((group(settings, slow, other),))
    line = f"{tmp_path}/stand-in/clang-format -- {shlex.quote(str(slow))}"
    message = "clang-format gave no answer within 3 seconds; try it again"
    assert result.refusals == (Refusal(slow, message, line),)
    assert changed(result) == {other: FORMATTED}
    assert result.looked_at == 2


def test_no_answer_about_the_settings(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(clang_format, "_LIMIT", SHORT_LIMIT)
    formatter = stand_in(tmp_path, "exec sleep 600")
    with pytest.raises(NoAnswerError) as error:
        formatter.check((group(project / ".clang-format", project / "a.cpp"),))
    assert str(error.value) == (
        "clang-format gave no answer within 3 seconds; try it again"
    )


@pytest.mark.parametrize("step", ["check", "format"])
def test_a_program_that_cannot_be_started(
    step: str, tmp_path: Path, project: Path
) -> None:
    program = write(tmp_path / "clang-format", "#!/bin/sh\n")  # may not be started
    formatter = ClangFormat(
        Program(CLANG_FORMAT, "23.1.8", program, "devflow4qt"), Output()
    )
    source = write(project / "a.cpp", UNFORMATTED)
    groups = (group(project / ".clang-format", source),)
    with pytest.raises(ToolError) as error:
        getattr(formatter, step)(groups)
    assert str(error.value) == (
        f"cannot start {program}: Permission denied; make sure that this program is "
        "there and can be started"
    )
    assert error.value.status == Status.FAILED


# --- A version of the project


def test_the_oldest_version(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first one with a wheel for Python 3.12, which a project can fix."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    project = tmp_path / "locked"  # its name is that of the project for uv
    write_pyproject(project, '"clang-format==6.0.1"')
    lock(project)
    program = find_programs((CLANG_FORMAT,), project, Output())[CLANG_FORMAT]
    formatter = ClangFormat(program, Output())
    settings = write(project / ".clang-format", LLVM)
    off = write(project / "off/.clang-format", "DisableFormat: true\n")
    source = write(project / "@a.cpp", UNFORMATTED)
    ours = group(settings, source)
    selection = formatter.check((ours, group(off, project / "off/b.cpp")))
    assert selection.groups == (ours,)
    assert changed(formatter.format(selection.groups)) == {source: FORMATTED}
    unknown = write(project / "bad/.clang-format", "Nonsense: 1\n")
    with pytest.raises(ToolError) as error:
        formatter.check((group(unknown, project / "bad/a.cpp"),))
    assert error.value.status == Status.WRONG

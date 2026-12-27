"""clang-format as `format` uses it: its settings, its results and what it refuses."""

import os
import shlex
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import IO, Final

import pytest

from devflow4qt import clang_format, formatters
from devflow4qt.clang_format import ClangFormat
from devflow4qt.formatters import Refusal, Result
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import QUESTION_LIMIT, Command, NoAnswerError, ask_bytes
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
CHANGED: Final = "it has changed meanwhile; run the command again"
NO_SECTION: Final = (
    "clang-format sees a language in it for which its .clang-format has no section, such "
    "as Objective-C in a header"
)
NOTHING_GIVEN: Final = (
    "clang-format gives nothing for it, as for a file that .clang-format-ignore names"
)
SHORT_LIMIT: Final = 0.5  # seconds, only for a program that gives no answer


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


def stand_in(tmp_path: Path, script: str, version: str = "23.1.8") -> ClangFormat:
    """Return a formatter whose program is this shell script.

    It gets the path of a file as `$file`, also when it reads the content at its input, and
    accepts all settings.
    """
    program = write(
        tmp_path / "stand-in/clang-format",
        "#!/bin/sh\n"
        'case "$*" in *--dump-config*) exit ;; esac\n'
        "for file; do :; done\n"
        "file=${file#--assume-filename=}\n"
        f"{script}\n",
    )
    program.chmod(0o755)
    return ClangFormat(Program(CLANG_FORMAT, version, program, "devflow4qt"), Output())


def run(formatter: ClangFormat, *groups: Group) -> Result:
    """Do both steps of a run, with settings that count."""
    selection = formatter.check(groups)
    assert selection == Selection(groups)
    return formatter.format(selection.groups)


def pasted_line(tmp_path: Path, settings: Path, file: Path) -> str:
    """Return the line that shows a message of the stand-in again."""
    style = shlex.quote(f"--style=file:{settings}")
    return f"{tmp_path}/stand-in/clang-format {style} -- {shlex.quote(str(file))}"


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
    result = run(
        formatter, group(settings, c, language=Language.C), group(settings, cxx)
    )
    assert changed(result) == {
        c: b"int f(void) {\n        return 1;\n}\n",
        cxx: b"int f(void) {\n  return 1;\n}\n",
    }
    assert (result.looked_at, result.refusals, result.left_out) == (2, (), ())


def test_headers_of_a_project_only_in_c(formatter: ClangFormat, project: Path) -> None:
    """Nothing in their names says C, and settings only for C count for them too."""
    settings = write(project / ".clang-format", "Language: C\n")
    header = write(project / "a.h", b"int f(void) {\nreturn 1;\n}\n")
    assert changed(run(formatter, group(settings, header))) == {
        header: b"int f(void) { return 1; }\n"
    }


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
    style = shlex.quote(f"--style=file:{settings}")
    assumed = shlex.quote(f"--assume-filename={project}/src/file.cpp")
    assert line == f"{programs[CLANG_FORMAT].path} {style} --dump-config {assumed}"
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
    assert changed(run(formatter, group(settings, source))) == {
        source: b"int f() {\n        return 1;\n}\n"
    }


def test_a_language_without_settings(formatter: ClangFormat, project: Path) -> None:
    """Such as a test in C++ in a project whose settings are only for C."""
    settings = write(project / ".clang-format", "Language: C\n")
    c = write(project / "a.c", UNFORMATTED)
    cxx = write(project / "test.cpp", UNFORMATTED)
    result = run(
        formatter, group(settings, c, language=Language.C), group(settings, cxx)
    )
    assert result == Result(1, result.changes, left_out=(LeftOut(NO_SECTION, (cxx,)),))
    assert changed(result) == {c: FORMATTED}


@pytest.mark.parametrize(
    ("name", "text", "language"),
    [
        ("a.h", "@interface A\n@end\n", "Cpp"),
        ("a.cpp", "int   a ;\n", "ObjC"),
    ],
    ids=["header", "whole group"],
)
def test_a_language_that_inherited_settings_do_not_have(
    name: str, text: str, language: str, formatter: ClangFormat, project: Path
) -> None:
    """clang-format says it in other words then, and names those that it has read."""
    write(project / ".clang-format", f"Language: {language}\n")
    settings = write(
        project / "mac/.clang-format",
        "BasedOnStyle: InheritParentConfig\nColumnLimit: 120\n",
    )
    source = write(project / "mac" / name, text)
    result = run(formatter, group(settings, source))
    assert result == Result(0, left_out=(LeftOut(NO_SECTION, (source,)),))


@pytest.mark.parametrize("step", ["check", "format"])
def test_a_language_that_an_old_version_does_not_find(
    step: str, tmp_path: Path, project: Path
) -> None:
    """It looks for the settings itself, and has these words for it, as version 11 does."""
    settings = project / ".clang-format"
    message = "Configuration file(s) do(es) not support Objective-C: "
    formatter = stand_in(
        tmp_path, f"echo '{message}{settings}' >&2; exit 1", "13.0.1.1"
    )
    if step == "check":
        program = tmp_path / "stand-in/clang-format"
        text = program.read_text(encoding="utf-8")
        write(program, text.replace("*--dump-config*", "none"))
    header = write(project / "a.h", "@interface A\n@end\n")
    result = run(formatter, group(settings, header))
    assert result == Result(0, left_out=(LeftOut(NO_SECTION, (header,)),))


def test_settings_above_those_of_the_project(
    formatter: ClangFormat, project: Path
) -> None:
    """clang-format itself would go on to those of a home folder, which nobody meant."""
    write(project.parent / ".clang-format", LLVM)
    settings = write(project / ".clang-format", "Language: Cpp\n")
    header = write(project / "a.h", "@interface A\n@end\nint   a ;\n")
    result = run(formatter, group(settings, header))
    assert result == Result(0, left_out=(LeftOut(NO_SECTION, (header,)),))


@pytest.mark.parametrize(
    ("version", "is_named"),
    [("9.0.0", False), ("13.0.1.1", False), ("14.0.0", True), ("23.1.8", True)],
)
def test_versions_that_can_be_told_the_settings(
    version: str, is_named: bool, tmp_path: Path, project: Path
) -> None:
    log = tmp_path / "log"
    formatter = stand_in(tmp_path, f'echo "$*" >>"{log}"; echo new', version)
    source = write(project / "a.cpp", UNFORMATTED)
    settings = project / ".clang-format"
    style = f"--style=file:{settings} " if is_named else ""
    assert changed(run(formatter, group(settings, source))) == {source: b"new\n"}
    assert log.read_text(encoding="utf-8").splitlines() == [
        f"{style}-- {source}",
        f"{style}--assume-filename={source}",
    ]


# --- Results


def test_only_what_changes_is_a_change(formatter: ClangFormat, project: Path) -> None:
    settings = write(project / ".clang-format", LLVM)
    done = write(project / "done.cpp", FORMATTED)
    empty = write(project / "empty.cpp", b"")
    wanted = write(project / "wanted.cpp", UNFORMATTED)
    result = run(formatter, group(settings, done, empty, wanted))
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
    result = run(formatter, group(settings, other, table))
    assert changed(result) == {other: FORMATTED}
    assert result.left_out == (LeftOut(NOTHING_GIVEN, (table,)),)
    assert (result.looked_at, result.refusals) == (1, ())


def test_a_file_with_only_spaces_keeps_them(
    formatter: ClangFormat, project: Path
) -> None:
    settings = write(project / ".clang-format", LLVM)
    # With a line end clang-format gives one; without it, nothing at all.
    spaces = write(project / "spaces.cpp", "    ")
    result = run(formatter, group(settings, spaces))
    assert result == Result(0, left_out=(LeftOut(NOTHING_GIVEN, (spaces,)),))


def test_a_file_that_is_emptied_meanwhile(tmp_path: Path, project: Path) -> None:
    """An editor can do so before it writes, and nobody has ignored this file."""
    formatter = stand_in(tmp_path, ': > "$file"')
    source = write(project / "a.cpp", UNFORMATTED)
    result = run(formatter, group(project / ".clang-format", source))
    assert result == Result(1, refusals=(Refusal(source, CHANGED),))


def test_another_file_that_was_there_for_a_moment(
    programs: Mapping[str, Program], tmp_path: Path, project: Path
) -> None:
    """Such as by two switches of the branch: its content may not get into this one.

    Nothing of the file itself tells it, because only its folder was moved.
    """
    src, others, aside = (project / name for name in ("src", "others", "aside"))
    formatter = stand_in(
        tmp_path,
        f"mv '{src}' '{aside}' && mv '{others}' '{src}'\n"
        f"'{programs[CLANG_FORMAT].path}' \"$@\"\n"
        f"mv '{src}' '{others}' && mv '{aside}' '{src}'",
    )
    settings = write(project / ".clang-format", LLVM)
    source = write(src / "a.cpp", UNFORMATTED)
    write(others / "a.cpp", "int   of_others ;\n")
    result = run(formatter, group(settings, source))
    assert result == Result(1, refusals=(Refusal(source, CHANGED),))
    assert source.read_bytes() == UNFORMATTED


def test_no_room_for_a_copy(
    formatter: ClangFormat,
    tmp_path: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = write(project / ".clang-format", LLVM)
    ours = group(settings, write(project / "a.cpp", UNFORMATTED))
    groups = formatter.check((ours,)).groups
    with monkeypatch.context() as patch:  # pytest needs such a place too
        patch.setattr("tempfile.tempdir", str(tmp_path / "none"))
        with pytest.raises(ToolError) as error:
            formatter.format(groups)
    assert (error.value.status, str(error.value)) == (
        Status.FAILED,
        f"cannot write into the temporary folder {tmp_path}/none: No such file or "
        "directory; make room there, or set TMPDIR to another folder",
    )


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
    result = run(formatter, group(settings, source))
    assert changed(result) == {source: mark + b"int a; " + comment + b"\r\nint b;\r\n"}


def test_unusual_names(formatter: ClangFormat, project: Path) -> None:
    settings = write(project / ".clang-format", LLVM)
    names = ("-a.cpp", "@a.cpp", "a\nb.cpp", os.fsdecode(b"a\xff.cpp"), "a[1] b.cpp")
    files = [write(project / name, UNFORMATTED) for name in names]
    result = run(formatter, group(settings, *files))
    assert changed(result) == dict.fromkeys(files, FORMATTED)
    assert result.refusals == ()


def test_the_order_of_the_results(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first file is done last, and still comes first."""
    monkeypatch.setattr(formatters, "_processors", lambda: 2)
    done = tmp_path / "b is done"
    formatter = stand_in(
        tmp_path,
        f'case "$file" in */c.cpp) while [ ! -e "{done}" ]; do sleep 0.01; done ;; '
        f'*/b.h) : > "{done}" ;; esac\necho "of $file"',
    )
    names = ("c.cpp", "a.c", "x/b.h")
    c, a, b = (write(project / name, UNFORMATTED) for name in names)
    result = run(
        formatter,
        group(project / ".clang-format", c),
        group(project / ".clang-format", a, language=Language.C),
        group(project / "x/.clang-format", b),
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
    result = run(formatter, group(settings, header, other))
    left_out = (LeftOut(NO_SECTION, (header,)),)
    assert result == Result(1, result.changes, left_out=left_out)
    assert changed(result) == {other: FORMATTED}


def test_a_file_that_cannot_be_read(formatter: ClangFormat, project: Path) -> None:
    settings = write(project / ".clang-format", LLVM)
    gone = project / "gone.cpp"
    other = write(project / "other.cpp", UNFORMATTED)
    result = run(formatter, group(settings, gone, other))
    assert result.refusals == (Refusal(gone, "No such file or directory"),)
    assert changed(result) == {other: FORMATTED}
    assert result.looked_at == 2


def test_a_program_that_is_killed(tmp_path: Path, project: Path) -> None:
    formatter = stand_in(tmp_path, "kill -KILL $$")
    source = write(project / "a.cpp", UNFORMATTED)
    settings = project / ".clang-format"
    result = run(formatter, group(settings, source))
    line = pasted_line(tmp_path, settings, source)
    message = "clang-format ended with status 137 and no message"
    assert result == Result(1, refusals=(Refusal(source, message, line),))


@pytest.mark.parametrize("option", ["", "--assume-filename="], ids=["file", "copy"])
def test_a_program_that_gives_no_answer(
    option: str,
    programs: Mapping[str, Program],
    tmp_path: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = write(project / ".clang-format", LLVM)
    slow = write(project / "slow.cpp", UNFORMATTED)
    other = write(project / "other.cpp", UNFORMATTED)
    real = shlex.quote(str(programs[CLANG_FORMAT].path))
    formatter = stand_in(
        tmp_path,
        f"for last; do :; done\n[ \"$last\" = '{option}{slow}' ] && exec sleep 600\n"
        f'exec {real} "$@"',
    )

    def ask(
        command: Command, *, limit: float, stdin: IO[bytes] | int = subprocess.DEVNULL
    ) -> subprocess.CompletedProcess[bytes]:
        """Wait less for the slow file: the real program can need longer than that."""
        assert limit == QUESTION_LIMIT
        is_slow = command.args[-1] == f"{option}{slow}"
        limit = SHORT_LIMIT if is_slow else limit
        return ask_bytes(command, limit=limit, stdin=stdin)

    monkeypatch.setattr(clang_format, "ask_bytes", ask)
    result = run(formatter, group(settings, slow, other))
    line = pasted_line(tmp_path, settings, slow)
    message = "clang-format gave no answer within 0.5 seconds; try it again"
    assert result.refusals == (Refusal(slow, message, line),)
    assert changed(result) == {other: FORMATTED}
    assert result.looked_at == 2


def test_no_answer_about_the_settings(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(clang_format, "_LIMIT", SHORT_LIMIT)
    formatter = stand_in(tmp_path, "")
    write(tmp_path / "stand-in/clang-format", "#!/bin/sh\nexec sleep 600\n")
    with pytest.raises(NoAnswerError) as error:
        formatter.check((group(project / ".clang-format", project / "a.cpp"),))
    assert str(error.value) == (
        "clang-format gave no answer within 0.5 seconds; try it again"
    )


@pytest.mark.parametrize("step", ["check", "format"])
def test_a_program_that_cannot_be_started(
    step: str, tmp_path: Path, project: Path
) -> None:
    formatter = stand_in(tmp_path, "")
    program = tmp_path / "stand-in/clang-format"
    source = write(project / "a.cpp", UNFORMATTED)
    groups = (group(project / ".clang-format", source),)
    if step == "format":
        formatter.check(groups)
    program.chmod(0o644)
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

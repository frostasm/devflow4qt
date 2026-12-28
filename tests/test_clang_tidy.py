"""clang-tidy as `check` uses it: its settings, its options, its command, its output."""

import json
import os
import re
import shlex
import signal
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.clang_tidy import Answer, ClangTidy, Finding, Settings, read_answer
from devflow4qt.compile_commands import (
    COPY_FOLDER,
    options_to_ask,
    read_entries,
    write_copy,
)
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import Command, ask_bytes
from devflow4qt.programs import CLANG_TIDY, Program
from tests.samples import CYRILLIC
from tests.support import not_as_root, paste

NULLPTR: Final = "modernize-use-nullptr"
CHECKS: Final = f"Checks: '-*,{NULLPTR}'\n"
# Something that this check finds.
ZERO: Final = "int *{name}() {{ return 0; }}\n"
# The same with the finding corrected.
CORRECTED: Final = "int *{name}() {{ return nullptr; }}\n"
SETTINGS: Final = ".clang-tidy"
FOLDER: Final = Path("/p/build")

# What 23.1.8 has said, with shorter paths. Its standard error was empty.
TEXT_OF_23: Final = """\
/p/build/gen/a.moc:1:29: error: use nullptr [modernize-use-nullptr,-warnings-as-errors]
    1 | inline int *made() { return 0; }
      |                             ^
      |                             nullptr
/p/src/x/../../include/a.h:5:29: error: use nullptr [modernize-use-nullptr,-warnings-as-errors]
    5 | inline int *head() { return 0; }
      |                             ^
      |                             nullptr
/p/src/x/a.cpp:14:34: error: Dereference of null pointer (loaded from variable 'p') [clang-analyzer-core.NullDereference,-warnings-as-errors]
   14 | int h(int *p) { if (!p) { return *p; } return 0; }
      |                                  ^~
/p/src/x/a.cpp:14:21: note: Assuming 'p' is null
   14 | int h(int *p) { if (!p) { return *p; } return 0; }
      |                     ^~
"""
# What 18.1.3 has said with `WarningsAsErrors: 'cppcoreguidelines-*'`.
TEXT_OF_18: Final = """\
warning: optimization level '-O9' is not supported; using '-O3' instead [clang-diagnostic-invalid-command-line-argument]
../include/rel.h:1:28: warning: use nullptr [modernize-use-nullptr]
    1 | inline int *rel() { return 0; }
      |                            ^
      |                            nullptr
/p/src/rel.cpp:3:23: error:  is a magic number; consider replacing it with a named constant [cppcoreguidelines-avoid-magic-numbers,readability-magic-numbers,-warnings-as-errors]
    3 | int k() { return 22; }
      |                  ^
"""
ERRORS_OF_18: Final = "8 warnings generated.\n"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    # The space shows whether a printed command quotes its paths.
    folder = tmp_path / "the project"
    folder.mkdir()
    return folder


@pytest.fixture
def tidy(programs: Mapping[str, Program], project: Path) -> ClangTidy:
    return ClangTidy(programs[CLANG_TIDY], project, Output())


def write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def said(
    out: str, err: str = "", status: int = 1
) -> subprocess.CompletedProcess[bytes]:
    """Return what clang-tidy could have said."""
    texts = (text.encode(errors="surrogateescape") for text in (out, err))
    return subprocess.CompletedProcess((CLANG_TIDY,), status, *texts)


def settings_of(path: Path, *, errors: bool = False, headers: bool = False) -> Settings:
    return Settings(
        path,
        has_checks=True,
        names_errors=errors,
        names_headers=headers,
        names_header_filter=("HeaderFilterRegex",) if headers else (),
    )


def compiled(project: Path, source: Path, *options: str) -> Path:
    """Return the folder with the commands of a build of one source, as `check` has it."""
    build = project / "build"
    write(build / "a.o", "")
    compiler = "gcc" if source.suffix == ".c" else "g++"
    entry = {
        "directory": str(build),
        "file": str(source),
        "arguments": [compiler, *options, "-o", "a.o", "-c", str(source)],
    }
    write(build / "compile_commands.json", json.dumps([entry]))
    return build


def look(
    tidy: ClangTidy, settings: Path, source: Path, *options: str
) -> tuple[Answer, set[str]]:
    """Look at a source as `check` does it; return the answer and the refused options."""
    build = compiled(settings.parent, source, *options)
    entries = read_entries(build)
    refused = tidy.refused_options(options_to_ask(entries))
    write_copy(entries, refused, build / COPY_FOLDER)
    command = tidy.command(source, tidy.read_settings(settings), build / COPY_FOLDER)
    return read_answer(ask_bytes(command), build), refused


def places(answer: Answer) -> list[tuple[Path, str, str, bool]]:
    return [
        (each.path, each.place, each.check, each.is_error) for each in answer.findings
    ]


# --- Settings


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ("HeaderFilterRegex: 'app/.*'\n", ("HeaderFilterRegex",)),
        ("ExcludeHeaderFilterRegex: 'x/.*'\n", ("ExcludeHeaderFilterRegex",)),
        (
            "ExcludeHeaderFilterRegex: 'x/.*'\nHeaderFilterRegex: 'app/.*'\n",
            ("HeaderFilterRegex", "ExcludeHeaderFilterRegex"),
        ),
        ("ExcludeHeaderFilterRegex: ''\n", ()),
    ],
)
def test_the_filters_of_headers_that_the_settings_name(
    filters: str, expected: tuple[str, ...], tidy: ClangTidy, project: Path
) -> None:
    settings = write(project / SETTINGS, f"{CHECKS}{filters}")
    read = tidy.read_settings(settings)
    assert read.names_header_filter == expected
    assert read.names_headers == ("HeaderFilterRegex" in expected)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (CHECKS, (True, False, False)),
        ("Checks: '-*'\n", (False, False, False)),
        # In these two clang-tidy itself sees no check, and does not begin.
        ("", (False, False, False)),
        ("Checks: '-*,clang-diagnostic-*'\n", (False, False, False)),
        (f"{CHECKS}WarningsAsErrors: 'bugprone-*'\n", (True, True, False)),
        (f"{CHECKS}WarningsAsErrors: ''\n", (True, False, False)),
        (f"{CHECKS}HeaderFilterRegex: 'src/app/.*'\n", (True, False, True)),
        # What `--dump-config` of 18 and of 23 writes without a filter.
        (f"{CHECKS}HeaderFilterRegex: ''\n", (True, False, False)),
        (f"{CHECKS}HeaderFilterRegex: '.*'\n", (True, False, False)),
        # A text in another value that looks like a key of its own.
        (f"{CHECKS}User: |\n  x\n  WarningsAsErrors: y\n", (True, False, False)),
    ],
)
def test_what_the_settings_say(
    content: str,
    expected: tuple[bool, bool, bool],
    tidy: ClangTidy,
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = write(project / SETTINGS, content)
    filters = ("HeaderFilterRegex",) if expected[2] else ()
    read = Settings(settings, *expected, names_header_filter=filters)
    assert tidy.read_settings(settings) == read
    assert capsys.readouterr() == ("", "")


def test_settings_of_a_folder(tidy: ClangTidy, project: Path) -> None:
    write(project / SETTINGS, f"{CHECKS}WarningsAsErrors: '*'\n")
    inner = write(project / "src" / SETTINGS, "Checks: 'bugprone-*'\n")
    assert tidy.read_settings(inner) == settings_of(inner)
    write(inner, "InheritParentConfig: true\nHeaderFilterRegex: 'a.h'\n")
    assert tidy.read_settings(inner) == settings_of(inner, errors=True, headers=True)


def refusal(tidy: ClangTidy, settings: Path) -> ToolError:
    with pytest.raises(ToolError) as error:
        tidy.read_settings(settings)
    assert error.value.status == Status.WRONG
    return error.value


def not_accepted(settings: Path) -> str:
    return (
        f"clang-tidy 23.1.8 does not accept {settings}; correct what is reported "
        "above, or choose another version: name clang-tidy in the group dev of "
        "pyproject.toml, and run uv lock"
    )


def test_an_unknown_key(
    tidy: ClangTidy,
    programs: Mapping[str, Program],
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = write(project / "src" / SETTINGS, "Checkz: '-*'\n")
    assert str(refusal(tidy, settings)) == not_accepted(settings)
    out, err = capsys.readouterr()
    line, *message = err.splitlines()
    assert out == ""
    assumed = shlex.quote(f"{project}/src/file.cpp")
    assert line == f"{programs[CLANG_TIDY].path} --dump-config {assumed} --"
    assert message == [
        f"{settings}:1:1: error: unknown key 'Checkz'",
        "Checkz: '-*'",
        "^~~~~~",
        f"Error parsing {settings}: Invalid argument",
    ]


def test_an_error_in_the_settings_above(tidy: ClangTidy, project: Path) -> None:
    """The message names the file with the error, not the one that inherits it."""
    above = write(project / SETTINGS, "Checks: [\n")
    inner = write(project / "src" / SETTINGS, "InheritParentConfig: true\n")
    assert str(refusal(tidy, inner)) == not_accepted(above)


@not_as_root
def test_settings_that_nobody_may_read(tidy: ClangTidy, project: Path) -> None:
    settings = write(project / SETTINGS, CHECKS)
    settings.chmod(0)
    assert str(refusal(tidy, settings)) == not_accepted(settings)


WRONG_VALUE: Final = (
    "invalid configuration value 'maybe' for option "
    "'bugprone-argument-comment.StrictMode'; expected a bool"
)


@pytest.mark.parametrize(
    ("more", "head", "tail"),
    [
        ("", "warning", ""),
        ("WarningsAsErrors: '*'\n", "error", ",-warnings-as-errors"),
    ],
)
def test_a_value_that_a_check_does_not_take(
    more: str,
    head: str,
    tail: str,
    *,
    tidy: ClangTidy,
    programs: Mapping[str, Program],
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """clang-tidy itself only warns, and goes on with another value."""
    settings = write(
        project / SETTINGS,
        "Checks: '-*,bugprone-argument-comment'\n"
        f"CheckOptions:\n  bugprone-argument-comment.StrictMode: maybe\n{more}",
    )
    assert str(refusal(tidy, settings)) == not_accepted(settings)
    out, err = capsys.readouterr()
    assert (out, err.splitlines()) == (
        "",
        [
            f"{programs[CLANG_TIDY].path} {shlex.quote(f'--config-file={settings}')} "
            "--quiet --use-color=false /dev/null -- -x c++",
            f"{head}: {WRONG_VALUE} [clang-tidy-config{tail}]",
        ],
    )


def test_names_that_this_version_does_not_know(
    tidy: ClangTidy, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = write(
        project / SETTINGS,
        "Checks: '-*,modernize-use-nulptr,bugprone-*'\n"
        "CheckOptions:\n  bugprone-argument-comment.StrictMod: 1\n",
    )
    assert tidy.read_settings(settings).unknown == (
        f"{settings}: unknown check 'modernize-use-nulptr'; "
        "did you mean 'modernize-use-nullptr'",
        f"{settings}: unknown check option 'bugprone-argument-comment.StrictMod'; "
        "did you mean 'bugprone-argument-comment.StrictMode'",
    )
    assert capsys.readouterr() == ("", "")


# --- Options that clang refuses


def test_no_option_to_ask_about(tmp_path: Path) -> None:
    """Then no program starts."""
    program = Program(CLANG_TIDY, "23.1.8", tmp_path / "none", "devflow4qt")
    assert ClangTidy(program, tmp_path, Output()).refused_options([]) == set()


def test_the_options_that_clang_refuses(tidy: ClangTidy) -> None:
    refused = {
        *("-fno-canonical-system-headers", "-fmodule-mapper=/it's/a b", "-gctf"),
        "-fanalyzer",  # did you mean '-Xanalyzer'?
        "-flto=2",  # unsupported argument '2' to option '-flto='
        "-mpreferred-stack-boundary=4",
    }
    taken = ("-fno-gcse", "-fPIC", "-g", "-ggdb3", "-mavx", "-fno-exceptions")
    assert tidy.refused_options([*refused, *taken]) == refused


def test_an_option_that_hides_another_one(tidy: ClangTidy) -> None:
    """clang looks only at the last `-flto=`, and at the next one without it."""
    options = ["-flto=3", "-flto=2"]
    assert tidy.refused_options(options) == set(options)


def test_an_option_with_a_wrong_value_stays(tidy: ClangTidy) -> None:
    """Without `-march=` clang would see another program, so this source has to fail."""
    assert tidy.refused_options(["-march=blub", "-fvisibility=blub"]) == set()


# --- The command


def command_of(*names: str, settings: Settings) -> Command:
    program = Program(CLANG_TIDY, "23.1.8", Path("/x/clang-tidy"), "devflow4qt")
    commands = Path("/p/build/clang-tidy")
    tidy = ClangTidy(program, Path("/p"), Output())
    return tidy.command(Path("/p/src/a.cpp"), settings, commands, names)


START: Final = (
    *("/x/clang-tidy", "-p", "/p/build/clang-tidy"),
    *("--quiet", "--use-color=false"),
)


def test_the_command_for_a_source() -> None:
    assert command_of(settings=settings_of(Path("/p/.clang-tidy"))) == Command(
        (*START, "--warnings-as-errors=*", "--header-filter=.*", "/p/src/a.cpp"),
        Path("/p"),
    )


def test_the_command_keeps_what_the_settings_name() -> None:
    settings = settings_of(Path("/p/.clang-tidy"), errors=True, headers=True)
    assert command_of(settings=settings) == Command(
        (*START, "/p/src/a.cpp"), Path("/p")
    )


def test_the_command_for_the_findings_of_a_source() -> None:
    settings = settings_of(Path("/p/.clang-tidy"), errors=True, headers=True)
    names = ("../a.h", "/p/src/a.cpp", f'/p/{CYRILLIC} "b.h', "../a.h")
    assert command_of(*names, settings=settings).args == (
        *START,
        '--line-filter=[{"name": "/p/src/a.cpp"}, {"name": "../a.h"}, '
        f'{{"name": "/p/{CYRILLIC} \\"b.h"}}]',
        "/p/src/a.cpp",
    )


# --- The answer


def test_findings_of_23() -> None:
    answer = read_answer(said(TEXT_OF_23), FOLDER)
    lines = TEXT_OF_23.splitlines()
    assert answer == Answer(
        (
            Finding(
                *(Path("/p/build/gen/a.moc"), "1:29", "use nullptr", NULLPTR),
                is_error=True,
                block="\n".join(lines[:4]),
                name="gen/a.moc",
            ),
            Finding(
                *(Path("/p/include/a.h"), "5:29", "use nullptr", NULLPTR),
                is_error=True,
                block="\n".join(lines[4:8]),
                name="/p/src/x/../../include/a.h",
            ),
            Finding(
                *(Path("/p/src/x/a.cpp"), "14:34"),
                "Dereference of null pointer (loaded from variable 'p')",
                "clang-analyzer-core.NullDereference",
                is_error=True,
                block="\n".join(lines[8:]),
                name="/p/src/x/a.cpp",
                notes=((Path("/p/src/x/a.cpp"), 14),),
            ),
        )
    )


def test_findings_of_18() -> None:
    """A warning about the command line has no place, and nobody can correct it there."""
    answer = read_answer(said(TEXT_OF_18, ERRORS_OF_18), FOLDER)
    lines = TEXT_OF_18.splitlines()
    assert answer == Answer(
        (
            Finding(
                *(Path("/p/include/rel.h"), "1:28", "use nullptr", NULLPTR),
                is_error=False,
                block="\n".join(lines[1:5]),
                name="../include/rel.h",
            ),
            Finding(
                *(Path("/p/src/rel.cpp"), "3:23"),
                " is a magic number; consider replacing it with a named constant",
                "cppcoreguidelines-avoid-magic-numbers,readability-magic-numbers",
                is_error=True,
                block="\n".join(lines[5:]),
                name="/p/src/rel.cpp",
            ),
        )
    )


# What 23.1.8 has said, with shorter paths: notes in other files, by a name from the
# folder of the command, of a macro, and lines of code that look like a note or a finding.
NOTES_OF_23: Final = """\
/p/src/a.cpp:7:5: warning: 's' used after it was moved [bugprone-use-after-move]
    7 |     s.size(); // /p/x.cpp:1:2: note: not a note
      |     ^
/p/src/a.cpp:6:31: note: move occurred here
    6 |     take(std::move(s)); // /p/x.cpp:1:2: warning: not a finding [x]
      |                               ^
/p/src/a.cpp:12:12: warning: Division by zero [clang-analyzer-core.DivideZero]
   12 |     return DIVIDE(1,
      |            ^
../inc/m.h:1:27: note: expanded from macro 'DIVIDE'
    1 | #define DIVIDE(a, b) ((a) / (b))
      |                       ~~~~^~~~~
/p/src/a.cpp:11:13: note: Calling 'zero'
   11 |     int z = zero(); // warning: not a finding [x]
      |             ^~~~~~
note: this one has no place
../inc/m.h:2:21: note: Returning zero
    2 | inline int zero() { return 0; }
      |                     ^~~~~~~~
"""
# The same from 15, which shows a line of code as it is, without its number.
NOTES_OF_15: Final = """\
/p/src/a.cpp:7:5: warning: 's' used after it was moved [bugprone-use-after-move]
    s.size(); // /p/x.cpp:1:2: note: not a note
    ^
/p/src/a.cpp:6:31: note: move occurred here
    take(std::move(s)); // /p/x.cpp:1:2: warning: not a finding [x]
                              ^
/p/src/a.cpp:12:12: warning: Division by zero [clang-analyzer-core.DivideZero]
    return DIVIDE(1,
           ^
/p/build/../inc/m.h:1:27: note: expanded from macro 'DIVIDE'
#define DIVIDE(a, b) ((a) / (b))
                      ~~~~^~~~~
/p/src/a.cpp:11:13: note: Calling 'zero'
    int z = zero(); // warning: not a finding [x]
            ^~~~~~
note: this one has no place
/p/build/../inc/m.h:2:21: note: Returning zero
inline int zero() { return 0; }
                    ^~~~~~~~
"""


@pytest.mark.parametrize("text", [NOTES_OF_23, NOTES_OF_15], ids=["23", "15"])
def test_the_places_of_the_notes(text: str) -> None:
    answer = read_answer(said(text, status=0), FOLDER)
    source, header = Path("/p/src/a.cpp"), Path("/p/inc/m.h")
    assert [(each.path, each.line, each.notes) for each in answer.findings] == [
        (source, 7, ((source, 6),)),
        (source, 12, ((header, 1), (source, 11), (header, 2))),
    ]
    lines = text.splitlines()
    assert [each.block for each in answer.findings] == [
        "\n".join(lines[:6]),
        "\n".join(lines[6:]),
    ]
    assert (answer.errors, answer.rest) == ((), "")


def test_a_note_behind_a_link(tmp_path: Path) -> None:
    header = write(tmp_path / "include/a.h", "")
    (tmp_path / "link").symlink_to("include")
    text = (
        f"/p/a.cpp:1:2: warning: use nullptr [{NULLPTR}]\n"
        f"{tmp_path}/link/a.h:3:4: note: here\n"
    )
    (finding,) = read_answer(said(text, status=0), FOLDER).findings
    assert finding.notes == ((header, 3),)


def test_a_finding_of_two_sources() -> None:
    """The same one, although only one source calls it an error, by another path."""
    first, second = (
        read_answer(said(f"{line}\n", status=status), FOLDER).findings[0]
        for line, status in (
            (f"/p/src/../a.h:1:2: warning: use nullptr [{NULLPTR}]", 0),
            (f"../a.h:1:2: error: use nullptr [{NULLPTR},-warnings-as-errors]", 1),
        )
    )
    assert first.key == second.key
    assert (first.is_error, second.is_error) == (False, True)
    for other in (
        second._replace(path=Path("/p/b.h")),
        second._replace(place="1:3"),
        second._replace(text="use NULL"),
        second._replace(check="modernize"),
    ):
        assert other.key != first.key


def test_a_name_below_the_folder_of_the_command() -> None:
    """15 prints the whole path, but `--line-filter` compares the one of the command."""
    line = f"/p/build/../include/rel.h:1:2: warning: use nullptr [{NULLPTR}]\n"
    (finding,) = read_answer(said(line, status=0), FOLDER).findings
    assert (finding.path, finding.name) == (
        Path("/p/include/rel.h"),
        "../include/rel.h",
    )


def test_a_finding_behind_a_link(tmp_path: Path) -> None:
    header = write(tmp_path / "include/a.h", "")
    (tmp_path / "link").symlink_to("include")
    line = f"{tmp_path}/link/a.h:1:2: warning: use nullptr [{NULLPTR}]\n"
    (finding,) = read_answer(said(line, status=0), FOLDER).findings
    assert (finding.path, finding.name) == (header, f"{tmp_path}/link/a.h")


def test_a_name_that_is_no_text() -> None:
    name = os.fsdecode(b"/p/\xff.cpp")
    line = f"{name}:1:2: warning: use nullptr [{NULLPTR}]\n"
    (finding,) = read_answer(said(line, status=0), FOLDER).findings
    assert (finding.path, finding.name) == (Path(name), name)


def test_nothing_found() -> None:
    assert read_answer(said("", ERRORS_OF_18, status=0), FOLDER) == Answer()


@pytest.mark.parametrize("status", [0, 1])
def test_an_error_of_clang_with_a_place(status: int) -> None:
    """It fails the step in every file, also in one that does not count."""
    error = (
        "/usr/include/x.h:1:10: error: 'none.h' file not found [clang-diagnostic-error]\n"
        '    1 | #include "none.h"\n'
        "      |          ^~~~~~~~"
    )
    text = f"/p/a.cpp:3:19: warning: use nullptr [{NULLPTR}]\n{error}\n"
    answer = read_answer(
        said(text, "Error while processing /p/a.cpp.\n", status), FOLDER
    )
    assert places(answer) == [(Path("/p/a.cpp"), "3:19", NULLPTR, False)]
    assert answer.errors == (error,)


def test_an_error_of_clang_without_a_place() -> None:
    """It fails the step beside a finding in a file that does not count."""
    error = (
        "error: unknown target CPU 'blub' [clang-diagnostic-error]\n"
        "note: valid target CPU values are: nocona, core2"
    )
    finding = f"/p/build/a.moc:1:29: error: use nullptr [{NULLPTR},-warnings-as-errors]"
    answer = read_answer(said(f"{error}\n{finding}\n"), FOLDER)
    assert places(answer) == [(Path("/p/build/a.moc"), "1:29", NULLPTR, True)]
    assert answer.errors == (error,)


def test_a_warning_about_the_command_line() -> None:
    """With `--warnings-as-errors=*` it is an error, and explains the status."""
    line = (
        "error: optimization level '-O9' is not supported; using '-O3' instead "
        "[clang-diagnostic-invalid-command-line-argument,-warnings-as-errors]\n"
    )
    assert read_answer(said(line), FOLDER) == Answer()


def test_a_status_that_no_line_explains() -> None:
    error = "Error: no checks enabled."
    assert read_answer(said("", f"{error}\n"), FOLDER) == Answer(
        errors=(f"{error}\nclang-tidy ended with status 1",)
    )
    warning = f"/p/a.cpp:3:19: warning: use nullptr [{NULLPTR}]\n"
    answer = read_answer(said(warning), FOLDER)
    assert len(answer.findings) == 1
    assert answer.errors == ("clang-tidy ended with status 1",)


@pytest.mark.parametrize(("status", "shown"), [(2, 2), (-signal.SIGSEGV, 139)])
def test_a_status_that_no_finding_explains(status: int, shown: int) -> None:
    answer = read_answer(said(TEXT_OF_23, "Stack dump:\n", status), FOLDER)
    assert len(answer.findings) == 3
    assert answer.errors == (f"Stack dump:\nclang-tidy ended with status {shown}",)


def test_settings_that_have_become_wrong() -> None:
    """clang-tidy then goes on with other settings, and may end with 0."""
    text = "/p/.clang-tidy:1:1: error: unknown key 'Checkz'\nError parsing /p/.clang-tidy: x"
    assert read_answer(said("", f"{text}\n", status=0), FOLDER) == Answer(
        errors=(text,)
    )


@pytest.mark.parametrize(
    "line",
    [
        f"warning: {WRONG_VALUE} [clang-tidy-config]",
        f"error: {WRONG_VALUE} [clang-tidy-config,-warnings-as-errors]",
    ],
)
def test_a_wrong_value_that_only_the_run_shows(line: str) -> None:
    """The check has used another value than the project wants."""
    status = 1 if line.startswith("error") else 0
    assert read_answer(said(f"{line}\n", status=status), FOLDER) == Answer(
        errors=(line,)
    )


@pytest.mark.parametrize(
    "message",
    [
        "Error while trying to load a compilation database:\n"
        "json-compilation-database: Expected array.\nRunning without flags.",
        "Skipping /p/a.cpp. Compile command not found.",
    ],
    ids=["no commands", "none for the source"],
)
def test_a_source_that_was_not_read_with_its_command(message: str) -> None:
    """clang-tidy ends with 0 then; so do 18 and 23."""
    answer = read_answer(said("", f"{message}\n{ERRORS_OF_18}", status=0), FOLDER)
    assert answer == Answer(errors=(f"{message}\n{ERRORS_OF_18}".rstrip(),))


def test_lines_that_nobody_knows() -> None:
    text = f"Something new:\n  two\n/p/a.cpp:3:19: warning: use nullptr [{NULLPTR}]\n"
    answer = read_answer(said(text, status=0), FOLDER)
    assert answer.rest == "Something new:\n  two"
    assert len(answer.findings) == 1


def test_a_line_break_that_is_none_for_clang() -> None:
    """A form feed in a line of code does not end this line."""
    block = f"/p/a.cpp:3:19: warning: use nullptr [{NULLPTR}]\n    3 | \f int *a = 0;"
    answer = read_answer(said(f"{block}\n", status=0), FOLDER)
    assert [finding.block for finding in answer.findings] == [block]


# --- The program itself


def test_a_source_and_its_headers(tidy: ClangTidy, project: Path) -> None:
    settings = write(project / SETTINGS, CHECKS)
    near = write(project / "include/near.h", ZERO.format(name="near"))
    far = write(project / "include/far.h", ZERO.format(name="far"))
    made = write(project / "build/a.moc", ZERO.format(name="made"))
    source = write(
        project / "src/a.cpp",
        '#include "../include/near.h"\n#include "far.h"\n#include "a.moc"\n'
        + ZERO.format(name="a"),
    )
    # Relative to the folder of the build, as a project can write it.
    options = ("-I../include", f"-I{project}/build")
    answer, _ = look(tidy, settings, source, *options)
    assert answer.errors == ()
    assert sorted(places(answer)) == [
        (made, "1:22", NULLPTR, True),
        (far, "1:21", NULLPTR, True),
        (near, "1:22", NULLPTR, True),
        (source, "4:19", NULLPTR, True),
    ]
    names = {finding.path: finding.name for finding in answer.findings}
    assert names == {
        made: "a.moc",
        far: "../include/far.h",
        near: f"{project}/src/../include/near.h",
        source: str(source),
    }


def test_the_notes_of_a_real_finding(tidy: ClangTidy, project: Path) -> None:
    check = "clang-analyzer-core.DivideZero"
    settings = write(project / SETTINGS, f"Checks: '-*,{check}'\n")
    header = write(
        project / "include/m.h",
        "#define DIVIDE(a, b) ((a) / (b))\ninline int zero() { return 0; }\n",
    )
    source = write(
        project / "a.cpp",
        '#include "m.h"\n'
        "int g() {\n"
        "  int z = zero(); // /p/x.cpp:1:2: note: not a note\n"
        "  return DIVIDE(1, z);\n"
        "}\n",
    )
    answer, _ = look(tidy, settings, source, "-I../include")
    assert answer.errors == ()
    (finding,) = answer.findings
    assert (finding.path, finding.line) == (source, 4)
    assert finding.notes == (
        (header, 1),  # the macro at the finding
        (source, 3),  # the call of zero()
        (header, 2),  # it returns zero
        (source, 3),  # back
        (source, 3),  # z gets it
        (source, 4),  # the division
        (header, 1),  # the macro there
    )


def test_only_the_headers_that_the_settings_name(
    tidy: ClangTidy, project: Path
) -> None:
    settings = write(project / SETTINGS, f"{CHECKS}HeaderFilterRegex: 'app/.*'\n")
    ours = write(project / "app/a.h", ZERO.format(name="ours"))
    write(project / "vendor/b.h", ZERO.format(name="theirs"))
    text = '#include "app/a.h"\n#include "vendor/b.h"\n'
    source = write(project / "a.cpp", text)
    answer, _ = look(tidy, settings, source)
    assert answer.errors == ()
    assert places(answer) == [(ours, "1:22", NULLPTR, True)]


def test_only_the_errors_that_the_settings_name(tidy: ClangTidy, project: Path) -> None:
    check = "readability-else-after-return"
    settings = write(
        project / SETTINGS,
        f"Checks: '-*,{NULLPTR},{check}'\nWarningsAsErrors: {check}\n",
    )
    code = "int b(int c) {\n  if (c)\n    return 1;\n  else\n    return 2;\n}\n"
    source = write(project / "a.cpp", ZERO.format(name="a") + code)
    answer, _ = look(tidy, settings, source)
    assert answer.errors == ()
    assert places(answer) == [
        (source, "1:19", NULLPTR, False),
        (source, "5:3", check, True),
    ]


def test_options_that_only_gcc_knows(tidy: ClangTidy, project: Path) -> None:
    """A clean source stays clean, also when the project looks at warnings of clang."""
    settings = write(project / SETTINGS, f"Checks: '-*,clang-diagnostic-*,{NULLPTR}'\n")
    source = write(project / "a.cpp", CORRECTED.format(name="a"))
    refused = {"-fno-canonical-system-headers", "-flto=2"}
    options = (
        *("-Werror", "-Wall", "-Wduplicated-cond", "-Werror=logical-op", "-O9"),
        *(*sorted(refused), "-fno-gcse", "-static-libgcc"),
    )
    assert look(tidy, settings, source, *options) == (Answer(), refused)


def test_warnings_that_the_build_switches_off(tidy: ClangTidy, project: Path) -> None:
    """The settings of clang-tidy say what counts, and not `-w` of the compiler."""
    check = "clang-diagnostic-unused-variable"
    settings = write(project / SETTINGS, f"Checks: '-*,clang-diagnostic-*,{NULLPTR}'\n")
    source = write(project / "a.cpp", "void a() { int b; }\n")
    answer, _ = look(tidy, settings, source, "-Wall", "-w")
    assert places(answer) == [(source, "1:16", check, True)]


def test_a_precompiled_header_of_gcc(tidy: ClangTidy, project: Path) -> None:
    """A source gets a header only from there, as with `target_precompile_headers()`."""
    settings = write(project / SETTINGS, f"Checks: '-*,clang-diagnostic-*,{NULLPTR}'\n")
    header = write(project / "build/pch.hxx", "#pragma once\n#include <vector>\n")
    subprocess.run(
        ["g++", "-x", "c++-header", header, "-o", f"{header}.gch"], check=True
    )
    source = write(project / "a.cpp", "int size(std::vector<int> &v);\n")
    options = ("-Winvalid-pch", "-include", str(header))
    assert look(tidy, settings, source, *options) == (Answer(), set())


@pytest.mark.parametrize(
    ("commands", "message"),
    [
        (None, "Error while trying to load a compilation database:"),
        ("[]", "Skipping {source}. Compile command not found."),
    ],
)
def test_commands_that_are_gone(
    commands: str | None, message: str, tidy: ClangTidy, project: Path
) -> None:
    settings = write(project / SETTINGS, CHECKS)
    source = write(project / "a.cpp", CORRECTED.format(name="a"))
    if commands is not None:
        write(project / COPY_FOLDER / "compile_commands.json", commands)
    command = tidy.command(source, tidy.read_settings(settings), project / COPY_FOLDER)
    given = ask_bytes(command)
    assert given.returncode == 0
    (error,) = read_answer(given, project).errors
    assert error.splitlines()[0] == message.format(source=source)


def test_a_source_in_c(tidy: ClangTidy, project: Path) -> None:
    check = "misc-unused-parameters"
    settings = write(project / SETTINGS, f"Checks: '-*,{check}'\n")
    source = write(project / "a.c", "int new(int class) { return 1; }\n")
    answer, _ = look(tidy, settings, source, "-std=gnu11")
    assert answer.errors == ()
    assert places(answer) == [(source, "1:13", check, True)]


def test_a_source_that_clang_does_not_understand(
    tidy: ClangTidy, project: Path
) -> None:
    settings = write(project / SETTINGS, f"{CHECKS}WarningsAsErrors: 'bugprone-*'\n")
    source = write(project / "a.cpp", "int a = none;\n")
    answer, _ = look(tidy, settings, source)
    assert answer.findings == ()
    (error,) = answer.errors
    assert error.splitlines()[0] == (
        f"{source}:1:9: error: use of undeclared identifier 'none' "
        "[clang-diagnostic-error]"
    )


def test_an_unknown_processor(tidy: ClangTidy, project: Path) -> None:
    settings = write(project / SETTINGS, CHECKS)
    source = write(project / "a.cpp", CORRECTED.format(name="a"))
    answer, refused = look(tidy, settings, source, "-march=blub")
    assert (answer.findings, refused) == ((), set())
    assert [error.splitlines()[0] for error in answer.errors] == [
        "error: unknown target CPU 'blub' [clang-diagnostic-error]"
    ]


def test_a_crash(tidy: ClangTidy, project: Path) -> None:
    settings = write(project / SETTINGS, CHECKS)
    source = write(project / "a.cpp", "#pragma clang __debug crash\n")
    answer, _ = look(tidy, settings, source)
    assert answer.findings == ()
    (error,) = answer.errors
    first, *_, last = error.splitlines()
    assert first.startswith("PLEASE submit a bug report")
    # The signal depends on the processor.
    assert re.fullmatch(r"clang-tidy ended with status 1\d\d", last)


def test_the_command_for_the_user(tidy: ClangTidy, project: Path) -> None:
    """It ends with 0 when the findings that count are gone, and not before.

    What stands in a generated file stays there for ever, and does not count.
    """
    # Without `clang-diagnostic-*` clang would say nothing about `-O9`.
    checks = f"Checks: '-*,clang-diagnostic-*,{NULLPTR}'\n"
    settings = write(project / SETTINGS, checks)
    header = write(project / "include/a.h", ZERO.format(name="head"))
    write(project / "build/a.moc", ZERO.format(name="made"))
    text = '#include "a.h"\n#include "a.moc"\n'
    source = write(project / "src/a.cpp", text + ZERO.format(name="a"))
    options = ("-I../include", f"-I{project}/build", "-O9", "-static-libgcc")
    answer, _ = look(tidy, settings, source, *options)
    names = [each.name for each in answer.findings if each.path in (header, source)]
    commands = project / "build" / COPY_FOLDER
    line = tidy.command(source, settings_of(settings), commands, names).text()

    write(source, text + CORRECTED.format(name="a"))
    with pytest.raises(subprocess.CalledProcessError) as error:
        paste([line], project)
    assert error.value.returncode == 1
    found = f"../include/a.h:1:22: error: use nullptr [{NULLPTR},-warnings-as-errors]"
    assert error.value.stdout.splitlines()[0] == found

    write(header, CORRECTED.format(name="head"))
    paste([line], project)

    write(source, f"{text}int a = none;\n")
    with pytest.raises(subprocess.CalledProcessError):
        paste([line], project)

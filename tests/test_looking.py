"""The look of clang-tidy at sources, and which of its findings count.

`test_analyzing.py` covers what `check` does with it. Here are the findings that a command
chooses besides.
"""

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.build_choice import Build
from devflow4qt.clang_tidy import ClangTidy, Finding
from devflow4qt.compile_commands import COPY_FOLDER, Entry
from devflow4qt.looking import Look, SettingsFiles, write_commands
from devflow4qt.output import Output
from devflow4qt.programs import CLANG_TIDY, Program
from tests.support import notices

SETTINGS: Final = ".clang-tidy"
NULLPTR: Final = "modernize-use-nullptr"
NULL_CHECK: Final = "clang-analyzer-core.NullDereference"
ERROR: Final = f"error: use nullptr [{NULLPTR},-warnings-as-errors]"
# Two findings of the first check, one in each line.
TWO_ZEROS: Final = "int *first() { return 0; }\nint *second() { return 0; }\n"
BUILD: Final = Path("build")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "the project"
    folder.mkdir()
    return folder


@pytest.fixture
def tidy(programs: Mapping[str, Program], project: Path) -> ClangTidy:
    return ClangTidy(programs[CLANG_TIDY], project, Output())


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def entries_of(project: Path, sources: list[Path], *options: str) -> list[Entry]:
    """Return how a build in the folder `build` compiles sources; it makes this folder."""
    build = project / BUILD
    build.mkdir()
    return [
        Entry(
            source,
            build,
            ("g++", *options, "-c", str(source), "-o", f"{source.stem}.o"),
            build / f"{source.stem}.o",
        )
        for source in sources
    ]


def look_at(
    tidy: ClangTidy,
    project: Path,
    sources: list[Path],
    files: set[Path],
    counts: Callable[[Finding], bool],
    *,
    checks: str = NULLPTR,
) -> Look:
    """Look at sources as a command does it, with a copy of the commands of a build."""
    settings_file = write(project / SETTINGS, f"Checks: '-*,{checks}'\n")
    entries = entries_of(project, sources)
    write_commands(tidy, entries, project / BUILD / COPY_FOLDER, Output())
    output = Output()
    look = Look(
        SettingsFiles(tidy, output),
        dict.fromkeys(sources, settings_file),
        files,
        Build(project, BUILD),
        output,
        counts=counts,
    )
    look.at(entries, jobs=2, lock=None)
    return look


def heads(text: str) -> list[str]:
    """Return the first line of each finding, without its notes and lines of code."""
    return [line for line in text.splitlines() if ": error: " in line]


@pytest.mark.parametrize(
    ("options", "said"),
    [
        (
            ("-flto=2", "-fno-canonical-system-headers", "-O2"),
            [
                "clang does not know these options of the build, so clang-tidy works "
                "without them: -flto and -fno-canonical-system-headers"
            ],
        ),
        (("-O2",), []),
    ],
    ids=["refused", "all known"],
)
def test_the_copy_of_the_commands(
    options: tuple[str, ...],
    said: list[str],
    tidy: ClangTidy,
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    entries = entries_of(project, [project / "a.cpp"], *options)
    folder = project / BUILD / COPY_FOLDER
    write_commands(tidy, entries, folder, Output())
    assert notices(capsys.readouterr().err) == said
    (written,) = json.loads((folder / "compile_commands.json").read_bytes())
    assert written["arguments"][:3] == ["g++", "-O2", "-c"]


def test_only_what_counts_is_shown_and_kept(
    tidy: ClangTidy, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write(project / "a.cpp", TWO_ZEROS)
    look = look_at(
        tidy,
        project,
        [source],
        {source},
        lambda finding: finding.place.startswith("2:"),
    )
    out, err = capsys.readouterr()
    assert heads(out) == [f"{source}:2:24: {ERROR}"]
    assert err == ""
    assert list(look.checks.values()) == [NULLPTR]
    assert list(look.errors.values()) == [(source, str(source))]
    assert (look.count, look.unread) == (1, [])


def test_nothing_is_asked_about_what_does_not_count_for_check(
    tidy: ClangTidy, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project / "other.h", "inline int *other() { return 0; }\n")
    source = write(project / "a.cpp", '#include "other.h"\nint *a() { return 0; }\n')
    asked = list[Path]()

    def counts(finding: Finding) -> bool:
        asked.append(finding.path)
        return True

    look_at(tidy, project, [source], {source}, counts)
    assert asked == [source]
    assert heads(capsys.readouterr().out) == [f"{source}:2:19: {ERROR}"]


def test_an_error_of_clang_counts_whatever_is_chosen(
    tidy: ClangTidy, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write(project / "a.cpp", "int *a() { return 0; }\nint b = none;\n")
    look = look_at(tidy, project, [source], {source}, lambda _: False)
    out, err = capsys.readouterr()
    assert out == ""
    assert look.unread == [source]
    assert (look.checks, look.errors) == ({}, {})
    assert f"{source}:2:9: error: use of undeclared identifier 'none'" in err


def test_a_finding_that_counts_only_from_the_second_source(
    tidy: ClangTidy, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The choice comes before a finding that is there twice is left out."""
    header = write(project / "h.h", "inline int value(int *p) {\n  return *p;\n}\n")
    first, second = (
        write(
            project / f"{name}.cpp",
            f'#include "h.h"\nint {name}() {{ return value(nullptr); }}\n',
        )
        for name in "ab"
    )
    look = look_at(
        tidy,
        project,
        [first, second],
        {header, first, second},
        lambda finding: str(second) in finding.block,
        checks=NULL_CHECK,
    )
    out = capsys.readouterr().out
    assert heads(out) == [
        f"{header}:2:10: error: Dereference of null pointer (loaded from variable 'p') "
        f"[{NULL_CHECK},-warnings-as-errors]"
    ]
    assert f"{second}:2:" in out
    assert str(first) not in out
    ((source, name),) = look.errors.values()
    assert (source, list(look.checks.values())) == (second, [NULL_CHECK])
    assert Path(name).name == "h.h"

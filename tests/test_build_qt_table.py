"""The Qt of a build folder, in combinations that PICT has chosen.

`data/qt.pict` says what the columns of `data/qt.tsv` mean and how the table is made.
"""

import csv
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import CACHE, read_cache
from devflow4qt.programs import Program
from devflow4qt.record import read_record
from tests import rules
from tests.support import (
    BROKEN,
    ISOLATED,
    PREFIXES,
    STEP,
    Result,
    cmake_lines,
    fake_qt,
    packages,
    plain_cmake,
    snapshot,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]
type Row = Mapping[str, str]

TABLE: Final = Path(__file__).parent / "data/qt.tsv"
PARAMETERS: Final = (
    "FOLDER",
    "NAMER",
    "NAMED",
    "CALLER",
    "SEARCH",
    "NEED",
    "MODULE",
)

VERSIONS: Final = {"a": "6.8.3", "twin": "6.8.3", "b": "6.10.1"}
PACKAGES: Final = Path("lib/cmake")  # the folder of the packages in a Qt
PACKAGE: Final = PACKAGES / "Qt6"  # the folder of Qt6Config.cmake
# The folders that have the Qt `a`, or none, and keep it: they are not new.
WITH_A: Final = ("plain_a", "tool_a", "no_cache")
WITHOUT_A_QT: Final = "tool_none"
PLAIN: Final = ("plain_early", "plain_late")
# What the failed run of the tool was given, by the folder that it has left.
FAILED_WITH: Final = {
    "tried": "nothing",
    "tried_option": "option",
    "tried_dir": "d_dir",
    "tried_prefix": "d_prefix",
}
# The version that is asked for, and how.
NEEDS: Final = {
    "req": ("", " REQUIRED"),
    "opt": ("", " QUIET"),
    "min": (" 6.9", " REQUIRED"),
    "optmin": (" 6.9", " QUIET"),
}
# The words of SAYS that stand in the last line as they are; `accept` is in "did not
# accept", `instead` in "instead of", `preset` in the name of what names the Qt.
REFUSED: Final = ("accept", "instead")
WORDS: Final = (
    *REFUSED,
    "preset",
    "--qt-path",
    "Qt6_DIR",
    "Qt6_ROOT",
    PREFIXES,
)
BUILT_LINE: Final = re.compile(
    r"devflow4qt: built build/dev \(.+\) (?:without Qt 6|with Qt (\S+) in (\S+))"
)

# The Qt that configuring would get, in the last line of a dry run.
FORETOLD_QT: Final = re.compile(
    r" would configure build/dev with Qt (\S+) in (\S+) and then build it;"
)
OPEN_QT: Final = re.compile(
    r"only a real run can find out whether (?:there is a Qt|CMake takes Qt) "
)


def read_table() -> list[Row]:
    with TABLE.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def cases() -> list[pytest.ParameterSet]:
    """Return each row with the values of PICT as its id."""
    return [
        pytest.param(row, id="-".join(row[parameter] for parameter in PARAMETERS))
        for row in read_table()
    ]


def project_text(search: str, need: str, module: str) -> str:
    """Return a project that looks for Qt in this way."""
    version, how = NEEDS[need]
    wanted = f"{how} COMPONENTS Core{' Gui' if module == 'gui' else ''}"
    if search == "plain":
        return f"{ISOLATED}find_package(Qt6{version}{wanted})\n{STEP}"
    # The version stands before NAMES: after it, CMake would take it for a name.
    return (
        f"{ISOLATED}find_package(QT{version} NAMES Qt6 Qt5{wanted})\n"
        f"if(QT_FOUND)\n    find_package(Qt${{QT_VERSION_MAJOR}}{version}{wanted})\nendif()\n"
        f"{STEP}"
    )


@dataclass(frozen=True)
class Setting:
    """The folders of one row."""

    project: Path
    qts: Mapping[str, Path]  # by the word of the table

    @property
    def build(self) -> Path:
        return self.project / "build/dev"

    def environment(self, caller: str) -> dict[str, str]:
        """Return the variables of the caller that lead to a Qt."""
        if caller == "nothing":
            return {}
        kind, name = caller.split("_")
        path = str(self.qts[name])
        if kind == "prefix":
            return {PREFIXES: path}
        return {"Qt6_ROOT": path, "QT_ROOT": path}

    def options(self, namer: str, named: str) -> tuple[str, ...]:
        """Return the arguments that name a Qt."""
        if namer == "option":
            return "--qt-path", str(self.qts[named])
        if namer == "d_dir":
            return (f"-DQt6_DIR={self._package(named)}",)
        if namer == "d_root":
            return (f"-DQt6_ROOT={self.qts[named]}",)
        if namer == "d_prefix":
            return (f"-D{PREFIXES}={self.qts[named]}",)
        return ()

    def write_preset(self, namer: str, named: str) -> None:
        """Write the preset `dev` when one names the Qt."""
        if namer == "preset_dir":
            values = {"cacheVariables": {"Qt6_DIR": str(self._package(named))}}
        elif namer == "preset_prefix":
            values = {"cacheVariables": {PREFIXES: str(self.qts[named])}}
        elif namer == "preset_env":
            paths = f"{self.qts[named]}:$penv{{{PREFIXES}}}"
            values = {"environment": {PREFIXES: paths}}
        else:
            return
        write_presets(self.project, {"name": "dev", **values})

    def _package(self, named: str) -> Path:
        """Return what `Qt6_DIR` gets; the folder without a Qt as it is."""
        folder = self.qts[named]
        return folder if named == "empty" else folder / PACKAGE


def make_setting(root: Path) -> Setting:
    """Write the Qts of the table; only `b` has `Gui`."""
    qts = {
        name: fake_qt(
            root / "qt" / name,
            version,
            ("Core", "CoreTools", *(("Gui",) if name == "b" else ())),
        )
        for name, version in VERSIONS.items()
    }
    qts["link"] = root / "qt/link"
    qts["link"].symlink_to(qts["a"])
    qts["empty"] = root / "qt/empty"
    qts["empty"].mkdir()
    return Setting(root / "demo", qts)


def arrange(
    folder: str,
    search: str,
    setting: Setting,
    tool: Tool,
    programs: Mapping[str, Program],
) -> None:
    """Leave the build folder as the row says, made with the tool or with plain CMake."""
    project = setting.project
    text = project_text(search, "req", "core")
    prefix = setting.environment("prefix_a")
    generator = ("-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}")

    def run_tool(body: str, status: int, namer: str, env: Mapping[str, str]) -> None:
        write_project(project, body)
        options = setting.options(namer, "a")
        run = tool("build", *options, cwd=project, env=env)
        assert run.status == status, run.err

    def run_cmake(body: str, *, fails: bool) -> None:
        write_project(project, body)
        run = plain_cmake(programs, project, *generator, env=prefix)
        assert (run.returncode != 0) == fails, run.stderr

    if folder == "new":
        write_project(project)
    elif folder in FAILED_WITH:
        namer = FAILED_WITH[folder]
        run_tool(text + BROKEN, 1, namer, prefix if namer == "nothing" else {})
    elif folder == "plain_early":
        run_cmake(BROKEN + text, fails=True)
        assert "Qt6_DIR" not in read_cache(setting.build)
    elif folder == "plain_late":
        run_cmake(text + BROKEN, fails=True)
        assert "Qt6_DIR" in read_cache(setting.build)
    elif folder == "plain_a":
        run_cmake(text, fails=False)
    elif folder == WITHOUT_A_QT:
        run_tool(project_text(search, "opt", "core"), 0, "nobody", {})
    else:
        run_tool(text, 0, "nobody", prefix)
        if folder == "no_cache":
            (setting.build / CACHE).unlink()


def taken(setting: Setting) -> set[Path]:
    """Return the folders with the Qt packages of the cache, links resolved."""
    # A NOTFOUND value has no folder.
    return {path.resolve() for path in packages(setting.project) - {Path()}}


def read_bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def check_dry_run(dry: Result, real: Result) -> None:
    """Check that a dry run has said what the real run right after it does."""
    commands = rules.check_dry_run(dry, real, cmake_lines)
    if real.status == 2:
        return
    # A failure is one of configuring, so the real run does not come to the build.
    assert len(commands) == (1 if real.status else 2), real.err
    # Every build here is one of Ninja, so what a dry run cannot know is there.
    if (
        "whether the command that builds ends with -- --quiet" in dry.err
        and not real.status
    ):  # a preset in a new folder
        assert commands[-1].endswith(" -- --quiet"), real.err
    foretold = FORETOLD_QT.search(dry.last)
    # Otherwise it says that this is open.
    assert bool(foretold) != bool(OPEN_QT.search(dry.err)), dry.err
    line = BUILT_LINE.fullmatch(real.last)
    # A folder that has a Qt keeps it, also when the project is built without one.
    if foretold and line and line[1]:
        assert foretold[1] == line[1]
        assert Path(foretold[2]).resolve() == Path(line[2]).resolve()


def check_built(run: Result, qt: str, row: Row, setting: Setting) -> None:
    """Check a run that has built with this Qt, or with none."""
    line = BUILT_LINE.fullmatch(run.last)
    assert run.status == 0, run.err
    assert line, run.err
    version, folder = line.groups()
    record = read_record(setting.build)
    assert record is not None
    assert record.accepted
    kept = "a" if row["FOLDER"] in WITH_A and qt == "none" else qt
    recorded = record.qt and record.qt.cmake_folder.resolve()
    assert recorded == (None if kept == "none" else setting.qts[kept] / PACKAGE)
    if qt == "none":
        assert folder is None, run.last
        return
    assert folder is not None, run.last
    assert (version, Path(folder).resolve()) == (VERSIONS[qt], setting.qts[qt])
    assert taken(setting) == {setting.qts[qt] / PACKAGES}


def check_message(run: Result, row: Row, setting: Setting) -> None:
    """Check that a failure names what SAYS lists."""
    for word in row["SAYS"].split(","):
        name = word.removeprefix("~")
        text = run.err if word.startswith("~") else run.last
        if name in setting.qts:
            paths = [setting.qts[name]]
            if row["NAMED"] == "link" and name == "a":
                paths.append(setting.qts["link"])
            assert any(str(path) in text for path in paths), f"{word}: {run.err}"
        elif word == "rm":
            assert "rm -rf " in run.last, run.err
        else:
            assert word in WORDS, word
            assert word in run.last, f"{word}: {run.err}"


def check_folder_after_failure(
    row: Row,
    setting: Setting,
    before: Mapping[str, tuple[int, bytes]],
    cache: bytes | None,
    record: bytes | None,
) -> None:
    """Check that a failure has left the folder as the design says."""
    build = setting.build
    if row["STATUS"] == "2":
        assert snapshot(setting.project) == before
        return
    after = read_record(build)
    if row["FOLDER"] in WITH_A:
        assert read_bytes(build / "devflow4qt-info.txt") == record
        if "~" in row["SAYS"]:  # CMake has failed with the Qt of the folder
            assert taken(setting) <= {setting.qts["a"] / PACKAGES}
        else:  # the Qt was refused, or none fits: the cache is put back
            assert read_bytes(build / CACHE) == cache
    elif row["FOLDER"] == WITHOUT_A_QT:
        assert after is not None
        assert after.qt is None
    else:
        assert after is not None
        assert not after.accepted
        if row["FOLDER"] not in PLAIN:
            assert after.cache_time == (build / CACHE).stat().st_mtime_ns
            return
        # The folder stays one of plain CMake, after a refusal with its cache of before.
        assert after.cache_time == 0
        if row["SAYS"].startswith(REFUSED):
            assert read_bytes(build / CACHE) == cache


@pytest.mark.parametrize("row", cases())
def test_qt_of_a_build_folder(
    row: Row, tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    setting = make_setting(tmp_path)
    arrange(row["FOLDER"], row["SEARCH"], setting, tool, programs)
    write_project(
        setting.project, project_text(row["SEARCH"], row["NEED"], row["MODULE"])
    )
    setting.write_preset(row["NAMER"], row["NAMED"])
    options = setting.options(row["NAMER"], row["NAMED"])
    env = setting.environment(row["CALLER"])
    before = snapshot(setting.project)
    cache = read_bytes(setting.build / CACHE)
    record = read_bytes(setting.build / "devflow4qt-info.txt")

    dry = tool("build", *options, "--dry-run", cwd=setting.project, env=env)
    assert snapshot(setting.project) == before
    first = tool("build", *options, cwd=setting.project, env=env)
    check_dry_run(dry, first)

    assert first.status == int(row["STATUS"]), first.err
    if first.status == 0:
        check_built(first, row["QT"], row, setting)
    else:
        check_message(first, row, setting)
        check_folder_after_failure(row, setting, before, cache, record)

    again = tool("build", *options, cwd=setting.project, env=env)

    if row["AGAIN"] == "same":
        assert (again.status, again.last) == (first.status, first.last), again.err
        if again.status == 0:
            check_built(again, row["QT"], row, setting)
    else:
        status, _, qt = row["AGAIN"].partition(":")
        assert again.status == int(status), again.err
        if qt:
            check_built(again, qt, row, setting)

"""The general rules of `build`, in combinations of options and projects from PICT.

`data/build.pict` says what the columns of `data/build.tsv` mean and how the table is made,
`rules.py` what has to hold for every row. No result is written by hand.
"""

import csv
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.programs import Program
from tests.rules import (
    NOTES,
    OWN_VARIABLE,
    SECRET,
    SECRET_NAME,
    Case,
    check_rules,
)
from tests.support import (
    BROKEN,
    ISOLATED,
    PREFIXES,
    STEP,
    Result,
    cmake_lines,
    fake_qt,
    paste,
    plain_cmake,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]
type Row = Mapping[str, str]

TABLE: Final = Path(__file__).parent / "data/build.tsv"
NOT_GIVEN: Final = "-"
WRONG_MARK: Final = "~"  # in front of a wrong value
# What each parameter is without a wrong value, to prepare the folder of such a row.
CORRECT: Final = {"PROJECT": "here"}
DEFINES: Final = {
    NOT_GIVEN: (),
    "one": ("-DB=1",),
    "two": ("-DB=1", "-DC=x y"),
    "preset": ("-DA=given",),
    "typed": ("-DD:STRING=1",),
    "~bare": ("-DB",),
}
ASKS_FOR_QT: Final = "find_package(Qt6 REQUIRED COMPONENTS Core)\n"
FAILING_STEP: Final = "add_custom_target(step ALL COMMAND ${CMAKE_COMMAND} -E false)\n"
# What each preset of a project sets; `dev` has neither a folder nor a generator.
PRESET: Final = {"cacheVariables": {"A": "preset"}}
MINE: Final = {
    **PRESET,
    "name": "mine",
    "binaryDir": "${sourceDir}/../build out/mine",
    "environment": {"KIND": f"$penv{{{SECRET_NAME}}}"},
}


def cases() -> list[pytest.ParameterSet]:
    """Return each row with the values of PICT as its id."""
    with TABLE.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    return [pytest.param(row, id="-".join(row.values())) for row in rows]


@dataclass(frozen=True)
class Setting:
    """The folders of one row, all below `root`.

    Their names have a space and a letter outside of ASCII, which printed lines have to
    carry.
    """

    root: Path

    @property
    def project(self) -> Path:
        return self.root / "my d\u00e9mo"

    @property
    def elsewhere(self) -> Path:
        """A folder that is no project and is in none."""
        return self.root / "work"

    def qt(self, name: str) -> Path:
        return self.root / "all Qts" / name

    def cwd(self, row: Row) -> Path:
        if row["PROJECT"] == "here":
            return self.project
        return self.project / "src" if row["PROJECT"] == "below" else self.elsewhere

    def build(self, row: Row) -> Path:
        preset = row["PRESET"]
        if preset == "mine":
            return self.root / "build out/mine"
        name = "dev" if preset in (NOT_GIVEN, "~nowhere") else preset
        return self.project / "build" / name

    def options(self, row: Row) -> list[str]:
        """Return the arguments of a row."""
        options = []
        if row["PRESET"] != NOT_GIVEN:
            options += ["--preset", row["PRESET"].removeprefix(WRONG_MARK)]
        options += DEFINES[row["DEFINES"]]
        if row["QT_PATH"] != NOT_GIVEN:
            paths = {
                "absolute": str(self.qt("a")),
                "relative": os.path.relpath(self.qt("a"), self.cwd(row)),
                "link": str(self.qt("link")),
                "~noqt": str(self.qt("empty")),
            }
            options += ["--qt-path", paths[row["QT_PATH"]]]
        projects = {
            "absolute": str(self.project),
            "relative": os.path.relpath(self.project, self.elsewhere),
            "~noproject": str(self.elsewhere),
        }
        if row["PROJECT"] in projects:
            options += ["--project", projects[row["PROJECT"]]]
        if row["JOBS"] != NOT_GIVEN:
            options += ["-j", row["JOBS"].removeprefix(WRONG_MARK)]
        if row["VERBOSE"] == "on":
            options.append("--verbose")
        return options

    def environment(self, caller: str) -> dict[str, str]:
        """Return the variables of the caller."""
        variables = {
            NOT_GIVEN: {},
            "generator": {"CMAKE_GENERATOR": "Unix Makefiles"},
            "jobs": {"CMAKE_BUILD_PARALLEL_LEVEL": "2"},
            "prefix": {PREFIXES: str(self.qt("b"))},
        }
        return {**variables[caller], SECRET_NAME: SECRET}


def used_preset(row: Row) -> str | None:
    """Return the preset of the project that a row builds; None for a build of the tool."""
    if row["PRESET"] == "mine":
        return "mine"
    if row["PRESET"] in (NOT_GIVEN, "~nowhere") and row["PRESETS"] == "with_dev":
        return "dev"
    return None


def write_demo(setting: Setting, state: str, *, asks_for_qt: bool) -> None:
    """Write the project of a row."""
    body = ISOLATED + (ASKS_FOR_QT if asks_for_qt else "")
    if state == "no_configure":
        body += BROKEN
    body += FAILING_STEP if state == "no_build" else STEP
    write_project(setting.project, body, files={"src/README": ""})


def make_setting(root: Path, presets: str) -> Setting:
    """Write what a row has beside its project: two Qts and the presets."""
    setting = Setting(root)
    fake_qt(setting.qt("a"), "6.8.3")
    fake_qt(setting.qt("b"), "6.10.1")
    setting.qt("link").symlink_to(setting.qt("a"))
    setting.qt("empty").mkdir()
    setting.elsewhere.mkdir()
    if presets != "none":
        of_dev = [{**PRESET, "name": "dev"}] if presets == "with_dev" else []
        write_presets(setting.project, *of_dev, MINE)
    return setting


def prepare(
    row: Row, setting: Setting, tool: Tool, programs: Mapping[str, Program]
) -> None:
    """Leave the build folder as the row says, always with a Qt that its options accept.

    The project is one that builds, or for a failed run one that does not configure.
    """
    folder = row["FOLDER"]
    if folder == "new":
        return
    correct = {
        name: CORRECT.get(name, NOT_GIVEN) if value.startswith(WRONG_MARK) else value
        for name, value in row.items()
    }
    named = correct["QT_PATH"] != NOT_GIVEN
    asks_for_qt = named or row["QT"] == "yes"
    env = setting.environment(row["CALLER"])
    if named or row["CALLER"] != "prefix":
        env[PREFIXES] = str(setting.qt("a"))
    fails = folder in ("plain_failed", "failed")
    write_demo(setting, "no_configure" if fails else "works", asks_for_qt=asks_for_qt)
    build = setting.build(correct)

    def plain(*options: str) -> None:
        own = f"-D{OWN_VARIABLE}=of the developer"
        made = plain_cmake(
            programs, setting.project, *options, own, env=env, folder=str(build)
        )
        assert (made.returncode != 0) == fails, made.stderr

    if folder.startswith("plain"):
        preset = used_preset(correct)
        plain(
            *(("--preset", preset) if preset else ()),
            "-G",
            "Ninja",
            f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}",
        )
    else:
        options = setting.options(correct)
        run = tool("build", *options, cwd=setting.cwd(correct), env=env)
        assert run.status == (1 if fails else 0), run.err
        if folder == "same":
            plain()
    (build / NOTES).write_text("of the developer\n", encoding="utf-8")


@pytest.mark.parametrize("row", cases())
def test_the_rules_of_build(
    row: Row, tool: Tool, programs: Mapping[str, Program], tmp_path: Path
) -> None:
    setting = make_setting(tmp_path, row["PRESETS"])
    prepare(row, setting, tool, programs)
    write_demo(setting, row["STATE"], asks_for_qt=row["QT"] == "yes")
    cwd, env = setting.cwd(row), setting.environment(row["CALLER"])

    def run(options: Sequence[str]) -> Result:
        return tool("build", *options, cwd=cwd, env=env)

    check_rules(
        Case(
            run=run,
            options=setting.options(row),
            root=setting.root,
            cwd=cwd,
            project=setting.project,
            build=setting.build(row),
            commands=cmake_lines,
            paste=lambda lines: paste(lines, setting.project, env),
            wrong=any(value.startswith(WRONG_MARK) for value in row.values()),
        )
    )

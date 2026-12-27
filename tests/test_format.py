"""The command `format`, as a user starts it."""

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from tests.support import Result, end, git_project, snapshot

type Tool = Callable[..., Result]

# Settings for both formatters, and a file for each that they would change.
UNFORMATTED: Final = {
    ".clang-format": "BasedOnStyle: LLVM\n",
    ".gersemirc": "",
    "src/a.cpp": "int  a ;\n",
    "cmake/a.cmake": "SET( A   1 )\n",
}
NOTHING: Final = "devflow4qt: no file is named, so there is nothing to format"


@pytest.mark.scenario("format", "Empty list")
def test_an_empty_list(home: Path, tmp_path: Path) -> None:
    """GNU `xargs` starts its command also when there is nothing to pass on."""
    project = git_project(tmp_path / "demo", UNFORMATTED)
    folders = [project / name for name in ("src", "cmake")]
    before = [snapshot(folder) for folder in folders]
    line = "git diff --name-only | xargs devflow4qt format --"
    result = subprocess.run(
        ["sh", "-c", line],
        cwd=project,
        env={**os.environ, "XDG_DATA_HOME": str(tmp_path / "data")},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "", f"{NOTHING}\n")
    assert [snapshot(folder) for folder in folders] == before
    assert not (tmp_path / "data").exists()  # no formatter is needed


@pytest.mark.parametrize("options", [(), ("--dry-run",)], ids=["real", "dry run"])
def test_no_path_behind_the_dashes(
    options: tuple[str, ...], tool: Tool, tmp_path: Path
) -> None:
    project = git_project(tmp_path / "demo", UNFORMATTED)
    result = tool("format", *options, "--", cwd=project)
    assert (*end(result), result.out) == (0, NOTHING, "")

"""Check that every scenario of the requirements has a test.

A test function names its scenario with `@pytest.mark.scenario("build", "First build")`: the capability and
the heading in its `spec.md`. A mark anywhere else, as at a class, does not count. The requirements
in force always count, those of a planned change only with `--change`.
"""

import argparse
import ast
import re
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Final, NamedTuple

SCENARIO: Final = re.compile(r"#### Scenario: (?P<name>.+)")
# A section of a change whose requirements stop being in force.
REMOVED: Final = "## REMOVED Requirements"
MARK: Final = "pytest.mark.scenario"


class Scenario(NamedTuple):
    """A scenario by the names that a test uses."""

    capability: str
    name: str


def read_scenarios(folder: Path) -> list[Scenario]:
    """Return the scenarios of all `spec.md` in a folder with one folder for each capability."""
    scenarios = []
    for path in sorted(folder.glob("*/spec.md")):
        section = ""
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                section = line.strip()
            elif section != REMOVED and (match := SCENARIO.fullmatch(line.rstrip())):
                scenarios.append(Scenario(path.parent.name, match["name"]))
    return scenarios


def find_calls(module: ast.Module) -> Iterator[ast.Call]:
    """Yield the marks of the test functions of a module."""
    for function in module.body:
        if isinstance(function, ast.FunctionDef) and function.name.startswith("test_"):
            for mark in function.decorator_list:
                if isinstance(mark, ast.Call) and ast.unparse(mark.func) == MARK:
                    yield mark


def find_marks(tests: Path) -> Iterator[tuple[str, Scenario | None]]:
    """Yield the place of every mark and the scenario that it names, None for a wrong one.

    Pytest collects the functions `test_*` of the modules `test_*.py`.
    """
    for path in sorted(tests.rglob("test_*.py")):
        for call in find_calls(ast.parse(path.read_text(encoding="utf-8"))):
            place = f"{path.relative_to(tests.parent)}:{call.lineno}"
            match call.args:
                case [
                    ast.Constant(value=str(capability)),
                    ast.Constant(value=str(name)),
                ]:
                    yield place, Scenario(capability, name)
                case _:
                    yield place, None


def find_problems(root: Path, change: str | None) -> Iterator[str]:
    """Yield what does not fit between the scenarios and the tests."""
    changes = root / "openspec/changes"
    needed = read_scenarios(root / "openspec/specs")
    if change:
        needed += read_scenarios(changes / change / "specs")
    known = set(needed)
    for folder in changes.glob("*/specs"):
        known.update(read_scenarios(folder))
    tested = set()
    for place, scenario in find_marks(root / "tests"):
        if scenario is None:
            yield f"{place}: the mark needs the capability and the scenario as texts"
        elif scenario not in known:
            yield f"{place}: no scenario `{scenario.name}` in `{scenario.capability}`"
        else:
            tested.add(scenario)
    for scenario in dict.fromkeys(needed):
        if needed.count(scenario) > 1:
            yield f"{scenario.capability}: two scenarios have the name `{scenario.name}`"
        if scenario not in tested:
            yield f"{scenario.capability}: no test for the scenario `{scenario.name}`"


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 when everything fits, 1 for a problem, 2 for invalid usage."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--change", help="a planned change whose scenarios need a test too"
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="the repository (default: that of this script)",
    )
    arguments = parser.parse_args(argv)
    changes = sorted(
        path.parent.name
        for path in (arguments.root / "openspec/changes").glob("*/specs")
    )
    if arguments.change and arguments.change not in changes:
        parser.error(f"unknown change; there are: {', '.join(changes) or 'none'}")
    problems = list(find_problems(arguments.root, arguments.change))
    print("".join(f"{problem}\n" for problem in problems), end="")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())

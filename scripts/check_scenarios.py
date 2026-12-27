"""Check that every scenario of the requirements has a test.

A test function names its scenario with `@pytest.mark.scenario("build", "First build")`: the capability and
the heading in its `spec.md`. A mark anywhere else, as at a class, does not count. The requirements
in force always count, those of a planned change only with `--change`. A requirement that this change
modifies takes the place of the one in force with the same name, with all of its scenarios.
"""

import argparse
import ast
import re
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Final, NamedTuple

REQUIREMENT: Final = re.compile(r"### Requirement: (?P<name>.+)")
SCENARIO: Final = re.compile(r"#### Scenario: (?P<name>.+)")
# The line that opens or closes a block of code; one of backticks has no other after it.
FENCE: Final = re.compile(r" {0,3}(?P<sign>`{3,}(?=[^`]*$)|~{3,})(?P<rest>.*)")
# A section of a change whose requirements take the place of those in force.
MODIFIED: Final = "## MODIFIED Requirements"
# A section of a change whose requirements stop being in force.
REMOVED: Final = "## REMOVED Requirements"
MARK: Final = "pytest.mark.scenario"


class Scenario(NamedTuple):
    """A scenario by the names that a test uses."""

    capability: str
    name: str


class Requirement(NamedTuple):
    """A requirement by where it stands and by its name."""

    capability: str
    section: str
    name: str  # empty for scenarios before the first requirement


def outside_code(path: Path) -> Iterator[str]:
    """Yield the lines of a Markdown file that are in no fenced block of code.

    Raises:
        SystemExit: A block has no end, so the scenarios behind it would be left out.
    """
    opening, begin = "", 0  # the sign of the block that the line is in, and its place
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        fence = FENCE.match(line)
        if not opening:
            if fence:
                opening, begin = fence["sign"], number
            else:
                yield line
        # The same sign, at least as long, and nothing after it.
        elif fence and fence["sign"].startswith(opening) and not fence["rest"].strip():
            opening = ""
    if opening:
        raise SystemExit(f"{path}:{begin}: this block of code has no end")


def read_requirements(folder: Path) -> dict[Requirement, list[Scenario]]:
    """Return the requirements of all `spec.md` in a folder, with their scenarios.

    The folder has one folder for each capability. Removed requirements are left out.
    """
    requirements: dict[Requirement, list[Scenario]] = {}
    for path in sorted(folder.glob("*/spec.md")):
        capability, section, name = path.parent.name, "", ""
        for line in outside_code(path):
            if line.startswith("## "):
                section, name = line.strip(), ""
            elif section == REMOVED:
                continue
            elif match := REQUIREMENT.fullmatch(line.rstrip()):
                name = match["name"]
                requirements.setdefault(Requirement(capability, section, name), [])
            elif match := SCENARIO.fullmatch(line.rstrip()):
                scenarios = requirements.setdefault(
                    Requirement(capability, section, name), []
                )
                scenarios.append(Scenario(capability, match["name"]))
    return requirements


def all_scenarios(requirements: dict[Requirement, list[Scenario]]) -> list[Scenario]:
    """Return the scenarios of these requirements in their order."""
    return [scenario for scenarios in requirements.values() for scenario in scenarios]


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
    in_force = read_requirements(root / "openspec/specs")
    planned = read_requirements(changes / change / "specs") if change else {}
    modified = {(r.capability, r.name) for r in planned if r.section == MODIFIED}
    there = {(r.capability, r.name) for r in in_force}
    for capability, name in sorted(modified - there):
        yield (
            f"{capability}: the change modifies the requirement `{name}`, "
            "which is not in force"
        )
    kept = {
        requirement: scenarios
        for requirement, scenarios in in_force.items()
        if (requirement.capability, requirement.name) not in modified
    }
    needed = all_scenarios(kept) + all_scenarios(planned)
    known = set(all_scenarios(in_force))
    for folder in changes.glob("*/specs"):
        known.update(all_scenarios(read_requirements(folder)))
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

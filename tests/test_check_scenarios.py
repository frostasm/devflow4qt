"""The script that compares the scenarios of the requirements with the tests."""

import runpy
from pathlib import Path
from typing import Final

import pytest

SCRIPT = runpy.run_path(str(Path(__file__).parents[1] / "scripts/check_scenarios.py"))
SPEC = """# Spec

### Requirement: One
Text.

#### Scenario: First
- **WHEN** a
- **THEN** b

#### Scenario: Second one
- **WHEN** a
- **THEN** b
"""
MARK = "@pytest.mark.scenario"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """Return a repository with one capability in force and one in a change."""
    write(tmp_path, "openspec/specs/cli/spec.md", SPEC)
    write(
        tmp_path,
        "openspec/changes/0007-more/specs/more/spec.md",
        SPEC.replace("First", "Third"),
    )
    write(
        tmp_path,
        "openspec/changes/archive/2026-01-01-0001-old/specs/old/spec.md",
        SPEC,
    )
    return tmp_path


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def marked(*marks: tuple[str, str]) -> str:
    return "import pytest\n" + "".join(
        f'\n{MARK}("{capability}", "{name}")\ndef test_{number}() -> None: ...\n'
        for number, (capability, name) in enumerate(marks)
    )


def run(
    root: Path, capsys: pytest.CaptureFixture[str], *options: str
) -> tuple[int, str]:
    status = SCRIPT["main"](["--root", str(root), *options])
    return status, capsys.readouterr().out


def test_every_scenario_in_force_needs_a_test(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(root, "tests/test_a.py", marked(("cli", "First")))
    assert run(root, capsys) == (1, "cli: no test for the scenario `Second one`\n")
    write(root, "tests/unit/test_b.py", marked(("cli", "Second one")))
    assert run(root, capsys) == (0, "")


# Headings in blocks of code, which only show how a requirement looks.
EXAMPLES: Final = """
````markdown
```
#### Scenario: After a shorter fence
```
````
~~~
```
#### Scenario: After another sign
~~~~
  ```sh
## REMOVED Requirements
```sh
#### Scenario: After a fence with a language
   ```
```one line``` opens no block

#### Scenario: Third one
"""


def test_a_heading_in_a_block_of_code_is_none(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(root, "openspec/specs/cli/spec.md", SPEC + EXAMPLES)
    write(root, "tests/test_a.py", marked(("cli", "First"), ("cli", "Second one")))
    assert run(root, capsys) == (1, "cli: no test for the scenario `Third one`\n")


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("```text\n", id="not closed"),
        # The fence in the list is not seen, so the one that closes it opens a block.
        pytest.param("- text\n- ```text\n  ```\n", id="list"),
    ],
)
def test_a_block_of_code_without_an_end_is_an_error(text: str, root: Path) -> None:
    """All scenarios behind it would be left out without a word."""
    name = "openspec/changes/0007-more/specs/more/spec.md"
    head = "# Spec\n"
    write(root, name, f"{head}{text}{SPEC}")
    write(root, "tests/test_a.py", marked(("cli", "First"), ("cli", "Second one")))
    with pytest.raises(SystemExit) as end:
        SCRIPT["main"](["--root", str(root)])
    line = 1 + text.count("\n")
    assert end.value.code == f"{root / name}:{line}: this block of code has no end"


def test_a_change_counts_only_when_it_is_named(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        root,
        "tests/test_a.py",
        marked(("cli", "First"), ("cli", "Second one"), ("more", "Third")),
    )
    assert run(root, capsys) == (0, "")
    assert run(root, capsys, "--change", "0007-more") == (
        1,
        "more: no test for the scenario `Second one`\n",
    )


def test_a_mark_has_to_name_a_scenario(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        root,
        "tests/test_a.py",
        marked(("cli", "First"), ("cli", "Second one"), ("cli", "Lost one")),
    )
    status, output = run(root, capsys)
    assert status == 1
    assert output == "tests/test_a.py:9: no scenario `Lost one` in `cli`\n"


def test_a_mark_needs_two_plain_strings(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        root,
        "tests/test_a.py",
        marked(("cli", "First"), ("cli", "Second one"))
        + f"\nNAME = 'First'\n\n{MARK}('cli', NAME)\ndef test_x() -> None: ...\n",
    )
    assert run(root, capsys) == (
        1,
        "tests/test_a.py:11: the mark needs the capability and the scenario as texts\n",
    )


def test_a_mark_counts_only_at_a_test(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = f'{MARK}("cli", "First")\n', f'{MARK}("cli", "Second one")\n'
    write(root, "tests/helpers.py", f"import pytest\n\n{first}def test_a(): ...\n")
    write(
        root,
        "tests/test_a.py",
        f"import pytest\n\n{first}class TestA: ...\n\n{second}def helper(): ...\n",
    )
    assert run(root, capsys) == (
        1,
        "cli: no test for the scenario `First`\n"
        "cli: no test for the scenario `Second one`\n",
    )


def test_a_name_stands_once_in_a_capability(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(root, "openspec/specs/cli/spec.md", SPEC.replace("Second one", "First"))
    write(root, "tests/test_a.py", marked(("cli", "First")))
    assert run(root, capsys) == (1, "cli: two scenarios have the name `First`\n")


def test_a_removed_requirement_needs_no_test(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        root,
        "openspec/changes/0007-more/specs/more/spec.md",
        "## ADDED Requirements\n\n### Requirement: A\n\n#### Scenario: Third\n\n"
        "## REMOVED Requirements\n\n### Requirement: B\n\n#### Scenario: Gone\n",
    )
    write(
        root,
        "tests/test_a.py",
        marked(("cli", "First"), ("cli", "Second one"), ("more", "Third")),
    )
    assert run(root, capsys, "--change", "0007-more") == (0, "")


def test_an_unknown_change_is_an_error(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as error:
        run(root, capsys, "--change", "0008-other")
    assert error.value.code == 2
    assert "0007-more" in capsys.readouterr().err


def modifies(*requirements: tuple[str, str]) -> str:
    """Return the text of a change with these requirements, each with one scenario."""
    return "## MODIFIED Requirements\n" + "".join(
        f"\n### Requirement: {requirement}\nText.\n\n#### Scenario: {scenario}\n"
        for requirement, scenario in requirements
    )


# Two requirements in one capability, of which a change can modify one.
TWO: Final = SPEC + "\n### Requirement: Two\nText.\n\n#### Scenario: Other\n"
CHANGED: Final = "openspec/changes/0007-more/specs/cli/spec.md"


def test_a_modified_requirement_takes_the_place_of_that_in_force(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(root, "openspec/specs/cli/spec.md", TWO)
    write(root, CHANGED, modifies(("One", "New one")))
    marks = [("more", "Third"), ("more", "Second one"), ("cli", "Other")]
    write(root, "tests/test_a.py", marked(*marks))
    assert run(root, capsys, "--change", "0007-more") == (
        1,
        "cli: no test for the scenario `New one`\n",
    )
    # A test of a scenario that the change drops can stay until the change is done.
    write(
        root,
        "tests/test_a.py",
        marked(*marks, ("cli", "First"), ("cli", "New one")),
    )
    assert run(root, capsys, "--change", "0007-more") == (0, "")
    assert run(root, capsys) == (1, "cli: no test for the scenario `Second one`\n")


def test_a_requirement_is_that_of_its_capability(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(root, "openspec/specs/build/spec.md", SPEC.replace("First", "Built"))
    write(root, CHANGED, modifies(("One", "First")))
    marks = [("more", "Third"), ("more", "Second one"), ("cli", "First")]
    write(root, "tests/test_a.py", marked(*marks))
    assert run(root, capsys, "--change", "0007-more") == (
        1,
        "build: no test for the scenario `Built`\n"
        "build: no test for the scenario `Second one`\n",
    )


def test_a_modified_requirement_has_to_be_in_force(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(root, CHANGED, modifies(("Lost", "New one")))
    marks = [("cli", "First"), ("cli", "Second one"), ("cli", "New one")]
    write(
        root,
        "tests/test_a.py",
        marked(*marks, ("more", "Third"), ("more", "Second one")),
    )
    assert run(root, capsys, "--change", "0007-more") == (
        1,
        "cli: the change modifies the requirement `Lost`, which is not in force\n",
    )


def test_a_modified_requirement_cannot_take_the_name_of_another_scenario(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(root, "openspec/specs/cli/spec.md", TWO)
    write(root, CHANGED, modifies(("One", "Other")))
    marks = [("cli", "Other"), ("more", "Third"), ("more", "Second one")]
    write(root, "tests/test_a.py", marked(*marks))
    assert run(root, capsys, "--change", "0007-more") == (
        1,
        "cli: two scenarios have the name `Other`\n",
    )

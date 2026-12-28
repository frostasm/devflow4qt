"""Similar names, and lists of names that are short enough to read."""

import pytest

from devflow4qt.names import MOST_LISTED, counted, similar, some


@pytest.mark.parametrize(
    ("name", "known", "found"),
    [
        pytest.param(
            "io",
            ["audio", "io_slow", "net", "radio", "io"],
            ["io_slow", "io", "audio"],
            id="those that begin with it first, and at most three",
        ),
        pytest.param("guj", ["cli", "gui", "tst_gum"], ["gui"], id="none holds it"),
        pytest.param("player", ["cli", "gui"], [], id="nothing resembles it"),
        pytest.param("gui", [], [], id="no name is known"),
    ],
)
def test_similar_names(name: str, known: list[str], found: list[str]) -> None:
    assert similar(name, known) == found


@pytest.mark.parametrize(
    ("count", "said"),
    [
        (1, "'t0'"),
        (2, "'t0' and 't1'"),
        (
            MOST_LISTED,
            "'t0', 't1', 't2', 't3', 't4', 't5', 't6', 't7', 't8' and 't9'",
        ),
        (
            MOST_LISTED + 3,
            "'t0', 't1', 't2', 't3', 't4', 't5', 't6', 't7', 't8', 't9' and 3 more",
        ),
    ],
)
def test_some_of_many_names(count: int, said: str) -> None:
    assert some([f"t{number}" for number in range(count)]) == said


def test_how_a_name_is_said() -> None:
    assert some(["a b", "c"], str.upper) == "A B and C"


@pytest.mark.parametrize(
    ("number", "said"),
    [(0, "0 sources"), (1, "1 source"), (2, "2 sources"), (21, "21 sources")],
)
def test_a_number_with_its_word(number: int, said: str) -> None:
    assert counted(number, "source") == said

"""The proofs that a compiler or a Qt is missing, one condition at a time.

What CMake writes in its runs is in `test_build_missing.py`; here each half of a proof
counts alone.
"""

from pathlib import Path

import pytest

from devflow4qt.missing import QtRequest, missing_compilers, no_compiler, qt_searches
from devflow4qt.output import Status
from devflow4qt.qt import Qt

_SEARCH = {
    "kind": "find_package-v1",
    "name": "Qt6",
    "variable": "",
    "found": "null",
    "required": "required_explicit",
    "version": "6.9",
    "exact": "false",
    "names": "Qt6",
}
_NO_QT = {"Qt6_DIR": "Qt6_DIR-NOTFOUND"}
_COMPILER = {
    "kind": "find-v1",
    "variable": "CMAKE_CXX_COMPILER",
    "found": "false",
}
_NO_COMPILER = {"CMAKE_CXX_COMPILER": "CMAKE_CXX_COMPILER-NOTFOUND"}


@pytest.mark.parametrize(
    ("event", "cache", "failed"),
    [
        ({}, _NO_QT, QtRequest("6.9")),
        ({"required": "required_from_find_variable"}, _NO_QT, QtRequest("6.9")),
        ({"required": "optional_explicit"}, _NO_QT, None),
        ({"found": "/opt/qt/lib/cmake/Qt6/Qt6Config.cmake"}, _NO_QT, None),
        ({}, {"Qt6_DIR": "/opt/qt/lib/cmake/Qt6"}, None),
        ({}, {}, None),
        ({"kind": "message-v1"}, _NO_QT, None),
    ],
)
def test_the_proof_for_no_qt(
    event: dict[str, str], cache: dict[str, str], failed: QtRequest | None
) -> None:
    assert qt_searches([{**_SEARCH, **event}], cache).failed == failed


@pytest.mark.parametrize(
    ("name", "names", "is_for_qt6"),
    [
        ("Qt6", "Qt6", True),
        ("QT", "Qt6;Qt5", True),
        ("QT", "Qt5;Qt6", True),
        ("QT", "Qt5", False),
        ("Boost", "Qt6", False),
        ("Zlib", "Qt6", False),
        ("Qt6Charts", "Qt6Charts", False),
        ("Zlib", "Zlib", False),
    ],
)
def test_only_a_search_for_qt6_can_prove_that_it_is_missing(
    name: str, names: str, is_for_qt6: bool
) -> None:
    event = {**_SEARCH, "name": name, "names": names}
    found = qt_searches([event], {f"{name}_DIR": f"{name}_DIR-NOTFOUND"})
    request = QtRequest("6.9")
    assert found.failed == (request if is_for_qt6 else None)
    assert found.asked == ((request,) if is_for_qt6 else ())


@pytest.mark.parametrize(
    ("events", "failed"),
    [
        pytest.param(
            [{**_SEARCH, "name": "Zlib", "names": "Zlib"}, _SEARCH],
            QtRequest("6.9"),
            id="the required one ends the run",
        ),
        pytest.param(
            [_SEARCH, {**_SEARCH, "name": "Zlib", "names": "Zlib"}],
            None,
            id="another search has followed",
        ),
        pytest.param(
            [_SEARCH, _COMPILER],
            QtRequest("6.9"),
            id="a search for a program is none for a package",
        ),
    ],
)
def test_the_last_search_for_a_package_counts(
    events: list[dict[str, str]], failed: QtRequest | None
) -> None:
    cache = {**_NO_QT, "Zlib_DIR": "Zlib_DIR-NOTFOUND"}
    assert qt_searches(events, cache).failed == failed


@pytest.mark.parametrize(
    ("request_", "version", "accepted"),
    [
        (QtRequest(), "6.8.3", True),
        (QtRequest("6"), "6.0.0", True),
        (QtRequest("6.8"), "6.8.0", True),
        (QtRequest("6.8.3.1"), "6.8.3", False),
        (QtRequest("6.8", exact=True), "6.8.3", False),
        (QtRequest("6.8.3", exact=True), "6.8.3", True),
        (QtRequest("6.5...6.8.3"), "6.8.3", True),
        (QtRequest("6.5...<6.8.3"), "6.8.3", False),
        (QtRequest("6.5...7"), "7.0.0", True),
        (QtRequest("6.5...<7"), "7.0.0", False),
    ],
)
def test_which_version_a_search_accepts(
    request_: QtRequest, version: str, accepted: bool
) -> None:
    assert request_.accepts(Qt(Path("/opt/qt/lib/cmake/Qt6"), version)) is accepted


@pytest.mark.parametrize(
    ("version", "text"),
    [("", "Qt 6"), ("6.0", "Qt 6"), ("6.0.1", "Qt 6.0.1 or newer")],
)
def test_how_a_request_is_said(version: str, text: str) -> None:
    assert str(QtRequest(version)) == text


def test_every_search_has_to_take_a_qt() -> None:
    """`find_package(QT NAMES Qt6 Qt5)` and `find_package(Qt6 6.9)` of one project."""
    first = {**_SEARCH, "name": "QT", "names": "Qt6;Qt5", "version": ""}
    searches = qt_searches([first, _SEARCH], {})
    assert searches.rules_out(Qt(Path("/opt/qt/lib/cmake/Qt6"), "6.8.3"))
    assert not searches.rules_out(Qt(Path("/opt/qt/lib/cmake/Qt6"), "6.10.1"))


@pytest.mark.parametrize(
    ("languages", "named", "package"),
    [(["C"], "C", "gcc"), (["C++"], "C++", "g++"), (["C", "C++"], "C and C++", "g++")],
)
def test_the_package_that_brings_a_compiler(
    languages: list[str], named: str, package: str
) -> None:
    error = no_compiler(languages, "build/dev")
    assert (error.status, str(error)) == (
        Status.MISSING,
        f"CMake has found no {named} compiler for build/dev; "
        f"install one, on Ubuntu with: sudo apt install {package}",
    )


@pytest.mark.parametrize(
    ("events", "cache", "languages"),
    [
        ([_COMPILER], _NO_COMPILER, ["C++"]),
        ([{**_COMPILER, "found": "/usr/bin/g++"}], _NO_COMPILER, []),
        ([_COMPILER], {"CMAKE_CXX_COMPILER": "/usr/bin/g++"}, []),
        ([_COMPILER], {}, []),
        ([], _NO_COMPILER, []),
        # The last search counts.
        ([_COMPILER, {**_COMPILER, "found": "/usr/bin/g++"}], _NO_COMPILER, []),
    ],
)
def test_the_proof_for_no_compiler(
    events: list[dict[str, str]], cache: dict[str, str], languages: list[str]
) -> None:
    assert missing_compilers(events, cache) == languages

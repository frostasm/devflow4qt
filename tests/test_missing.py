"""The proofs that a compiler or a Qt is missing, one condition at a time.

What CMake writes in its runs is in `test_build_missing.py`; here each half of a proof
counts alone.
"""

import pytest

from devflow4qt.missing import QtRequest, missing_compilers, qt_searches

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

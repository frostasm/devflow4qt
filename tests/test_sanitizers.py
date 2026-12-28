"""Which targets of a build have the sanitizer for addresses, and have no `-Werror`."""

from pathlib import Path

import pytest

from devflow4qt.cmake import Model, read_model, request_model
from devflow4qt.programs import Program
from devflow4qt.sanitizers import (
    targets_with_address_sanitizer,
    targets_with_werror,
    targets_without_address_sanitizer,
    targets_without_werror,
)
from tests.support import configure, write_project


def model(*targets: tuple[str, str, str]) -> Model:
    """Return a model with these targets, each with a language and one text of flags."""
    flags: dict[tuple[str, str], tuple[str, ...]] = {}
    for name, language, text in targets:
        flags[name, language] = (*flags.get((name, language), ()), text)
    return Model("Debug", "Ninja", several=False, flags=flags, files=())


@pytest.mark.parametrize(
    ("flags", "has"),
    [
        ("-fsanitize=address", True),
        ("-g -fsanitize=undefined,address -O1", True),
        ("-fsanitize=address -fno-sanitize=undefined", True),
        ("-fno-sanitize=address -fsanitize=address", True),
        ("", False),
        ("-fsanitize=undefined", False),
        ("-fsanitize=kernel-address", False),
        ("-fsanitize=address -fno-sanitize=address", False),
        ("-fsanitize=address -fno-sanitize=all", False),
    ],
)
def test_whether_a_target_has_the_sanitizer_for_addresses(
    flags: str, *, has: bool
) -> None:
    built = model(("app", "CXX", flags))
    assert targets_with_address_sanitizer(built) == (("app",) if has else ())
    assert targets_without_address_sanitizer(built) == (() if has else ("app",))


@pytest.mark.parametrize(
    ("flags", "has"),
    [
        ("-Werror", True),
        ("-Wall -Werror -O2", True),
        ("-Wno-error -Werror", True),
        ("-Werror -Wno-error=deprecated-declarations", True),
        ("-Werror -Wno-error", False),
        ("-Wall", False),
        ("-Werror=return-type", False),
        ('-DFLAG="-Werror"', False),
        # With -w no warning comes, wherever it stands.
        ("-w -Werror", False),
        ("-Werror -Wall -w", False),
        ("-Werror -Wno-error=unused -W", True),
    ],
)
def test_whether_the_warnings_of_a_target_are_errors(flags: str, *, has: bool) -> None:
    built = model(("app", "CXX", flags))
    assert targets_without_werror(built) == (() if has else ("app",))
    assert targets_with_werror(built) == (("app",) if has else ())


def test_the_parts_of_several_targets() -> None:
    """One part is enough to have the sanitizer, and one to lack it or `-Werror`.

    A language that no compiler of C or C++ gets does not count.
    """
    both = "-fsanitize=address -Werror"
    built = model(
        ("whole", "C", both),
        ("whole", "CXX", both),
        ("mixed", "C", both),
        ("mixed", "CXX", "-g"),
        ("group", "CXX", both),
        ("group", "CXX", "-g"),
        ("none", "CXX", "-g"),
        ("none", "C", "-g"),
        ("other", "ASM", "-g"),
        ("another", "CUDA", both),
    )
    assert targets_with_address_sanitizer(built) == ("whole", "mixed", "group")
    assert targets_without_address_sanitizer(built) == ("mixed", "group", "none")
    assert targets_without_werror(built) == ("mixed", "group", "none")


def test_the_targets_of_cmake(programs: dict[str, Program], tmp_path: Path) -> None:
    """CMake names both options among the flags, however a project sets them."""
    body = """\
add_library(plain STATIC main.cpp)
set(CMAKE_COMPILE_WARNING_AS_ERROR ON)
string(APPEND CMAKE_CXX_FLAGS " -fsanitize=address")
add_library(strict STATIC main.cpp)
add_library(others STATIC main.cpp)
set_target_properties(others PROPERTIES COMPILE_WARNING_AS_ERROR OFF)
target_compile_options(others PRIVATE -fno-sanitize=address)
"""
    project = write_project(
        tmp_path / "demo", body, languages="CXX", files={"main.cpp": "int one;\n"}
    )
    build = project / "build"
    request_model(build)
    run = configure(programs, project, "-G", "Ninja")
    assert run.returncode == 0, run.stderr
    built = read_model(build)
    # `plain` comes before the flags: CMake takes the last value of a folder for all.
    assert targets_with_address_sanitizer(built) == ("plain", "strict")
    assert targets_without_address_sanitizer(built) == ("others",)
    assert targets_without_werror(built) == ("others", "plain")

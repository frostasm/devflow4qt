"""The sanitizers of the build `asan`: how it gets them, and what it lacks."""

import os
import shutil
from collections.abc import Sequence
from typing import Final

from devflow4qt.build_choice import Build
from devflow4qt.cmake import Model
from devflow4qt.defines import name_and_value
from devflow4qt.output import Output, shown
from devflow4qt.process import Value, Variable

# What a new cache of `asan` gets, and what each of its targets is searched for.
_SANITIZE: Final = "-fsanitize"
_SANITIZERS: Final = ("address", "undefined")
_ASSERTIONS: Final = "-D_GLIBCXX_ASSERTIONS"  # of the standard library of C++
_CXX_LANGUAGE: Final = "CXX"
_CHECKED_LANGUAGES: Final = ("C", _CXX_LANGUAGE)  # as CMake names them
# The compilers that `asan` takes, by the variables with which a caller names others.
_GCC: Final = {"CC": "gcc", "CXX": "g++"}
# The variables of CMake that name a compiler, or can do so.
_COMPILERS: Final = (
    "CMAKE_C_COMPILER",
    "CMAKE_CXX_COMPILER",
    "CMAKE_TOOLCHAIN_FILE",
)


def sanitizer_variables(options: Sequence[str]) -> dict[str, Value]:
    """Return the variables by which CMake makes a new cache with the sanitizers.

    Args:
        options: The options of CMake for configuring, which can name a compiler.
    """
    variables: dict[str, Value] = {}
    # A compiler of the caller counts; an empty variable names none, also for CMake.
    # Another one beside it would bring its own version of the sanitizers.
    names = {name_and_value(option.removeprefix("-D"))[0] for option in options}
    named = any(map(os.environ.get, _GCC)) or not names.isdisjoint(_COMPILERS)
    if not named and all(map(shutil.which, _GCC.values())):
        variables = {name: (compiler,) for name, compiler in _GCC.items()}
    flags = f"{_SANITIZE}={','.join(_SANITIZERS)} -fno-omit-frame-pointer"
    added = {"CFLAGS": flags, "CXXFLAGS": f"{flags} {_ASSERTIONS}", "LDFLAGS": flags}
    for name, more in added.items():
        if os.environ.get(name):
            variables[name] = (Variable(name), f" {more}")
        else:
            variables[name] = (more,)
    return variables


def report_lacking_checks(chosen: Build, model: Model, output: Output) -> None:
    """Say which checks a build lacks that was to have them, whatever removed them.

    Args:
        chosen: What is built.
        model: What CMake has generated.
        output: Where the notice goes.
    """
    if chosen.is_sanitized and (lacking := _first_without_checks(model)):
        target, options = lacking
        output.notice(
            f"{shown(chosen.place)} lacks checks of {chosen.tool_build}: target {target} "
            f"has files compiled without {options}; only a new build folder gets them, "
            "and not where the project replaces the compiler flags"
        )


def _first_without_checks(model: Model) -> tuple[str, str] | None:
    """Return a target that lacks checks of `asan`, and the options that it lacks."""
    lacking: dict[str, set[str]] = {}
    for (target, language), texts in model.flags.items():
        if language in _CHECKED_LANGUAGES:
            for text in texts:
                lacking.setdefault(target, set()).update(_lacking(text, language))
    for target, checks in lacking.items():
        if checks:
            sanitizers = ",".join(name for name in _SANITIZERS if name in checks)
            options = [f"{_SANITIZE}={sanitizers}"] if sanitizers else []
            if _ASSERTIONS in checks:
                options.append(_ASSERTIONS)
            return target, " and ".join(options)
    return None


def _lacking(flags: str, language: str) -> set[str]:
    """Return the checks of `asan` that a file with these compiler flags is without."""
    words = flags.split()
    sanitizers: set[str] = set()
    for word in words:  # a later option wins
        option, _, value = word.partition("=")
        if option == _SANITIZE:
            sanitizers.update(value.split(","))
        elif option == "-fno-sanitize":
            off = value.split(",")
            sanitizers = set() if "all" in off else sanitizers.difference(off)
    lacking = set(_SANITIZERS) - sanitizers
    names = {word.partition("=")[0] for word in words}
    if language == _CXX_LANGUAGE and _ASSERTIONS not in names:
        lacking.add(_ASSERTIONS)
    return lacking

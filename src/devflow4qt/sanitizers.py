"""The sanitizers: how `asan` gets them, what it lacks, and what a build checks."""

import itertools
import os
import shutil
from collections.abc import Callable, Sequence
from typing import Final

from devflow4qt.build_choice import Build
from devflow4qt.cmake import C_LANGUAGES, Model
from devflow4qt.defines import name_and_value
from devflow4qt.output import Output, shown
from devflow4qt.presets import Preset
from devflow4qt.process import Value, Variable

# What a new cache of `asan` gets, and what each of its targets is searched for.
_SANITIZE: Final = "-fsanitize"
_ADDRESS: Final = "address"
_UNDEFINED: Final = "undefined"
_SANITIZERS: Final = (_ADDRESS, _UNDEFINED)
# By which warnings are errors, and by which they are not after all.
_WERROR: Final = "-Werror"
_NO_WERROR: Final = "-Wno-error"
_NO_WARNINGS: Final = "-w"
_ASSERTIONS_MACRO: Final = "_GLIBCXX_ASSERTIONS"  # of the standard library of C++
_ASSERTIONS: Final = f"-D{_ASSERTIONS_MACRO}"
# The sanitizers that do not take the options of `UBSAN_OPTIONS`, and how the names of
# whole families of them begin. All others are the one for undefined behavior or a
# check of it.
_NOT_UNDEFINED: Final = frozenset(
    {
        *(_ADDRESS, "hwaddress", "kernel-address", "kernel-hwaddress"),
        *("pointer-compare", "pointer-subtract", "leak", "thread", "memory"),
        *("kernel-memory", "dataflow", "fuzzer", "fuzzer-no-link", "safe-stack"),
        *("shadow-call-stack", "scudo", "realtime", "type", "numerical", "kcfi"),
    }
)
_NOT_UNDEFINED_FAMILIES: Final = ("cfi", "memtag")
_CXX_LANGUAGE: Final = "CXX"
# The compilers that the tool prefers, by the variables with which a caller names others.
_GCC: Final = {"CC": "gcc", "CXX": "g++"}
# The variables of CMake that name a compiler, or can do so.
_COMPILERS: Final = (
    "CMAKE_C_COMPILER",
    "CMAKE_CXX_COMPILER",
    "CMAKE_TOOLCHAIN_FILE",
)


def gcc_variables(
    options: Sequence[str], preset: Preset | None = None
) -> dict[str, Value]:
    """Return the variables by which a new cache gets GCC.

    Args:
        options: The options of CMake for configuring, which can name a compiler.
        preset: The preset, whose variables of both kinds can do so too.

    Returns:
        The variables; none when somebody names a compiler, or when GCC is not there.
    """
    # A compiler of the caller counts; an empty variable names none, also for CMake.
    # Another one beside it would bring its own version of the sanitizers.
    names = {name_and_value(option.removeprefix("-D"))[0] for option in options}
    environment = dict(os.environ)
    if preset:
        names |= preset.values.keys() | preset.environment.keys()
        environment |= preset.environment
    named = any(map(environment.get, _GCC)) or not names.isdisjoint(_COMPILERS)
    if named or not all(map(shutil.which, _GCC.values())):
        return {}
    return {name: (compiler,) for name, compiler in _GCC.items()}


def sanitizer_variables(options: Sequence[str]) -> dict[str, Value]:
    """Return the variables by which CMake makes a new cache with the sanitizers.

    Args:
        options: The options of CMake for configuring, which can name a compiler.
    """
    variables = gcc_variables(options)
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


def checks_undefined(model: Model) -> bool:
    """Whether a target is compiled with the sanitizer for undefined behavior.

    Args:
        model: What CMake has generated.

    Returns:
        True also for a single check of this sanitizer.
    """
    return any(
        name not in _NOT_UNDEFINED and not name.startswith(_NOT_UNDEFINED_FAMILIES)
        for texts in model.flags.values()
        for text in texts
        for name in _sanitizers(text.split())
    )


def targets_with_address_sanitizer(model: Model) -> tuple[str, ...]:
    """Return the targets of which a part has the sanitizer for addresses.

    Args:
        model: What CMake has generated.

    Returns:
        Their names, in the order of the model; only parts in C and C++ count.
    """
    return _targets_with_a_part(model, _has_address_sanitizer)


def targets_without_address_sanitizer(model: Model) -> tuple[str, ...]:
    """Return the targets of which a part is without the sanitizer for addresses.

    Args:
        model: What CMake has generated.

    Returns:
        Their names, in the order of the model; only parts in C and C++ count.
    """
    return _targets_with_a_part(model, lambda words: not _has_address_sanitizer(words))


def targets_without_undefined_sanitizer(model: Model) -> tuple[str, ...]:
    """Return the targets of which a part lacks the sanitizer for undefined behavior.

    Args:
        model: What CMake has generated.

    Returns:
        Their names, in the order of the model; only parts in C and C++ count. A single
        check of this sanitizer is not the whole of it.
    """
    return _targets_with_a_part(
        model, lambda words: _UNDEFINED not in _sanitizers(words)
    )


def targets_with_werror(model: Model) -> tuple[str, ...]:
    """Return the targets of which a part is compiled with warnings that are errors.

    Args:
        model: What CMake has generated.

    Returns:
        As `targets_without_werror()`; a target with parts of both kinds is in both.
    """
    return _targets_with_a_part(model, _has_werror)


def targets_without_werror(model: Model) -> tuple[str, ...]:
    """Return the targets of which a part is compiled with warnings that are no errors.

    Args:
        model: What CMake has generated.

    Returns:
        Their names, in the order of the model; only parts in C and C++ count. A part
        has `-Werror` when no later `-Wno-error` ends it, and no `-w` anywhere switches
        all warnings off; an option about one warning, as `-Wno-error=NAME`, changes
        nothing here.
    """
    return _targets_with_a_part(model, lambda words: not _has_werror(words))


def _targets_with_a_part(
    model: Model, is_wanted: Callable[[Sequence[str]], bool]
) -> tuple[str, ...]:
    """Return the targets with a part in C or C++ whose flags are wanted."""
    return tuple(
        dict.fromkeys(
            target
            for (target, language), texts in model.flags.items()
            if language in C_LANGUAGES
            for text in texts
            if is_wanted(text.split())
        )
    )


def _has_address_sanitizer(words: Sequence[str]) -> bool:
    return _ADDRESS in _sanitizers(words)


def _has_werror(words: Sequence[str]) -> bool:
    """Whether warnings are errors after all these compiler flags."""
    last = [word for word in words if word in (_WERROR, _NO_WERROR)][-1:]
    return last == [_WERROR] and _NO_WARNINGS not in words


def _sanitizers(words: Sequence[str]) -> set[str]:
    """Return the sanitizers that are on after all these compiler flags."""
    sanitizers: set[str] = set()
    for word in words:  # a later option wins
        option, _, value = word.partition("=")
        if option == _SANITIZE:
            sanitizers.update(value.split(","))
        elif option == "-fno-sanitize":
            off = value.split(",")
            sanitizers = set() if "all" in off else sanitizers.difference(off)
    return sanitizers


def _first_without_checks(model: Model) -> tuple[str, str] | None:
    """Return a target that lacks checks of `asan`, and the options that it lacks."""
    lacking: dict[str, set[str]] = {}
    for (target, language), texts in model.flags.items():
        if language in C_LANGUAGES:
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
    lacking = set(_SANITIZERS) - _sanitizers(words)
    if language == _CXX_LANGUAGE and not _defines_assertions(words):
        lacking.add(_ASSERTIONS)
    return lacking


def _defines_assertions(words: Sequence[str]) -> bool:
    """Whether the macro of the assertions is defined after all options.

    Its value does not matter: the library only looks whether it is defined.
    """
    is_defined = False
    # The name can also be a word of its own.
    for option, following in itertools.pairwise([*words, ""]):
        kind, name = option[:2], option[2:] or following
        if kind in ("-D", "-U") and name.partition("=")[0] == _ASSERTIONS_MACRO:
            is_defined = kind == "-D"
    return is_defined

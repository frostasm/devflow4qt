"""The options `-D NAME=VALUE`, which set variables of CMake."""

import argparse
from collections.abc import Iterable
from typing import Final

DEFINE_FORM: Final = "NAME=VALUE"


def define_argument(text: str) -> str:
    """Accept the value of `-D`."""
    if "=" in text and name_and_value(text)[0]:
        return text
    raise argparse.ArgumentTypeError(f"it has to be {DEFINE_FORM}, not {text!r}")


def name_and_value(define: str) -> tuple[str, str]:
    """Return the variable and the value of NAME=VALUE or NAME:TYPE=VALUE."""
    name, _, value = define.partition("=")
    return name.partition(":")[0], value


def last_ones(defines: Iterable[str]) -> tuple[str, ...]:
    """Return the values that count: the last one for each variable."""
    return tuple({name_and_value(define)[0]: define for define in defines}.values())


def values_of(defines: Iterable[str]) -> dict[str, str]:
    """Return the value of each variable; the last one counts."""
    return dict(map(name_and_value, defines))


def define_options(defines: Iterable[str]) -> list[str]:
    """Return the options that set these variables."""
    return [f"-D{define}" for define in defines]

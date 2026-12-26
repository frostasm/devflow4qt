"""Command-line interface."""

import argparse
from collections.abc import Sequence
from importlib.metadata import metadata, version

DISTRIBUTION = "devflow4qt"
COMMAND = "devflow4qt"


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser of the command.

    The description is the project summary from `description` in `pyproject.toml`.
    """
    parser = argparse.ArgumentParser(
        prog=COMMAND, description=metadata(DISTRIBUTION).get("Summary") or None
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version(DISTRIBUTION)}"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; without arguments it prints the help.

    Args:
        argv: Arguments without the program name; `None` reads `sys.argv`.

    Returns:
        The exit code: 0 on success. Usage errors exit with code 2 through argparse.
    """
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0

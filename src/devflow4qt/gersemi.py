"""gersemi, the formatter for CMake."""

from collections.abc import Sequence
from pathlib import Path

from devflow4qt.formatters import Result
from devflow4qt.output import Output
from devflow4qt.programs import Program
from devflow4qt.sources import Group, Selection


class Gersemi:
    """The `Formatter` for `Language.CMAKE`."""

    def __init__(self, program: Program, work: Path, output: Output) -> None:
        """Take what a run has.

        Args:
            program: The gersemi of the run, which is installed.
            work: A private temporary folder of the run, which is there and empty.
            output: Where the message about wrong settings goes.
        """
        raise NotImplementedError

    def check(self, groups: Sequence[Group]) -> Selection:
        """Look at the settings, as `Formatter` says it."""
        raise NotImplementedError

    def format(self, groups: Sequence[Group]) -> Result:
        """Format the files, as `Formatter` says it."""
        raise NotImplementedError

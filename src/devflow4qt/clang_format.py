"""clang-format, the formatter for C and C++."""

from collections.abc import Sequence

from devflow4qt.formatters import Result
from devflow4qt.output import Output
from devflow4qt.programs import Program
from devflow4qt.sources import Group, Selection


class ClangFormat:
    """The `Formatter` for `Language.C` and `Language.CXX`."""

    def __init__(self, program: Program, output: Output) -> None:
        """Take what a run has.

        Args:
            program: The clang-format of the run, which is installed.
            output: Where the message about wrong settings goes.
        """
        raise NotImplementedError

    def check(self, groups: Sequence[Group]) -> Selection:
        """Look at the settings, as `Formatter` says it."""
        raise NotImplementedError

    def format(self, groups: Sequence[Group]) -> Result:
        """Format the files, as `Formatter` says it."""
        raise NotImplementedError

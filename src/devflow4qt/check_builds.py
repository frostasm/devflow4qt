"""The builds of `check`; so far only what the step `clang-tidy` needs of them."""

from devflow4qt.build import Ready


class Builds:
    """The builds of a run: their plans, and what has become of them."""

    exports_commands: bool = False
    strict: Ready | None = None

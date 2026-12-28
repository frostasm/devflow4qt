"""Samples of projects for `check`, and what more than one file of its tests uses."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import checking
from devflow4qt.check_result import Step
from devflow4qt.check_step import Part
from devflow4qt.output import Output
from devflow4qt.suggest import Arguments
from tests.samples_format import CPP_DONE, HEAD, SETTINGS

FORMAT: Final = Step.FORMAT
BUILD: Final = Step.BUILD
TEST: Final = Step.TEST
ASAN: Final = Step.ASAN
TIDY: Final = Step.CLANG_TIDY

# A project in which `format` has nothing to change.
FORMATTED: Final = {
    **SETTINGS,
    ".gitignore": "/build/\n",
    "CMakeLists.txt": HEAD,
    "src/a.cpp": CPP_DONE,
}

# What a stand-in does when it is asked: it raises an error, or something happens.
type Act = BaseException | Callable[[], None]


class StandIn:
    """A step that does what a test says, and notes each time that it is asked.

    Attributes:
        step: The step that it stands for.
        folders: The builds that it needs.
    """

    def __init__(
        self,
        step: Step,
        notes: list[str],
        acts: Mapping[str, Act] = {},
        folders: Sequence[str] = (),
    ) -> None:
        """Take what the step does.

        Args:
            step: As the attribute.
            notes: Gets a line such as `choose format` for each question.
            acts: What happens in `choose`, `prepare` and `run`; nothing without an entry.
            folders: As the attribute.
        """
        self.step = step
        self.folders = folders
        self._notes = notes
        self._acts = acts

    def _act(self, phase: str) -> None:
        self._notes.append(f"{phase} {self.step.value}")
        act = self._acts.get(phase)
        if isinstance(act, BaseException):
            raise act
        if act is not None:
            act()

    def choose(self) -> None:
        self._act("choose")

    def prepare(self) -> None:
        self._act("prepare")

    def needed(self) -> Iterable[Path]:
        return [Path(f"needed by {self.step.value}")]

    def run(self, held: object) -> str:
        self._act("run")
        return f"text of {self.step.value}"


def put_stand_ins(monkeypatch: pytest.MonkeyPatch, notes: list[str]) -> None:
    """Let every step but `format` be a stand-in that passes."""
    real = checking._parts

    def parts(
        project: Path, given: Arguments, output: Output, ending: ExitStack
    ) -> Sequence[Part]:
        return [
            part if part.step is FORMAT else StandIn(part.step, notes)
            for part in real(project, given, output, ending)
        ]

    monkeypatch.setattr(checking, "_parts", parts)


def told(*lines: str) -> str:
    """Return what these lines of the tool are on standard error."""
    return "".join(f"devflow4qt: {line}\n" for line in lines)

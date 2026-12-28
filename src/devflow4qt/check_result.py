"""What has become of each step of `check`, and what a run says about it at its end."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from typing import Final

from devflow4qt.output import Status, ToolError, listed
from devflow4qt.suggest import Arguments, offered, suggest


class Step(Enum):
    """A step of `check`, in the order of a run; the value is the name that a user types."""

    FORMAT = "format"
    BUILD = "build"
    TEST = "test"
    ASAN = "asan"
    CLANG_TIDY = "clang-tidy"


class State(Enum):
    """What has become of a step; the value says it in a line."""

    PASSED = "passed"
    FAILED = "failed"
    MISSING = "could not run"
    NOT_RUN = "did not run"
    LEFT_OUT = "was left out"


# What the last line names before the number of the steps that have passed.
_NOT_PASSED: Final = (State.FAILED, State.MISSING, State.NOT_RUN)
# The states of a step that has looked at something.
_CHECKED: Final = (State.PASSED, State.FAILED)


class StepError(ToolError):
    """A step has failed, and its message has a command that helps.

    Attributes:
        reason: The message without it: the last line has a command of its own.
    """

    def __init__(self, message: str, reason: str) -> None:
        """Say why the step has failed.

        Args:
            message: What stands in the line of the step.
            reason: As the attribute.
        """
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Outcome:
    """What has become of one step.

    Attributes:
        step: The step.
        state: How it has ended.
        text: In one line: what was looked at, why it failed and what helps, or why it
            was left out.
        seconds: How long it took; None when that does not count.
        reason: What the last line says in the place of `text`; empty for the same.
    """

    step: Step
    state: State
    text: str
    seconds: float | None = None
    reason: str = ""


def outcome_of(step: Step, error: ToolError) -> Outcome:
    """Return what has become of a step that an error has ended.

    Something that is missing keeps it from running; every other error is a failure.
    """
    state = State.MISSING if error.status is Status.MISSING else State.FAILED
    reason = error.reason if isinstance(error, StepError) else ""
    return Outcome(step, state, str(error), reason=reason)


def line_of(outcome: Outcome) -> str:
    """Return the line about a step, such as "build passed after 312 s: ..."."""
    line = f"{outcome.step.value} {outcome.state.value}"
    if outcome.seconds is not None:
        line += f" after {outcome.seconds:.0f} s"
    return f"{line}: {outcome.text}" if outcome.text else line


def finish(
    outcomes: Sequence[Outcome],
    given: Arguments,
    *,
    named: Collection[Step],
    changed: str,
) -> str:
    """Return the last line of a success, or raise the error that ends the run.

    Args:
        outcomes: Those of all steps of the run, in its order.
        given: The arguments of the run, with the named steps as its names.
        named: The steps that the user has named; none for a run of all.
        changed: What has changed during the run, such as "src/a.cpp" or "3 files";
            empty when nothing has, or nobody knows.

    Returns:
        The last line.

    Raises:
        ToolError: A step has failed or could not run, or none has passed. Its message
            is the last line, with the command that helps.
    """
    found = {
        state: [outcome for outcome in outcomes if outcome.state is state]
        for state in State
    }
    parts = [_named_as(found[state], state.value) for state in _NOT_PASSED]
    parts.append(_number_passed(len(found[State.PASSED])))
    left_out = found[State.LEFT_OUT]
    were = "was left out" if len(left_out) == 1 else "were left out"
    parts.append(_named_as(left_out, were))
    checked = [each.step.value for each in outcomes if each.state in _CHECKED]
    if named and checked and len(outcomes) < len(Step):
        were = "was" if len(checked) == 1 else "were"
        parts.append(f"only {listed(checked)} {were} checked")
    if changed:
        parts.append(
            "the result is not for one state of the project, because "
            f"{changed} changed during the run"
        )
    # The steps that decide the status.
    causes = found[State.FAILED] or found[State.MISSING]
    if not causes and found[State.PASSED]:
        return "; ".join(filter(None, parts))
    if len(causes) == 1:
        parts.append(f"{causes[0].step.value}: {causes[0].reason or causes[0].text}")
    if command := offered(suggest(_again(given, outcomes))):
        parts.append(f"to check again{command}")
    status = Status.FAILED
    if causes and causes[0].state is State.MISSING:
        status = Status.MISSING
    raise ToolError("; ".join(filter(None, parts)), status)


def _named_as(outcomes: Sequence[Outcome], words: str) -> str:
    """Return "test and asan failed" for the steps; empty without one."""
    if not outcomes:
        return ""
    return f"{listed([outcome.step.value for outcome in outcomes])} {words}"


def _number_passed(number: int) -> str:
    if not number:
        return "no step passed"
    return f"{number} step{'' if number == 1 else 's'} passed"


def _again(given: Arguments, outcomes: Sequence[Outcome]) -> Arguments:
    """Return the arguments of the run that helps after a failure.

    It names the steps that have failed or could not run. When the build is among them,
    nothing is known about what it has kept from running, so the run is the same again.
    """
    steps = [
        outcome.step
        for outcome in outcomes
        if outcome.state in (State.FAILED, State.MISSING)
    ]
    if not steps or Step.BUILD in steps:
        return given
    return replace(given, names=tuple(step.value for step in steps))

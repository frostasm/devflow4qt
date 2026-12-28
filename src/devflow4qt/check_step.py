"""What `check` knows of each of its steps, whatever the step does."""

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Final, Protocol

from devflow4qt.check_folders import Held
from devflow4qt.check_result import Step
from devflow4qt.output import Output, Status, ToolError, shown
from devflow4qt.sources import (
    Kind,
    NoRepositoryError,
    NoSettingsError,
    Selection,
    has_settings_without_git,
    select_for,
)

_ONLY_GIT: Final = "only git tells which files are those of the project"
# What a project lacks when a step that looks at files has no settings in it.
_NO_SETTINGS: Final = {
    Kind.FORMAT: "no .clang-format and no .gersemirc",
    Kind.CLANG_TIDY: "no .clang-tidy",
}


class LeftOutError(Exception):
    """A step has nothing to look at, or the project does not switch it on.

    Its text is for a user who has named the step, and so expects it.

    Attributes:
        reason: Why, in a few words.
        line: The same for the line of a step that nobody has named. Whoever does not want
            the step reads it in every run, so it says more only when no other line does.
        needs_other_arguments: As that of a `ToolError`, for a step that was named.
    """

    def __init__(
        self,
        reason: str,
        text: str = "",
        *,
        line: str = "",
        needs_other_arguments: bool = False,
    ) -> None:
        """Say why the step is left out.

        Args:
            reason: As the attribute.
            text: The same with what switches the step on, when `reason` does not say it.
            line: As the attribute; `reason` when it is empty.
            needs_other_arguments: As the attribute.
        """
        super().__init__(text or reason)
        self.reason = reason
        self.line = line or reason
        self.needs_other_arguments = needs_other_arguments


class Part(Protocol):
    """A step as a run of `check` uses it.

    A run asks all of its steps to `choose()`, then all that are left to `prepare()`, then
    looks at the folders and empties them, and only then does one step after the other
    `run()`. A step that has raised something is not asked again.

    Any of the three can raise `LeftOutError`, and `ToolError` for what is wrong. Before
    the first step, one with `Status.WRONG` ends the run; every other one is the result of
    the step.

    Attributes:
        step: Which one it is.
        folders: The names of the builds below `build/check` that it needs, such as
            "strict-gcc".
    """

    step: Step
    folders: Sequence[str]

    def choose(self) -> None:
        """Find out what there is to look at; this starts nothing but git."""
        ...

    def prepare(self) -> None:
        """Find the programs, and look at everything that can be wrong before the run."""
        ...

    def needed(self) -> Iterable[Path]:
        """Return what may not be in a folder that is emptied."""
        ...

    def run(self, held: Held) -> str:
        """Do the work of the step; a dry run only prints what a real run would start.

        Args:
            held: The folders of the run. Only a step with `folders` may use it.

        Returns:
            What stands in the line of the step behind "passed", such as what it has
            looked at. A step that has looked at nothing raises `LeftOutError` instead.
        """
        ...


def choose_files(project: Path, kind: Kind, output: Output) -> Selection:
    """Choose the files of a step that only git can name.

    Args:
        project: The folder of the project.
        kind: Which names and which settings count.
        output: Where the message of a git that fails goes.

    Raises:
        Stopped: A signal has asked the tool to stop.
        LeftOutError: The project is in no repository, or no file has settings.
        ToolError: There are settings, but git is not there; or git gives no list.
    """
    try:
        return select_for(project, kind, output)
    except NoRepositoryError as error:
        reason = f"{shown(project)} is in no git repository, and {_ONLY_GIT}"
        raise LeftOutError(reason, f"{reason}; git init makes it one") from error
    except NoSettingsError as error:
        raise LeftOutError(error.reason, str(error)) from error
    except ToolError as error:
        if error.status is not Status.MISSING:
            raise
        if has_settings_without_git(project, kind):
            raise ToolError(
                f"git is not there, and {_ONLY_GIT}; install git", Status.MISSING
            ) from error
        reason = f"{shown(project)} has {_NO_SETTINGS[kind]}"
        helps = "put one into this folder, and install git"
        raise LeftOutError(reason, f"{reason}; {helps}") from error

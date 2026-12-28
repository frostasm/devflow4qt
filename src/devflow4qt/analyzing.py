"""The step `clang-tidy` of `check`: its sources, the findings that count, its commands."""

import os
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Final

from devflow4qt.at_once import processors
from devflow4qt.check_builds import STRICT, Builds
from devflow4qt.check_folders import Held
from devflow4qt.check_result import Step
from devflow4qt.check_step import LeftOutError, choose_files
from devflow4qt.clang_tidy import ClangTidy
from devflow4qt.compile_commands import (
    COPY_FOLDER,
    Entry,
    hidden_in_unity,
    read_entries,
    uses_module,
)
from devflow4qt.looking import (
    NO_CHECKS,
    Look,
    SettingsFiles,
    named,
    write_commands,
)
from devflow4qt.names import counted
from devflow4qt.output import Output, ToolError, listed
from devflow4qt.programs import CLANG_TIDY, find_programs
from devflow4qt.sources import (
    ABOVE,
    IS_MODULE,
    MODULES,
    Group,
    Kind,
    LeftOut,
    files_that_count,
)

_SETTINGS: Final = ".clang-tidy"
JOBS: Final = "CMAKE_BUILD_PARALLEL_LEVEL"
# A longer number of jobs is a mistake, and `int()` refuses very long ones.
_NUMBER: Final = re.compile("[0-9]{1,9}")
_MOST_CHECKS: Final = 5  # in the line of the step

# Why a source is left out. Each stands behind one name or behind several.
_NOT_BUILT: Final = "not compiled by the step build"


class ClangTidyPart:
    """The step `clang-tidy`: it looks at the sources that the step `build` has compiled.

    Attributes:
        step: The step.
        folders: The build that it needs, which is that of the step `build`.
    """

    step: Step = Step.CLANG_TIDY
    folders: Sequence[str] = (STRICT,)

    def __init__(
        self, project: Path, jobs: int | None, builds: Builds, output: Output
    ) -> None:
        """Take what a run has.

        Args:
            project: The folder of the project.
            jobs: The number of `--jobs`; None without it.
            builds: The builds of the run. `strict` is there before `run()`.
            output: Where findings, commands and notices go.
        """
        self._project = project
        self._jobs = jobs
        self._builds = builds
        self._output = output
        self._groups: Sequence[Group] = ()
        self._left_out: list[LeftOut] = []
        self._version = ""
        # From `prepare()` on; a dry run without clang-tidy has no settings.
        self._settings: SettingsFiles
        self._sources: Mapping[Path, Path] = {}  # each with its settings file

    def choose(self) -> None:
        """Choose the sources, and let the build write down how it compiles them.

        Raises:
            Stopped: A signal has asked the tool to stop.
            LeftOutError: No source has settings, or only git could name the files and the
                project is in no repository.
            ToolError: Git is not there, or gives no list.
        """
        selection = choose_files(self._project, Kind.CLANG_TIDY, self._output)
        self._groups = selection.groups
        self._left_out += selection.left_out
        self._builds.exports_commands = True

    def prepare(self) -> None:
        """Find clang-tidy, and let it read the settings of all sources.

        Raises:
            Stopped: A signal has asked the tool to stop.
            LeftOutError: No source has settings that switch a check on.
            ToolError: With `Status.WRONG` for settings that clang-tidy does not accept; or
                it cannot be found, installed or started.
        """
        program = find_programs((CLANG_TIDY,), self._project, self._output)[CLANG_TIDY]
        self._version = program.version
        self._sources = {
            file: group.settings for group in self._groups for file in group.files
        }
        if self._output.dry_run and not program.path.exists():
            self._output.unknown(
                f"whether {CLANG_TIDY} accepts the settings, because it is not "
                "installed yet"
            )
            return
        tidy = ClangTidy(program, self._project, self._output)
        self._settings = SettingsFiles(tidy, self._output)
        others = [
            source
            for source, settings in self._sources.items()
            if not self._settings[settings].has_checks
        ]
        if len(others) == len(self._sources):
            # Others can have no settings at all, so this does not speak of each source.
            reason = f"no C or C++ source has a {_SETTINGS} that switches a check on, {ABOVE}"
            helps = "one with the line Checks: 'bugprone-*' in this folder does it"
            raise LeftOutError(reason, f"{reason}; {helps}")
        self._leave_out(others, NO_CHECKS)

    def needed(self) -> Iterable[Path]:
        """Return what may not be in a folder that is emptied: nothing of this step."""
        return ()

    def run(self, held: Held) -> str:
        """Look at the sources, and show each finding that counts.

        Args:
            held: The folders of the run, whose lock each clang-tidy keeps.

        Returns:
            What the step has looked at and found, for its line.

        Raises:
            Stopped: A signal has asked the tool to stop, or nobody reads the findings any
                more. No clang-tidy is running then.
            LeftOutError: The build has compiled none of the sources.
            ToolError: There is an error among the findings, a source cannot be read, or
                nobody knows how the sources were compiled.
        """
        if self._output.dry_run:
            return self._foretell()
        ready = self._builds.strict
        assert ready is not None  # noqa: S101 - this step runs only after `build`
        build = ready.chosen
        entries = self._compiled(build.folder)
        # Only now, because the build can have made some of them.
        files = files_that_count(self._project, self._output)
        modules = (path for path in files if path.suffix in MODULES)
        # clang-tidy cannot read the module that such a source imports.
        importing = {entry.file for entry in entries if uses_module(entry)}
        left_out = [*filter(self._settings.let_count, modules), *importing]
        self._leave_out(left_out, IS_MODULE)
        entries = [entry for entry in entries if entry.file not in importing]
        self._tell_left_out()
        if not entries:
            which = " and neither is nor imports a module of C++" if importing else ""
            raise LeftOutError(
                f"the step build compiles no source that has a {_SETTINGS}{which}"
            )
        folder = build.folder / COPY_FOLDER
        write_commands(self._settings.tidy, entries, folder, self._output)
        files |= self._sources.keys()  # what is looked at counts, wherever it is
        look = Look(self._settings, self._sources, files, build, self._output)
        variable = os.environ.get(JOBS, "")
        jobs = how_many_at_once(self._jobs, variable, processors())
        look.at(entries, jobs, held.lock)
        look.tell_commands()
        return self._outcome(look)

    def _foretell(self) -> str:
        """Say what a real run would do. The build does not exist for a dry run."""
        self._tell_left_out()
        self._output.unknown(
            f"the commands of {CLANG_TIDY}, because they have the options of the build"
        )
        sources = _sources_with(len(self._sources), self._version)
        return f"{sources}, as far as the build compiles them"

    def _leave_out(self, sources: Iterable[Path], reason: str) -> None:
        """Take sources out of the run, for a notice with this reason."""
        if paths := set(sources):
            self._left_out.append(LeftOut(reason, tuple(sorted(paths))))
            self._sources = {
                source: settings
                for source, settings in self._sources.items()
                if source not in paths
            }

    def _tell_left_out(self) -> None:
        for reason, paths in self._left_out:
            self._output.notice(f"left out: {named(paths)}: {reason}")

    def _compiled(self, build: Path) -> list[Entry]:
        """Return how the sources were compiled, and leave out those that were not.

        Raises:
            ToolError: Nobody knows it, or a unity build hides one of them.
        """
        entries = read_entries(build)
        compiled = {entry.file for entry in entries}
        missing = self._sources.keys() - compiled
        if hidden := missing & hidden_in_unity(entries):
            raise ToolError(
                f"a unity build hides {named(sorted(hidden))} from {CLANG_TIDY}; switch "
                "it off with -DCMAKE_UNITY_BUILD=OFF, or in CMakeLists.txt when it is "
                "set there"
            )
        self._leave_out(missing, _NOT_BUILT)
        return [entry for entry in entries if entry.file in self._sources]

    def _outcome(self, look: Look) -> str:
        """Return the text for the line of the step, or raise it after a failure."""
        checks = list(look.checks.values())
        no_errors = len(look.checks) - len(look.errors)
        text = summary(look.count, self._version, checks, no_errors)
        if look.unread:
            text = f"{CLANG_TIDY} could not read {named(look.unread)}; {text}"
        elif not look.errors:
            return text
        helps = "correct what is shown above"
        if look.errors:
            helps += f", or switch a check off in {_SETTINGS}"
        raise ToolError(f"{text}; {helps}")


def how_many_at_once(option: int | None, variable: str, processors: int) -> int:
    """Return how many clang-tidy run at the same time at most.

    Args:
        option: The number of `--jobs`; None without it.
        variable: The value of `CMAKE_BUILD_PARALLEL_LEVEL`; empty without it.
        processors: How many the tool may use.
    """
    if option is not None:
        return option
    if _NUMBER.fullmatch(variable) and int(variable) >= 1:
        return int(variable)
    return processors


def summary(count: int, version: str, checks: Sequence[str], no_errors: int) -> str:
    """Return what the step has looked at and found, for its line.

    Args:
        count: The number of the sources.
        version: That of clang-tidy.
        checks: The check of each finding.
        no_errors: How many of these findings are no errors.
    """
    sources = _sources_with(count, version)
    if not checks:
        return f"no finding in {sources}"
    numbers = Counter(checks).most_common()
    said = [f"{number} {check}" for check, number in numbers[:_MOST_CHECKS]]
    if len(numbers) == 1:
        said = [checks[0]]  # its number stands before it already
    if others := len(numbers) - len(said):
        said.append(counted(others, "other check"))
    text = f"{counted(len(checks), 'finding')} in {sources}: {listed(said)}"
    if no_errors:
        are = "is no error" if no_errors == 1 else "are no errors"
        text += f"; {counted(no_errors, 'finding')} {are}"
    return text


def _sources_with(count: int, version: str) -> str:
    """Return how many sources clang-tidy looks at, and which clang-tidy it is."""
    return f"{counted(count, 'source')} with {CLANG_TIDY} {version}".rstrip()

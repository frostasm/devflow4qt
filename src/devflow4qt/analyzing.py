"""The step `clang-tidy` of `check`: its sources, the findings that count, its commands."""

import os
import re
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final

from devflow4qt.at_once import at_once, processors
from devflow4qt.build_choice import Build
from devflow4qt.check_builds import STRICT, Builds
from devflow4qt.check_folders import Held
from devflow4qt.check_result import Step
from devflow4qt.check_step import LeftOutError, choose_files
from devflow4qt.clang_tidy import Answer, ClangTidy, Settings, read_answer
from devflow4qt.compile_commands import (
    COPY_FOLDER,
    Entry,
    hidden_in_unity,
    options_to_ask,
    read_entries,
    write_copy,
)
from devflow4qt.names import counted, some
from devflow4qt.output import Output, ToolError, listed, shown, write
from devflow4qt.process import Command, NoAnswerError, ask_bytes
from devflow4qt.programs import CLANG_TIDY, find_programs
from devflow4qt.sources import (
    ABOVE,
    Group,
    Kind,
    LeftOut,
    clang_tidy_settings_above,
    files_that_count,
)

LIMIT_S: Final = 600.0  # for one source
PROGRESS_S: Final = 30.0  # between two lines about what is done
_SETTINGS: Final = ".clang-tidy"
_JOBS: Final = "CMAKE_BUILD_PARALLEL_LEVEL"
# A longer number of jobs is a mistake, and `int()` refuses very long ones.
_NUMBER: Final = re.compile("[0-9]{1,9}")
_MODULES: Final = (".ixx", ".cppm")
_MOST_CHECKS: Final = 5  # in the line of the step

# Why a source is left out. Each stands behind one name or behind several.
_NO_CHECKS: Final = "below a .clang-tidy that switches off every check"
_NOT_BUILT: Final = "not compiled by the step build"
_IS_MODULE: Final = "modules of C++ are not supported"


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
        self._settings: _SettingsFiles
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
        self._settings = _SettingsFiles(tidy, self._output)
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
        self._leave_out(others, _NO_CHECKS)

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
        modules = (path for path in files if path.suffix in _MODULES)
        self._leave_out(filter(self._settings.let_count, modules), _IS_MODULE)
        self._tell_left_out()
        if not entries:
            raise LeftOutError(
                f"the step build compiles no source that has a {_SETTINGS}"
            )
        self._write_commands(entries, build.folder / COPY_FOLDER)
        files |= self._sources.keys()  # what is looked at counts, wherever it is
        look = _Look(self._settings, self._sources, files, build, self._output)
        variable = os.environ.get(_JOBS, "")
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
            self._output.notice(f"left out: {_names(paths)}: {reason}")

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
                f"a unity build hides {_names(sorted(hidden))} from {CLANG_TIDY}; switch "
                "it off with -DCMAKE_UNITY_BUILD=OFF, or in CMakeLists.txt when it is "
                "set there"
            )
        self._leave_out(missing, _NOT_BUILT)
        return [entry for entry in entries if entry.file in self._sources]

    def _write_commands(self, entries: Sequence[Entry], folder: Path) -> None:
        """Write the commands of the build for clang-tidy, without what clang refuses."""
        refused = self._settings.tidy.refused_options(options_to_ask(entries))
        if refused:
            # A value can be a path, such as that of a file for each source.
            names = sorted({option.partition("=")[0] for option in refused})
            self._output.notice(
                f"clang does not know these options of the build, so {CLANG_TIDY} works "
                f"without them: {some(names, str)}"
            )
        write_copy(entries, refused, folder)

    def _outcome(self, look: "_Look") -> str:
        """Return the text for the line of the step, or raise it after a failure."""
        checks = list(look.checks.values())
        no_errors = len(look.checks) - len(look.errors)
        text = summary(look.count, self._version, checks, no_errors)
        if look.unread:
            text = f"{CLANG_TIDY} could not read {_names(look.unread)}; {text}"
        elif not look.errors:
            return text
        helps = "correct what is shown above"
        if look.errors:
            helps += f", or switch a check off in {_SETTINGS}"
        raise ToolError(f"{text}; {helps}")


class _SettingsFiles(dict[Path, Settings]):
    """The settings files of a run. Each is read once, when it is asked for."""

    def __init__(self, tidy: ClangTidy, output: Output) -> None:
        super().__init__()
        self.tidy = tidy
        self._output = output
        self._told = set[str]()

    def __missing__(self, path: Path) -> Settings:
        """Read a settings file, and name what clang-tidy does not know in it."""
        self[path] = self.tidy.read_settings(path)
        for unknown in self[path].unknown:
            if unknown not in self._told:  # by settings that inherit the same
                self._told.add(unknown)
                self._output.notice(unknown)
        return self[path]

    def let_count(self, path: Path) -> bool:
        """Whether findings in a file count, and it is not code of others.

        For a header clang-tidy itself takes the settings of the source.
        """
        settings = clang_tidy_settings_above(path)
        return settings is None or self[settings].has_checks


class _Look:
    """The look of clang-tidy at the sources, and what has come out.

    Attributes:
        count: The number of the sources.
        checks: The check of each finding that counts, by its key, in the order in which
            they were shown.
        errors: Those of them that are errors for a source, with the first such source and
            the name of the file for its command.
        unread: The sources for which nobody can trust the findings.
    """

    def __init__(
        self,
        settings: _SettingsFiles,
        sources: Mapping[Path, Path],
        files: Collection[Path],
        build: Build,
        output: Output,
    ) -> None:
        """Take what the step has prepared.

        Args:
            settings: The settings files, with their clang-tidy.
            sources: The sources, each with its settings file.
            files: The files in which findings count.
            build: The build that has compiled the sources, with the copy of its commands.
            output: Where findings, commands and notices go.
        """
        self._settings = settings
        self._sources = sources
        self._files = files
        self._build = build
        self._output = output
        self.count = 0
        self.checks: dict[object, str] = {}
        self.errors: dict[object, tuple[Path, str]] = {}
        self.unread: list[Path] = []

    def at(self, entries: Iterable[Entry], jobs: int, lock: int | None) -> None:
        """Look at sources, several at the same time.

        What is found is shown in the order of the sources, as soon as all before are done.

        Args:
            entries: How they were compiled.
            jobs: How many clang-tidy run at the same time at most.
            lock: The open folder with a lock that each of them keeps.
        """
        folders = {entry.file: entry.folder for entry in entries}
        self.count = len(folders)
        next_line = time.monotonic() + PROGRESS_S

        def look(source: Path) -> Answer:
            command = self._command(source)
            helps = "switch off checks that take long, such as clang-analyzer-*"
            try:
                answer = ask_bytes(command, limit=LIMIT_S, helps=helps, lock=lock)
            except NoAnswerError as error:
                return Answer(errors=(str(error),))
            return read_answer(answer, folders[source])

        def tell(done: int) -> None:
            nonlocal next_line
            if time.monotonic() >= next_line:
                next_line = time.monotonic() + PROGRESS_S
                self._output.last(
                    f"{CLANG_TIDY}: {done} of {self.count} sources are done"
                )

        at_once(look, sorted(folders), jobs=jobs, each=self._take, waiting=tell)

    def _command(self, source: Path, names: Collection[str] = ()) -> Command:
        """Return the command for a source, with the variables of the build.

        clang finds headers by them as the compiler does, such as by `CPATH`.
        """
        settings = self._settings[self._sources[source]]
        commands, preset = self._build.folder / COPY_FOLDER, self._build.preset
        command = self._settings.tidy.command(source, settings, commands, names)
        if preset is None:
            return command
        return replace(command, changes=preset.changes, untold=preset.untold)

    def _take(self, source: Path, answer: Answer) -> None:
        """Show what is new in the answer about a source, and keep it."""
        if messages := "\n".join(filter(None, (*answer.errors, answer.rest))):
            self._output.failure(self._command(source).text(), messages)
        if answer.errors:
            self.unread.append(source)
        blocks = []
        for finding in answer.findings:
            is_ours = finding.path in self._files
            if not (is_ours and self._settings.let_count(finding.path)):
                continue
            if finding.key not in self.checks:
                self.checks[finding.key] = finding.check
                blocks.append(f"{finding.block}\n")
            if finding.is_error:
                self.errors.setdefault(finding.key, (source, finding.name))
        if blocks:
            write(sys.stdout, "".join(blocks))

    def tell_commands(self) -> None:
        """Print the command that looks again at the first source with an error.

        For a header that is the first source that includes it. The commands of the other
        sources are details.
        """
        names = defaultdict[Path, list[str]](list)
        for source, name in self.errors.values():
            names[source].append(name)
        printed = list(names) if self._output.verbose else list(names)[:1]
        more = ""
        if others := len(names) - len(printed):
            more = f" (--verbose has this for {counted(others, 'more source')})"
        for source in printed:
            self._output.last(
                "after you have corrected that, this looks at "
                f"{_names([source])} again{more}:"
            )
            self._output.command(self._command(source, names[source]).text())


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


def _names(paths: Iterable[Path]) -> str:
    """Return paths as they are reached from the current folder, at most ten."""
    return some([shown(os.path.relpath(path)) for path in paths], str)

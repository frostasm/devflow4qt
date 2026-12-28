"""The settings files of a run, the commands for clang-tidy, and its look at sources."""

import os
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final

from devflow4qt.at_once import at_once
from devflow4qt.build_choice import Build
from devflow4qt.clang_tidy import (
    Answer,
    ClangTidy,
    Finding,
    Settings,
    read_answer,
)
from devflow4qt.compile_commands import (
    COPY_FOLDER,
    Entry,
    options_to_ask,
    write_copy,
)
from devflow4qt.names import counted, some
from devflow4qt.output import Output, listed, shown, write
from devflow4qt.process import Command, NoAnswerError, ask_bytes
from devflow4qt.programs import CLANG_TIDY
from devflow4qt.sources import clang_tidy_settings_above

LIMIT_S: Final = 600.0  # for one source
PROGRESS_S: Final = 30.0  # between two lines about what is done
# Why a file is left out, behind its name.
NO_CHECKS: Final = "below a .clang-tidy that switches off every check"


class SettingsFiles(dict[Path, Settings]):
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


def write_commands(
    tidy: ClangTidy, entries: Sequence[Entry], folder: Path, output: Output
) -> None:
    """Write the commands of a build for clang-tidy, without what clang refuses.

    Args:
        tidy: The clang-tidy of the run.
        entries: The commands of the sources that it will look at.
        folder: Where the copy of the commands is written; this makes the folder.
        output: Where the notice about left out options goes.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: clang-tidy cannot be started, or the copy cannot be written.
    """
    refused = tidy.refused_options(options_to_ask(entries))
    if refused:
        # A value can be a path, such as that of a file for each source.
        names = sorted({option.partition("=")[0] for option in refused})
        output.notice(
            f"clang does not know these options of the build, so {CLANG_TIDY} works "
            f"without them: {some(names, str)}"
        )
    write_copy(entries, refused, folder)


def _every(_: Finding) -> bool:
    return True


class Look:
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
        settings: SettingsFiles,
        sources: Mapping[Path, Path],
        files: Collection[Path],
        build: Build,
        output: Output,
        *,
        counts: Callable[[Finding], bool] = _every,
    ) -> None:
        """Take what the step has prepared.

        Args:
            settings: The settings files, with their clang-tidy.
            sources: The sources, each with its settings file.
            files: The files in which findings count.
            build: The build that has compiled the sources, with the copy of its commands.
            output: Where findings, commands and notices go.
            counts: Chooses among the findings that count by these files and settings.
                It is asked before a finding of an earlier source is left out, because
                each source can give other notes. Errors of clang count without it.
        """
        self._settings = settings
        self._sources = sources
        self._files = files
        self._build = build
        self._output = output
        self._counts = counts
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
            if not self._counts(finding):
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
                f"{named([source])} again{more}:"
            )
            self._output.command(self._command(source, names[source]).text())


def named(paths: Iterable[Path]) -> str:
    """Return paths as they are reached from the current folder, at most ten."""
    return some(_from_here(paths), str)


def all_named(paths: Iterable[Path]) -> str:
    """Return all paths as they are reached from the current folder."""
    return listed(_from_here(paths))


def _from_here(paths: Iterable[Path]) -> list[str]:
    return [shown(os.path.relpath(path)) for path in paths]

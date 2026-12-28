"""The build of the hook for a push, in a folder that a later push uses again.

The folder keeps what was made in it, and nothing else: each run configures it from nothing.
`check_folders.py` proves whose it is, empties it, and removes entries of it. This module
only decides when, in this order:

1. `Held.look()` proves that the folder may be emptied. Only then its mark is read.
2. With a mark it is kept, otherwise it is emptied.
3. The mark goes, and then the cache of CMake and what else the last run has written down.
4. CMake configures the folder.
5. The step of the caller makes files and looks at sources.
6. The new mark is written.

When a folder that was kept has another Qt or compiler than its mark says, or when CMake
fails in it or a file cannot be made, `Held.empty_again()` empties it after all, and 3 to 6
follow once more. A run that is stopped or killed leaves a folder without a mark, so the
next one empties it.
"""

import itertools
import os
import re
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import replace
from pathlib import Path
from typing import Final, NamedTuple, override

from devflow4qt.build import Configured, Plan, Steps, build_targets, configure
from devflow4qt.build_choice import NINJA_GENERATOR, OwnBuild
from devflow4qt.check_builds import (
    STRICT,
    Builds,
    about_compilers,
    check_cmake_version,
)
from devflow4qt.check_folders import FINISHED, HOOK, Held, held
from devflow4qt.cmake import CACHE, Model
from devflow4qt.compile_commands import (
    COMPILE_COMMANDS,
    COPY_FOLDER,
    Entry,
    read_entries,
)
from devflow4qt.folder import BUILDS
from devflow4qt.foretell import foretell
from devflow4qt.looking import named
from devflow4qt.output import (
    LostOutputError,
    Output,
    PassingError,
    ToolError,
    shown,
)
from devflow4qt.process import Command, ask_bytes, run
from devflow4qt.programs import Program, versions_of_the_tool
from devflow4qt.qt import qts_of_files
from devflow4qt.suggest import Arguments

PLACE: Final = Path(BUILDS, "pre-push")  # from the folder of a project
_OWN: Final = OwnBuild(
    name=STRICT,
    place=PLACE / STRICT,
    build_type="Release",
    defaults={},
    fills_preset=True,
    is_sanitized=False,
    prefers_gcc=True,
    # Only the files for Ninja name what a source needs before it is compiled, and
    # clang-tidy cannot look at a source within another one.
    overrides={"CMAKE_UNITY_BUILD": "OFF", "CMAKE_EXPORT_COMPILE_COMMANDS": "ON"},
    generator=NINJA_GENERATOR,
    options=("--compile-no-warning-as-error",),
)
# What goes out of a folder that is used again, in this order: the mark, the settings, the
# commands, the answers of the file API, and the copy of the commands for clang-tidy.
_OF_THE_LAST_RUN: Final = (FINISHED, CACHE, COMPILE_COMMANDS, ".cmake", COPY_FOLDER)

# About how many files Ninja is asked at once. Linux takes only 2 MiB for all arguments.
_MOST_FILES: Final = 5000
# What Ninja prints for `-t query` about one file. It has inputs only when a rule makes it.
_LINES: Final = r"(?:    .*\n)*"
_ANSWER: Final = re.compile(
    rf"(?P<name>.*):\n(?:  input: .*\n(?P<inputs>{_LINES})(?:  validations:\n{_LINES})?)?"
    rf"  outputs:\n{_LINES}(?:  validation for:\n{_LINES})?"
)
# The input that is compiled has no mark; the others have `|`, or `||` when a change of them
# is no reason to compile again.
_INPUT: Final = re.compile(r"    (?P<mark>\|{1,2} )?(?P<name>.*)\n")
# The binary form of a precompiled header. Its text is there after configuring.
_BINARY_HEADER: Final = re.compile(r"/cmake_pch[^/]*\.(?:gch|pch)\Z")
# The file of a module of C++20 for clang and for GCC, at the end of a name or among the
# options that the scan of a source has written into a file beside its object.
_MODULE: Final = re.compile(r"\.(?:pcm|gcm)(?=[\"\s]|\Z)")
_OF_THE_SCAN: Final = ".modmap"


class NotMadeError(ToolError):
    """The project cannot be configured, or a file that a source needs cannot be made.

    In a folder that is used again a file of an earlier run can be the cause, so `HookBuild`
    empties it then. `reason` says why.
    """


class HookBuild:
    """The build of a run of the hook, in `build/pre-push` of the project."""

    def __init__(self, project: Path, given: Arguments, output: Output) -> None:
        """Take what the run has.

        Args:
            project: The folder of the project.
            given: The arguments of the run.
            output: Where commands and notices go.
        """
        self._project = project
        self._output = output
        # A command that is offered for another Qt is one of `build`: it makes `build/dev`
        # with this Qt, and later pushes take it over.
        given = replace(given, command="build", names=())
        self._builds = Builds(project, given, output)
        self._plan: Plan | None = None

    def plan(self) -> bool:
        """Plan the build, and change nothing in the project.

        A dry run prints how the folder would be configured, and says what nobody knows
        before that.

        Returns:
            Whether `run()` can follow. In a dry run it cannot.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: Something is wrong or missing, or a dry run finds a folder that may
                not be emptied.
        """
        self._plan = self._builds.plan(_OWN, _Steps())
        if not self._output.dry_run:
            return True
        with self._hold() as folders:
            self._keep_or_empty(folders)
            folders.remove_in(STRICT, *_OF_THE_LAST_RUN)
        if plan := self._plan:  # without CMake all was said with the plan
            choice = plan.choice
            foretell(str(_OWN.place), choice.certain, choice.expected, "", self._output)
            run(plan.command, self._output)
        self._output.unknown(
            "which files are made then, and through which sources clang-tidy looks at the "
            "lines, because only the configured build says it"
        )
        return False

    def run[T](self, step: Callable[["Made"], T]) -> T:
        """Configure the project after `plan()`, and hand the build to a function.

        When that does not work in a folder that is used again, both is done once more in an
        empty one. An error of the function is no reason for it, unless it is a
        `NotMadeError`.

        Args:
            step: Makes what some sources need, and looks at them.

        Returns:
            What the step returns.

        Raises:
            Stopped: A signal has asked the tool to stop.
            NotMadeError: The project cannot be configured, or a file cannot be made, in a
                folder that was empty before.
            ToolError: The folder may not be used, or the step has ended the run.
        """
        with self._hold() as folders:
            tools = self._keep_or_empty(folders)
            if tools is not None:
                try:
                    return self._once(folders, step, tools)
                except NotMadeError as error:
                    self._output.detail(str(error))
                    self._output.last(
                        f"{_OWN.place} is emptied, and all is done once more, because "
                        f"{error.reason}"
                    )
                folders.empty_again(STRICT)
            return self._once(folders, step)

    def _hold(self) -> AbstractContextManager[Held]:
        """Keep other runs of the hook out of the project."""
        return held(self._project, self._output, place=PLACE, words=HOOK)

    def _keep_or_empty(self, folders: Held) -> str | None:
        """Keep the folder when the last run in it has come to its end, or else empty it.

        Returns:
            The mark: with which Qt and compilers the folder was made that is kept; None
            for an empty one.
        """
        folders.look([STRICT], self._builds.needed(_OWN))
        tools = folders.finished(STRICT)
        if tools is not None:
            folders.keep(STRICT)
        folders.empty()
        return tools

    def _once[T](
        self, folders: Held, step: Callable[["Made"], T], before: str | None = None
    ) -> T:
        """Configure the folder, call the step, and write the mark.

        Args:
            folders: The folder of the run.
            step: As for `run()`.
            before: The mark of a folder that is used again; None for an empty one.
        """
        assert self._plan is not None  # noqa: S101 - `plan()` comes first
        folders.begin(STRICT)
        folders.remove_in(STRICT, *_OF_THE_LAST_RUN)
        with _as_not_made(
            "the project cannot be configured with what an earlier run has left in it"
        ):
            configured = configure(self._plan, folders.lock, self._output)
        tools = _tools(configured.model)
        if before is not None and before != tools:
            # Ninja does not notice another compiler behind the same path.
            why = f"it was made {shown(before)}, and now it is made {tools}"
            raise NotMadeError(why, reason=why)
        try:
            made = Made(configured, self._output, is_used_again=before is not None)
            result = step(made)
        except NotMadeError:
            raise
        except ToolError:
            # Nothing was stopped in the middle, so the next run can use the folder.
            with suppress(ToolError):  # the first error says more
                folders.finish(STRICT, tools)
            raise
        folders.finish(STRICT, tools)
        return result


class _Steps(Steps):
    """What the hook says about its build before that begins."""

    builds = False

    @override
    def check_cmake(self, cmake: Program) -> None:
        can = "can leave it to the hook whether a warning is an error"
        check_cmake_version(cmake, "the hook", can)


class Made:
    """The configured build, in which files can be made.

    Attributes:
        build: The build.
        lock: The open folder with the lock of the run; None without one.
        is_used_again: Whether files of an earlier run are in the folder.
        described: The folder with its build type, its Qt and its compilers, for a message.
        entries: How the build compiles its sources, also those that nobody has compiled.
    """

    def __init__(
        self, configured: Configured, output: Output, *, is_used_again: bool
    ) -> None:
        """Read how the build compiles its sources.

        Args:
            configured: What `configure()` has returned.
            output: Where commands and messages go.
            is_used_again: As the attribute.

        Raises:
            ToolError: CMake has written no commands, or they cannot be read.
        """
        self._configured = configured
        self._output = output
        self._needs: dict[Path, tuple[str, ...]] = {}  # of the object files
        self.build = configured.plan.chosen
        self.lock = configured.lock
        self.is_used_again = is_used_again
        compilers = about_compilers(configured.model)
        self.described = ", ".join(filter(None, (configured.described, compilers)))
        self.entries: Sequence[Entry] = read_entries(
            self.build.folder, only_compiled=False
        )

    def make_for(self, entries: Iterable[Entry], *, is_needed: bool = True) -> bool:
        """Make what sources need before they are compiled, such as generated headers.

        After a failure this can be called again, also for the same sources.

        Args:
            entries: How the sources are compiled.
            is_needed: Whether the run cannot go on without these files.

        Returns:
            Whether all of them are there. Otherwise the messages of the programs were
            shown.

        Raises:
            Stopped: A signal has asked the tool to stop.
            NotMadeError: A file is needed and cannot be made, or Ninja does not know the
                source.
            ToolError: Ninja answers too late, or in a form that nobody knows.
        """
        entries = list(entries)
        if not entries:
            return True
        try:
            self._ask(entries)
            self._make(entries)
        except NotMadeError as error:
            if is_needed:
                raise
            self._output.notice(
                f"{error.reason}, see above; the hook goes on without that"
            )
            return False
        return True

    def _ask(self, entries: Sequence[Entry]) -> None:
        """Let Ninja say what sources need, unless it has said it before."""
        names = {
            entry.object: os.path.relpath(entry.object, entry.folder)
            for entry in entries
            if entry.object not in self._needs
        }
        if not names:
            return
        who = _who_needs(entries)
        rules = self._query(names.values(), who)
        sources = [source for rule in rules.values() if rule for source in rule.sources]
        # A source itself has to be made only when there is a rule for it.
        of_sources = self._query(sources, who)
        for path, name in names.items():
            rule = rules[name] or _Rule((), ())
            self._needs[path] = (
                *(source for source in rule.sources if of_sources[source]),
                *(
                    file
                    for file in rule.others
                    # A module is no target, and comes only with the source of it.
                    if not (_BINARY_HEADER.search(file) or _MODULE.search(file))
                ),
            )

    def _query(self, files: Iterable[str], who: str) -> Mapping[str, "_Rule | None"]:
        """Ask Ninja about files.

        Args:
            files: Their names, as Ninja has them.
            who: What this is for, as `_who_needs()` says it.
        """
        rules: dict[str, _Rule | None] = {}
        for names in itertools.batched(dict.fromkeys(files), _MOST_FILES):
            rules |= self._query_at_once(names, who)
        return rules

    def _query_at_once(
        self, names: tuple[str, ...], who: str
    ) -> Mapping[str, "_Rule | None"]:
        """Ask Ninja about files that fit in one command, each named once."""
        build, ninja = self.build, self._configured.plan.ninja
        query = ("-C", str(build.place), "-t", "query", *names)
        command = Command((str(ninja.path), *query), build.project)
        answer = ask_bytes(command, lock=self.lock)
        if answer.returncode != 0:
            self._output.failure(command.text(), os.fsdecode(answer.stderr))
            reason = f"Ninja does not say what {who}"
            raise NotMadeError(f"{reason}; see its message above", reason=reason)
        rules = read_query(os.fsdecode(answer.stdout), names)
        if rules is None:
            known = versions_of_the_tool()[ninja.name]
            raise ToolError(
                f"nobody knows what {who}, because this tool does not understand the "
                f"answer of Ninja {ninja.version}, the version of {ninja.origin}; name "
                f"another one, such as {known}, in the group dev of pyproject.toml and run "
                "uv lock"
            )
        return rules

    def _make(self, entries: Sequence[Entry]) -> None:
        """Make what Ninja has named for sources."""
        # A dict as a set that keeps its order.
        needs = dict.fromkeys(
            name for entry in entries for name in self._needs[entry.object]
        )
        reason = f"not all files can be made that {_who_needs(entries)}"
        with _as_not_made(reason, f"{reason}; correct what is reported above"):
            build_targets(self._configured, list(needs), self._output)


class _Rule(NamedTuple):
    """How Ninja makes a file.

    Attributes:
        sources: What it is made of, such as the source of an object file.
        others: What else has to be there before.
    """

    sources: tuple[str, ...]
    others: tuple[str, ...]


def read_query(text: str, names: Iterable[str]) -> Mapping[str, _Rule | None] | None:
    """Read what `ninja -t query` prints.

    Args:
        text: The answer.
        names: The files about which Ninja was asked, each once.

    Returns:
        How each file is made; None for one without a rule. When the answer has another
        form than is known, None in the place of all.
    """
    rules: dict[str, _Rule | None] = {}
    place = 0
    for name in names:
        found = _ANSWER.match(text, place)
        if found is None or found["name"] != name:
            return None
        place = found.end()
        rules[name] = None if found["inputs"] is None else _rule(found["inputs"])
    return rules if place == len(text) else None


def _rule(lines: str) -> _Rule:
    """Read the lines with the inputs of a file."""
    inputs = [(found["mark"], found["name"]) for found in _INPUT.finditer(lines)]
    return _Rule(
        sources=tuple(name for mark, name in inputs if not mark),
        others=tuple(name for mark, name in inputs if mark),
    )


def _who_needs(entries: Iterable[Entry]) -> str:
    """Return `a.cpp needs before it is compiled` for the sources of some entries."""
    sources = sorted({entry.file for entry in entries})
    needs = "needs before it is" if len(sources) == 1 else "need before they are"
    return f"{named(sources)} {needs} compiled"


def uses_module(entry: Entry) -> bool:
    """Whether a source is a module of C++20 or imports one, by the scan of its build.

    What the source needs has to be made before.
    """
    try:
        options = Path(f"{entry.object}{_OF_THE_SCAN}").read_bytes()
    except FileNotFoundError:
        return False
    return _MODULE.search(os.fsdecode(options)) is not None


def _tools(model: Model) -> str:
    """Return the Qt and the compilers of a build, for its mark and for a message."""
    qt = next(iter(qts_of_files(model.files)), None)
    with_qt = f"with {qt}" if qt else "without Qt 6"
    return ", ".join(filter(None, (with_qt, about_compilers(model))))


@contextmanager
def _as_not_made(reason: str, message: str = "") -> Generator[None]:
    """Turn a failure that a file of an earlier run can cause into a `NotMadeError`.

    Args:
        reason: Why the folder is emptied when it was used before.
        message: What the error says; empty for the message that it has.
    """
    try:
        yield
    except (LostOutputError, PassingError):  # they say nothing about the folder
        raise
    except ToolError as error:
        raise NotMadeError(
            message or str(error), error.status, reason=reason
        ) from error

"""What the hook for a push looks at with clang-tidy, what counts, and its last line."""

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.at_once import at_once
from devflow4qt.changed_lines import ALL, Lines, has_lone_return
from devflow4qt.clang_tidy import Finding
from devflow4qt.compile_commands import (
    COPY_FOLDER,
    Entry,
    hidden_in_unity,
    uses_module,
)
from devflow4qt.hook_build import Made, NotMadeError
from devflow4qt.includers import RefusedError, ask_includes, places_in
from devflow4qt.looking import (
    NO_CHECKS,
    Look,
    SettingsFiles,
    all_named,
    named,
    write_commands,
)
from devflow4qt.names import counted
from devflow4qt.output import Output, ToolError, listed, shown
from devflow4qt.programs import CLANG_TIDY
from devflow4qt.pushed import Push
from devflow4qt.qt import real_path
from devflow4qt.sources import HEADERS, IS_MODULE, MODULES, files_that_count
from devflow4qt.suggest import Arguments, offered, suggest

# Why a changed file is not looked at. Each stands behind one name or behind several.
_NO_SETTINGS: Final = "no .clang-tidy in the folder or above it"
_NOT_BUILT: Final = "not compiled by the build of the hook"
_USES_MODULE: Final = "modules of C++ and sources that import them are not supported"
_NOT_INCLUDED: Final = (
    "included by no source of the build of the hook for which a check is switched on"
)
# How to get rid of a unity build that the hook itself cannot switch off.
_WITHOUT_UNITY: Final = (
    "take the property UNITY_BUILD of the target, or set(CMAKE_UNITY_BUILD ON), out of "
    "CMakeLists.txt, and give -DCMAKE_UNITY_BUILD=ON to the builds that shall have it"
)


@dataclass(frozen=True)
class Changed:
    """What a push has changed, and what clang-tidy can look at in the project.

    Attributes:
        lines: The lines that count in each changed file.
        settings: The settings files of the run.
        sources: Every source of the project that has a settings file, with this one.
    """

    lines: Mapping[Path, Lines]
    settings: SettingsFiles
    sources: Mapping[Path, Path]

    def has(self, finding: Finding) -> bool:
        """Whether a finding or one of its notes is in a changed line."""
        places = ((finding.path, finding.line), *finding.notes)
        return any(line in self.lines.get(path, ()) for path, line in places)


class Result(NamedTuple):
    """What has come out of the look at a push.

    Attributes:
        files: Each changed file, with None when clang-tidy has looked at it, and
            otherwise with the reason.
        errors: The number of the findings in changed lines that are errors.
        no_errors: The number of the other ones.
        unread: The sources that clang could not read, so that nobody knows all findings.
        used: The sources of the build, and all files that those looked at include. The
            links of their folders are resolved, and are there too, but for those on the
            way to the folder of the build. A file that is a link has its own name, and
            that of the file to which it leads is there too.
    """

    files: Mapping[Path, str | None]
    errors: int
    no_errors: int
    unread: tuple[Path, ...]
    used: frozenset[Path]


def look_at_changes(
    changed: Changed, made: Made, jobs: int, given: Arguments, output: Output
) -> Result:
    """Look at the changed files, and show each finding in a changed line.

    Args:
        changed: The changed lines and the sources of the project.
        made: The configured build.
        jobs: How many clang-tidy or compilers run at the same time at most.
        given: The arguments of the run, for the command that runs it again.
        output: Where findings, messages and notices go.

    Raises:
        Stopped: A signal has asked the tool to stop, or nobody reads the findings any
            more.
        NotMadeError: A file that a changed source needs cannot be made.
        ToolError: A changed file cannot be looked at although it should, or a program
            cannot be started.
    """
    if not made.entries:
        raise ToolError(
            f"the build in {named([made.build.folder])} compiles no source, so nobody "
            f"knows how {CLANG_TIDY} has to read one; let the project build its sources, "
            "such as by an option in the preset strict-gcc"
        )
    changed = _with_sure_numbers(changed, output)
    includes = _Includes(made, jobs)
    choice = _Choice(changed, made, includes, given, output)
    choice.take_sources()
    choice.take_headers()
    look = _look(changed, made, choice, jobs, output) if choice.sources else None
    _tell_filters(changed, choice, output)
    _tell_left_out(choice.left_out, output)
    checks, errors = (look.checks, look.errors) if look else ({}, {})
    return Result(
        files={path: choice.left_out.get(path) for path in changed.lines},
        errors=len(errors),
        no_errors=len(checks) - len(errors),
        unread=tuple(look.unread) if look else (),
        used=frozenset(includes.sources).union(
            *(includes.known.get(source, ()) for source in choice.sources)
        )
        - _links_to(made.build.folder),
    )


def _links_to(folder: Path) -> frozenset[Path]:
    """Return the links on the way to the build folder, as `ask_includes()` names them.

    No project has to have them in git: a `build` that is a link to another disk is one of
    this computer, and `/build/` in `.gitignore` does not match it.
    """
    way = (folder, *folder.parents)
    return frozenset(
        real_path(each.parent) / each.name for each in way if each.is_symlink()
    )


def _with_sure_numbers(changed: Changed, output: Output) -> Changed:
    """Let all lines count of the files in which clang gives them other numbers."""
    if not (files := sorted(filter(has_lone_return, changed.lines))):
        return changed
    output.notice(
        f"all lines of {named(files)} count, because git and clang number them in another "
        "way: a carriage return stands there without a line feed"
    )
    return replace(changed, lines={**changed.lines, **dict.fromkeys(files, ALL)})


class _Includes:
    """Which files the sources of a build include. Each source is asked about once.

    Attributes:
        sources: All sources of the build, each with its entries.
        known: What a source includes, and itself.
        unknown: The sources of which nobody knows it, with what the compiler has said;
            None when something that a source needs cannot be made.
        named: The files that the compiler names as places in what it says about sources of
            which nobody knows it, each with these sources.
        modules: The sources that are modules of C++ or import one. Nobody asks about them,
            because the files of these modules are not there.
    """

    def __init__(self, made: Made, jobs: int) -> None:
        self._made = made
        self._jobs = jobs
        preset = made.build.preset
        self._variables = preset.changes if preset else {}
        self._untold = preset.untold if preset else ()
        self.sources = defaultdict[Path, list[Entry]](list)
        for entry in made.entries:
            self.sources[entry.file].append(entry)
        self.known: dict[Path, frozenset[Path]] = {}
        self.unknown: dict[Path, ToolError | None] = {}
        self.named = defaultdict[Path, set[Path]](set)
        self.modules = set[Path]()

    def not_asked(self, sources: Iterable[Path]) -> list[Path]:
        """Return those of some sources about which nobody has asked yet, sorted."""
        answered = self.known.keys() | self.unknown.keys() | self.modules
        return sorted(set(sources) - answered)

    def ask(self, sources: Iterable[Path], *, is_needed: bool) -> None:
        """Let the build make what sources need, and then ask the compiler about them.

        Args:
            sources: Some sources of the build. Those that were asked before stay.
            is_needed: Whether a source has to be looked at. Otherwise it could only be
                one that includes a header.

        Raises:
            Stopped: A signal has asked the tool to stop.
            NotMadeError: Something that is needed cannot be made.
        """
        if not (new := self.not_asked(sources)):
            return
        ready = new
        if not self._make(new, is_needed=is_needed):
            # One failure can keep the build from making what the others need.
            is_alone = len(new) == 1
            ready = [
                source
                for source in new
                if not is_alone and self._make([source], is_needed=False)
            ]
        self.modules.update(
            source for source in ready if any(map(uses_module, self.sources[source]))
        )
        ready = [source for source in ready if source not in self.modules]
        answers = at_once(self._answer, ready, jobs=self._jobs)
        found = dict(zip(ready, answers, strict=True))
        for source in self.not_asked(new):
            answer = found.get(source)
            if isinstance(answer, frozenset):
                self.known[source] = answer
            else:
                self.unknown[source] = answer
                said = answer.said if isinstance(answer, RefusedError) else ""
                for entry in self.sources[source]:
                    for path in places_in(said, entry.folder):
                        self.named[path].add(source)

    def first_with(self, header: Path, sources: Iterable[Path]) -> Path | None:
        """Return the first source by its path that includes a header; None without one."""
        having = (each for each in sources if header in self.known.get(each, ()))
        return min(having, default=None)

    def first_naming(self, header: Path, sources: Collection[Path]) -> Path | None:
        """Return the first source that nobody can read because of a header, or None.

        It includes the header, and what is wrong is there or in a file behind it.
        """
        return min(self.named[header].intersection(sources), default=None)

    def _make(self, sources: Iterable[Path], *, is_needed: bool) -> bool:
        entries = [entry for source in sources for entry in self.sources[source]]
        return self._made.make_for(entries, is_needed=is_needed)

    def _answer(self, source: Path) -> frozenset[Path] | ToolError:
        """Return what a source includes with any of its commands, or what is wrong."""
        lock = self._made.lock
        try:
            answers = [
                ask_includes(entry, self._variables, lock, untold=self._untold)
                for entry in self.sources[source]
            ]
        except ToolError as error:
            return error
        found = frozenset[Path]().union(*answers)
        return found | {real_path(path) for path in found if path.is_symlink()}


class _Choice:
    """What clang-tidy looks at.

    Attributes:
        sources: The sources.
        through: The source through which each changed header is looked at.
        left_out: The changed files that are not looked at, each with the reason.
    """

    def __init__(
        self,
        changed: Changed,
        made: Made,
        includes: _Includes,
        given: Arguments,
        output: Output,
    ) -> None:
        self._changed = changed
        self._made = made
        self._includes = includes
        self._given = given
        self._output = output
        self.sources = set[Path]()
        self.through = dict[Path, Path]()
        self.left_out = {
            path: reason
            for path in changed.lines
            if (reason := _why_not(path, changed)) is not None
        }

    def take_sources(self) -> None:
        """Take the changed sources, as far as the build compiles them.

        Raises:
            Stopped: A signal has asked the tool to stop.
            NotMadeError: Something that one of them needs cannot be made.
            ToolError: A unity build hides one, or the compiler cannot read it.
        """
        due = {path for path in self._due() if path.suffix not in HEADERS}
        not_built = due - self._includes.sources.keys()
        if hidden := not_built & hidden_in_unity(self._made.entries):
            raise ToolError(
                f"a unity build hides {named(sorted(hidden))} from {CLANG_TIDY}; "
                f"{_WITHOUT_UNITY}"
            )
        self.left_out |= dict.fromkeys(not_built, _NOT_BUILT)
        self.sources = due - not_built
        self._includes.ask(self.sources, is_needed=True)
        if self._includes.unknown:
            raise self._refused(self._includes.unknown)
        modules = self.sources & self._includes.modules
        self.left_out |= dict.fromkeys(modules, _USES_MODULE)
        self.sources -= modules

    def take_headers(self) -> None:
        """Choose a source for each changed header that some source includes.

        Raises:
            Stopped: A signal has asked the tool to stop.
            NotMadeError: As `_check_folder()`.
            ToolError: Only a unity build includes one, or the compiler cannot read a
                source because of one.
        """
        headers = {path for path in self._due() if path.suffix in HEADERS}
        for header in sorted(headers):
            if source := self._source_with(header):
                self.through[header] = source
                self.sources.add(source)
        if others := headers - self.through.keys():
            self._check_folder(others)
            self.left_out |= dict.fromkeys(others, self._why_not_included())

    def _due(self) -> Collection[Path]:
        """Return the changed files that are not left out."""
        return self._changed.lines.keys() - self.left_out

    def _refused(self, sources: Collection[Path]) -> ToolError:
        """Show what the compiler says about sources, and return the end."""
        errors = [error for each in sources if (error := self._includes.unknown[each])]
        for error in errors:
            self._output.failure(str(error), "")
        return ToolError(
            f"the compiler cannot read {named(sources)}; correct what is shown above"
            f"{_can_be_old(self._made)}{_again(self._given)}",
            errors[0].status,
        )

    def _source_with(self, header: Path) -> Path | None:
        """Return the source through which a header is looked at; None without one.

        Raises:
            NotMadeError: As `_check_folder()`, before the run ends for this header.
            ToolError: As `take_headers()`.
        """
        for sources in self._groups(header):
            self._includes.ask(sources, is_needed=False)
            if found := self._includes.first_with(header, sources):
                return found
        if found := self._includes.first_naming(header, self._with_checks):
            self._check_folder([header])
            raise self._refused([found])
        self._includes.ask(self._unity, is_needed=False)
        hides = self._includes.first_with(header, self._unity)
        if hides := hides or self._includes.first_naming(header, self._unity):
            self._check_folder([header])
            raise ToolError(
                f"only a unity build of {named(sorted(self._unity[hides]))} includes "
                f"{named([header])}, and {CLANG_TIDY} cannot look at a source in one; "
                f"{_WITHOUT_UNITY}"
            )
        return None

    def _groups(self, header: Path) -> Iterator[Collection[Path]]:
        """Yield the sources that can include a header, the most likely ones first."""
        yield self.sources
        built = self._with_checks & self._includes.sources.keys()
        yield {source for source in built if source.stem == header.stem}
        if new := self._includes.not_asked(built):
            self._output.last(
                f"no changed source and none with its name includes {named([header])}, "
                f"so the compiler is asked about {counted(len(new), 'more source')}"
            )
        yield built

    @cached_property
    def _with_checks(self) -> set[Path]:
        """The sources of the project for which a check is switched on."""
        settings = self._changed.settings
        return {
            source
            for source, path in self._changed.sources.items()
            if settings[path].has_checks
        }

    @cached_property
    def _unity(self) -> Mapping[Path, Collection[Path]]:
        """The files of unity builds, each with its sources that have checks."""
        return {
            entry.file: hidden
            for entry in self._made.entries
            if (hidden := hidden_in_unity([entry]) & self._with_checks)
        }

    def _check_folder(self, headers: Iterable[Path]) -> None:
        """Make sure that nothing of an earlier run hides a source with some headers.

        Raises:
            NotMadeError: A file that a source needs could not be made in a folder that is
                used again. In an empty one that can work.
        """
        unknown = self._includes.unknown.items()
        not_made = [source for source, error in unknown if error is None]
        if self._made.is_used_again and not_made:
            reason = (
                f"a file that {named(not_made[:1])} needs cannot be made in it, and no "
                f"other source includes {named(sorted(headers))}"
            )
            raise NotMadeError(reason, reason=reason)

    def _why_not_included(self) -> str:
        """Return why a header is left out, after all sources were asked."""
        if unknown := self._includes.unknown:
            why = self._why_unknown(*next(iter(unknown.items())))
        elif modules := self._includes.modules:
            why = f"{named([min(modules)])} uses a module of C++"
        else:
            return _NOT_INCLUDED
        return f"{_NOT_INCLUDED}, as far as that is known: {why}"

    def _why_unknown(self, source: Path, error: ToolError | None) -> str:
        """Return why nobody knows what a source includes."""
        if error is None:
            return f"a file that {named([source])} needs cannot be made (see above)"
        if self._output.verbose:
            self._output.failure(str(error), "")
            return f"the compiler cannot read {named([source])} (see above)"
        return f"the compiler cannot read {named([source])} (--verbose shows why)"


def _why_not(path: Path, changed: Changed) -> str | None:
    """Return why a changed file does not count, whatever the build is."""
    if path.suffix in MODULES:
        return IS_MODULE
    if path.suffix not in HEADERS and path not in changed.sources:
        return _NO_SETTINGS
    return None if changed.settings.let_count(path) else NO_CHECKS


def _can_be_old(made: Made) -> str:
    """Return what else can be wrong when a source cannot be read."""
    if not made.is_used_again:
        return ""
    return (
        f"; or a file in {named([made.build.folder])}, which an earlier run has made, is "
        "out of date: remove this folder and try it again"
    )


def _look(
    changed: Changed, made: Made, choice: _Choice, jobs: int, output: Output
) -> Look:
    """Let clang-tidy look at the chosen sources, and show what it finds."""
    build, settings = made.build, changed.settings
    have = "file has" if len(changed.lines) == 1 else "files have"
    output.last(
        f"{len(changed.lines)} {have} changed lines, and {CLANG_TIDY} looks at "
        f"{counted(len(choice.sources), 'source')}"
    )
    for source, headers in _together(choice.through):
        are = "is" if len(headers) == 1 else "are"
        output.last(f"{all_named(headers)} {are} looked at through {named([source])}")
    entries = [entry for entry in made.entries if entry.file in choice.sources]
    write_commands(settings.tidy, entries, build.folder / COPY_FOLDER, output)
    # Only now, because the build can have made some of them.
    files = files_that_count(build.project, output) | choice.sources
    look = Look(settings, changed.sources, files, build, output, counts=changed.has)
    look.at(entries, jobs, made.lock)
    return look


def _tell_filters(changed: Changed, choice: _Choice, output: Output) -> None:
    """Name the settings by which clang-tidy itself can leave out changed headers."""
    settings_of = {
        header: changed.sources[source] for header, source in choice.through.items()
    }
    for path, headers in _together(settings_of):
        if names := changed.settings[path].names_header_filter:
            decide = "decides" if len(names) == 1 else "decide"
            output.notice(
                f"{listed(names)} in {named([path])} {decide} whether findings in "
                f"{named(headers)} count"
            )


def _tell_left_out(left_out: Mapping[Path, str], output: Output) -> None:
    """Name the changed files that are not looked at, all of them only here."""
    for reason, paths in _together(left_out):
        output.notice(f"not looked at: {all_named(paths)}: {reason}")


def _together[T](found: Mapping[Path, T]) -> Iterable[tuple[T, list[Path]]]:
    """Return the paths that have the same value together, in the order of the paths."""
    paths = defaultdict[T, list[Path]](list)
    for path, value in sorted(found.items(), key=lambda item: item[0]):
        paths[value].append(path)
    return paths.items()


def about(result: Result, push: Push, made: Made, given: Arguments) -> str:
    """Return the last line of a hook that has looked at a push, or raise it.

    Args:
        result: What has come out.
        push: What was looked at.
        made: The build that was used.
        given: The arguments of the run, for the command that runs it again.

    Raises:
        ToolError: The push is refused, for a finding or for a source that clang could not
            read.
    """
    parts = [_findings(result)]
    is_refused = bool(result.errors or result.unread)
    if is_refused:
        helps = "correct what is shown above"
        if result.errors:
            helps += ", or switch a check off in .clang-tidy"
        parts.append(f"{helps}{_can_be_old(made) if result.unread else ''}")
    line = "; ".join(filter(None, [*parts, _not_looked_at(result), whose(push)]))
    if is_refused:
        raise ToolError(f"{line}{_again(given)}")
    return line


def _again(given: Arguments) -> str:
    """Return the end of a message with the command that looks once more."""
    command = offered(suggest(given))
    return f"; to look again before the next commit{command}" if command else ""


def _findings(result: Result) -> str:
    """Return what was found, and nothing that nobody knows."""
    count = result.errors + result.no_errors
    looked_at = sum(reason is None for reason in result.files.values())
    where = f"in the changed lines of {counted(looked_at, 'file')}"
    if not looked_at:
        text = "nothing was looked at"
    elif result.unread:
        text = (
            f"{CLANG_TIDY} could not read {named(result.unread)}, so nobody knows all "
            f"findings {where}"
        )
        if count:
            are = "is" if count == 1 else "are"
            text += f"; {counted(count, 'finding')} {are} shown above"
    else:
        text = f"{counted(count, 'finding') if count else 'no finding'} {where}"
    if result.no_errors:
        are = "is no error" if result.no_errors == 1 else "are no errors"
        text += f"; {counted(result.no_errors, 'finding')} {are}"
    return text


def _not_looked_at(result: Result) -> str:
    """Return how many files were not looked at, with their names; empty without one."""
    paths = [path for path, reason in result.files.items() if reason is not None]
    if not paths:
        return ""
    files, were = counted(len(paths), "file"), "was" if len(paths) == 1 else "were"
    text = f"{files} {were} not looked at"
    if len(paths) == len(result.files):
        text = f"the changed lines are in {files} that {were} left out"
    return f"{text}, see above: {named(sorted(paths))}"


def whose(push: Push) -> str:
    """Return what the end of a run is about, which can be less than the push."""
    if push.commit is None:
        return f"this is about {push.name}"
    kind = "branch" if push.is_branch else "commit"
    name = shown(push.name) if push.is_branch else f"the commit {push.name}"
    return (
        f"this is only about {name}, because prek and pre-commit name one {kind} of a "
        "push"
    )

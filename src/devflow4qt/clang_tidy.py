"""clang-tidy: its settings, the options that it takes, its command and its output."""

import json
import os
import re
from collections.abc import Collection, Iterable, Iterator, Sequence
from functools import cached_property
from pathlib import Path
from subprocess import CompletedProcess
from typing import Final, NamedTuple

from devflow4qt.formatters import wrong_settings
from devflow4qt.keeper import shell_status
from devflow4qt.output import Output, ToolError, shown
from devflow4qt.process import Command, ask_bytes
from devflow4qt.programs import CLANG_TIDY, Program
from devflow4qt.qt import real_path

# A name in the folder of a settings file, to ask what counts there; it need not be there.
_ASSUMED: Final = "file.cpp"
# The arguments of the compiler follow; without them clang-tidy looks for those of a build.
_COMPILER: Final = "--"
_NO_SETTINGS: Final = "--config={}"
_DUMP: Final = "--dump-config"
_QUIET: Final = ("--quiet", "--use-color=false")
# For a question that needs a run, but no source.
_EMPTY_SOURCE: Final = (*_QUIET, os.devnull, _COMPILER, "-x", "c++")
# What says on standard error that a settings file does not count, whatever the status is.
_NOT_READ: Final = re.compile(r"^(?:Error parsing|Can't read) (.+): ", re.MULTILINE)
# What says there that it does not know how the build has compiled a source. It then looks
# at it without any option, or not at all, and ends with 0.
_NO_COMMAND: Final = (
    "Error while trying to load a compilation database",
    "Compile command not found.",
)
# Behind a warning about a value that a check does not take: it then uses another one.
_WRONG_VALUE: Final = "clang-tidy-config"
_NO_CHECKS: Final = b"No checks enabled."
_UNKNOWN: Final = re.compile(
    r"^(.+): warning: (unknown .+) \[-verify-config\]$", re.MULTILINE
)
# Settings that the tool replaces when they name nothing.
_ERRORS: Final = "WarningsAsErrors"
_HEADERS: Final = "HeaderFilterRegex"
_LEFT_OUT_HEADERS: Final = "ExcludeHeaderFilterRegex"  # not in older versions
_EMPTY: Final = "''"  # in a dump
# Without any check clang-tidy does not begin.
_ANY_CHECK: Final = "--checks=-*,misc-unused-parameters"
# The three ways in which clang refuses an option as a whole. The value of the last one
# stands before its name.
_UNKNOWN_OPTION: Final = re.compile(
    r"^error: unknown argument(?:: '(.+)' \[| '(.+)'; did you mean )", re.MULTILINE
)
_UNSUPPORTED: Final = re.compile(
    r"^error: unsupported argument '(.+)' to option '(.+?)'", re.MULTILINE
)
# The first line of a finding, or of what clang itself says. What is about the settings or
# the command line has no place.
_HEAD: Final = re.compile(
    r"^(?:(?P<name>.+?):(?P<place>\d+:\d+): )?(?P<kind>warning|error): (?P<text>.*) "
    r"\[(?P<check>[^\[\]]+)\]$",
    re.MULTILINE,
)
# The first line of a note with a place: a step on the way to a finding.
_NOTE: Final = re.compile(r"^(?P<name>.+?):(?P<line>\d+):\d+: note: .*$", re.MULTILINE)
# A line of the code below a finding or a note can look like the first line of one. Newer
# versions put its number and a bar in front of it, and all have a line of marks below it.
_NUMBERED: Final = re.compile(r" *\d* \|")
_MARKS: Final = re.compile(r"\n[ ~^]*\^[ ~^]*$", re.MULTILINE)
_ERROR: Final = "error"  # a kind
_PROMOTED: Final = ",-warnings-as-errors"  # behind the check of a warning
_FOUND: Final = 1  # the status when there is an error


class Settings(NamedTuple):
    """What a settings file means for the sources for which it counts.

    Attributes:
        path: The settings file.
        has_checks: Whether there is a check at all. Without one it marks code of others.
        names_errors: Whether `WarningsAsErrors` names something.
        names_headers: Whether `HeaderFilterRegex` names something.
        unknown: The names of checks and options that this version does not know, each as
            the text of a notice. Settings that inherit them have the same texts.
        names_header_filter: Those of `HeaderFilterRegex` and `ExcludeHeaderFilterRegex`
            that name something.
    """

    path: Path
    has_checks: bool
    names_errors: bool
    names_headers: bool
    unknown: tuple[str, ...] = ()
    names_header_filter: tuple[str, ...] = ()


class Finding(NamedTuple):
    """What a check has found in a file, which need not count.

    Attributes:
        path: The absolute path of the file, its links resolved.
        place: The line and the column, such as `12:5`.
        text: What the check says.
        check: Its name; several names with commas when they are aliases.
        is_error: Whether it is an error for this source.
        block: All lines of clang-tidy about it.
        name: The name of the file for `ClangTidy.command()`.
        notes: The places of its notes, in their order: each as the absolute path of the
            file, its links resolved, and the line.
    """

    path: Path
    place: str
    text: str
    check: str
    is_error: bool
    block: str
    name: str
    notes: tuple[tuple[Path, int], ...] = ()

    @property
    def line(self) -> int:
        """The line of its place."""
        return int(self.place.partition(":")[0])

    @property
    def key(self) -> tuple[Path, str, str, str]:
        """What is equal when two sources lead to the same finding."""
        return self.path, self.place, self.text, self.check


class Answer(NamedTuple):
    """What clang-tidy has said about a source.

    Attributes:
        findings: What the checks have found, in the order of clang-tidy.
        errors: Why nobody can trust the findings, each as a text to show: the errors of
            clang, wherever they stand, or an end that no finding explains. One is enough
            to fail the step.
        rest: Lines that the tool does not understand, to show; empty when there are none.
    """

    findings: tuple[Finding, ...] = ()
    errors: tuple[str, ...] = ()
    rest: str = ""


class ClangTidy:
    """The clang-tidy of a run. Several threads can use it at the same time."""

    def __init__(self, program: Program, project: Path, output: Output) -> None:
        """Take what a run has.

        Args:
            program: The clang-tidy of the run, which is installed.
            project: The folder of the project, where clang-tidy starts.
            output: Where the message about wrong settings goes.
        """
        self._program = program
        self._project = project
        self._output = output

    def read_settings(self, path: Path) -> Settings:
        """Read a settings file, with those from which it inherits.

        clang-tidy itself only warns about a file with an error, and goes on without it.

        Args:
            path: The settings file.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: With `Status.WRONG` for settings that clang-tidy cannot read, below
                its message; or clang-tidy cannot be started.
        """
        assumed = (str(path.with_name(_ASSUMED)), _COMPILER)
        command = self._command(_DUMP, *assumed)
        answer = ask_bytes(command)
        errors = os.fsdecode(answer.stderr)
        if answer.returncode != 0 or errors:
            broken = _NOT_READ.search(errors)
            raise self._wrong(Path(broken[1]) if broken else path, command, errors)
        # Here only what the file says itself counts, and not what it inherits. That is
        # asked for its own file, or shows when a source is looked at.
        command = self._command(f"--config-file={path}", *_EMPTY_SOURCE)
        warnings = os.fsdecode(ask_bytes(command).stdout)
        if f"[{_WRONG_VALUE}" in warnings:
            raise self._wrong(path, command, warnings)
        checks = ask_bytes(self._command("--list-checks", *assumed))
        verified = ask_bytes(self._command("--verify-config", *assumed))
        dump = os.fsdecode(answer.stdout)
        filters = tuple(
            key
            for key in (_HEADERS, _LEFT_OUT_HEADERS)
            if self._names_something(key, dump)
        )
        return Settings(
            path,
            has_checks=_NO_CHECKS not in checks.stderr,
            names_errors=self._names_something(_ERRORS, dump),
            names_headers=_HEADERS in filters,
            unknown=tuple(
                f"{shown(file)}: {what}"
                for file, what in _UNKNOWN.findall(os.fsdecode(verified.stderr))
            ),
            names_header_filter=filters,
        )

    def _wrong(self, path: Path, command: Command, message: str) -> ToolError:
        """Show what clang-tidy says about its settings, and return the end of the run."""
        self._output.failure(command.text(), message)
        return wrong_settings(path, self._program)

    def _names_something(self, key: str, dump: str) -> bool:
        """Whether a value of a dump is neither empty nor that without any settings.

        What a version takes without settings says nothing about the project.
        """
        return _value(key, dump) not in (_EMPTY, _value(key, self._defaults))

    @cached_property
    def _defaults(self) -> str:
        """The dump without any settings."""
        command = self._command(_DUMP, _NO_SETTINGS, _COMPILER)
        return os.fsdecode(ask_bytes(command).stdout)

    def refused_options(self, options: Iterable[str]) -> set[str]:
        """Return the options that clang does not take.

        Args:
            options: Those of GCC, as `options_to_ask()` gives them.

        Returns:
            Those that clang refuses as a whole. A wrong value of one that it knows stays:
            the source would mean something else without it.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: clang-tidy cannot be started.
        """
        left, refused = list(options), set[str]()
        # One of them can hide another one, so what is left is asked again.
        while left and (named := self._refused_together(left)):
            refused |= named
            left = [option for option in left if option not in refused]
        return refused

    def _refused_together(self, options: Sequence[str]) -> set[str]:
        """Return the options that clang names when it gets all of them for an empty file.

        The language makes no difference (tried with 15, 18 and 23).
        """
        command = self._command(_NO_SETTINGS, _ANY_CHECK, *_EMPTY_SOURCE, *options)
        text = os.fsdecode(ask_bytes(command).stdout)
        named = {first or second for first, second in _UNKNOWN_OPTION.findall(text)}
        named |= {option + value for value, option in _UNSUPPORTED.findall(text)}
        return named.intersection(options)

    def command(
        self,
        source: Path,
        settings: Settings,
        commands: Path,
        names: Collection[str] = (),
    ) -> Command:
        """Return the command that looks at a source.

        It ends with 0 when it finds no error.

        Args:
            source: The absolute path of the source.
            settings: Those that count for it.
            commands: The folder of the copy that `write_copy()` has written.
            names: Not empty for a command that only shows whether some findings are gone:
                then only those in the source and in these files count, which are named as
                in `Finding.name`. An error of clang always counts.
        """
        # The paths are absolute: clang-tidy takes `@a.cpp` for a file of arguments.
        options = ["-p", str(commands), *_QUIET]
        if not settings.names_errors:
            options.append("--warnings-as-errors=*")
        if not settings.names_headers:
            options.append("--header-filter=.*")
        if names:
            files = [{"name": name} for name in dict.fromkeys((str(source), *names))]
            options.append(f"--line-filter={json.dumps(files, ensure_ascii=False)}")
        return self._command(*options, str(source))

    def _command(self, *arguments: str) -> Command:
        return Command((str(self._program.path), *arguments), self._project)


def _value(key: str, dump: str) -> str:
    """Return a value as it stands in a dump; one that is not there is empty."""
    found = re.search(rf"^{key}: *(.*)$", dump, re.MULTILINE)
    return found[1] if found else _EMPTY


def read_answer(answer: CompletedProcess[bytes], folder: Path) -> Answer:
    """Read what clang-tidy has said about a source.

    Args:
        answer: That of the command of `ClangTidy.command()`.
        folder: Where the compiler was started for this source: its headers can have names
            that begin there.
    """
    text, messages = os.fsdecode(answer.stdout), os.fsdecode(answer.stderr).strip()
    heads = list(_outside_code(_HEAD, text))
    starts = [head.start() for head in heads] + [len(text)]
    findings, errors = [], []
    has_error = False
    for head, end in zip(heads, starts[1:], strict=True):
        block = text[head.start() : end].rstrip()
        is_error, check = head["kind"] == _ERROR, head["check"].removesuffix(_PROMOTED)
        is_promoted = check != head["check"]
        has_error |= is_error
        if (is_error and not is_promoted) or check == _WRONG_VALUE:
            errors.append(block)
        elif head["name"]:
            findings.append(
                Finding(
                    path=real_path(folder / head["name"]),
                    place=head["place"],
                    text=head["text"],
                    check=check,
                    is_error=is_error,
                    block=block,
                    # 15 prints this folder before a name from an option such as `-I../a`,
                    # but `--line-filter` compares the name without it.
                    name=head["name"].removeprefix(f"{folder}/"),
                    notes=tuple(
                        (real_path(folder / note["name"]), int(note["line"]))
                        for note in _outside_code(_NOTE, block)
                    ),
                )
            )
    status = answer.returncode
    if status != 0 and not (status == _FOUND and has_error):
        end_of_run = f"{CLANG_TIDY} ended with status {shell_status(status)}"
        errors.append("\n".join(filter(None, (messages, end_of_run))))
    elif _NOT_READ.search(messages) or any(text in messages for text in _NO_COMMAND):
        errors.append(messages)  # it has used other settings, or other options
    return Answer(tuple(findings), tuple(errors), rest=text[: starts[0]].rstrip())


def _outside_code(pattern: re.Pattern[str], text: str) -> Iterator[re.Match[str]]:
    """Yield what a pattern of a whole line finds in lines that are not code."""
    for found in pattern.finditer(text):
        is_numbered = _NUMBERED.match(text, found.start())
        if not (is_numbered or _MARKS.match(text, found.end())):
            yield found

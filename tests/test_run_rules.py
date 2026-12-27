"""The general rules of `run`, in combinations of options and projects from PICT.

`data/run.pict` says what the columns of `data/run.tsv` mean and how the table is made,
`rules.py` what has to hold for every row before the program starts. No result is written
by hand: which program starts follows from the small model in `expect()`, and how it has
to be started from the same program started alone, without the tool.
"""

import csv
import os
import re
import shlex
import signal
import subprocess
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from devflow4qt.programs import Program
from tests.processes import LIMIT_S
from tests.rules import (
    DRY,
    END_OF_OPTIONS,
    NOTES,
    OWN_VARIABLE,
    SECRET,
    SECRET_NAME,
    VERBOSE,
    Case,
    check_rules,
)
from tests.support import (
    BROKEN,
    TELLS,
    Result,
    cmake_lines,
    paste,
    plain_cmake,
    told_start,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]
type Row = Mapping[str, str]
# The programs of a project, each with its file in the build folder.
type Programs = Mapping[str, str]
type Popen = Callable[..., subprocess.Popen[bytes]]
type Start = Callable[..., subprocess.Popen[bytes]]

TABLE: Final = Path(__file__).parent / "data/run.tsv"
NOT_GIVEN: Final = "-"
WRONG_JOBS: Final = "~0"

# The chosen program of a row, by what is special about its target.
CHOSEN: Final = {"plain": "app", "excluded": "extra", "renamed": "gui"}
INSTALLED: Final = "helper"
A_TEST: Final = "a_test"
# A program that only the project of an earlier run had.
OLD: Final = "old"
# A library, which is no program.
LIBRARY: Final = "zlog"
FILES: Final = {
    "app": "app",
    "extra": "extra",
    "gui": "out dir/My Player",
    INSTALLED: INSTALLED,
    A_TEST: A_TEST,
    OLD: OLD,
}
# The files of the chosen programs in an earlier run that gave them other names.
MOVED: Final = {"app": "was app", "extra": "was extra", "gui": "out dir/was Player"}

STRAY: Final = {"~word": "notes.txt", "~option": "--file"}
# The arguments of the program; None without `--`.
BEHIND: Final = {
    NOT_GIVEN: None,
    "dashes": (),
    "options": (DRY, "-j", "2", END_OF_OPTIONS, VERBOSE, "--preset"),
    "signs": ("my notes.txt", "", "$HOME;(a)&|'\"*", "\u00fc"),
}
# How the program ends, as its variable says it and as the status that a parent sees.
ENDS: Final = {
    "0": ("0", 0),
    "2": ("2", 2),
    "3": ("3", 3),
    "other": ("200", 200),
    "term": (f"S{signal.SIGTERM.value}", -signal.SIGTERM),
    "pipe": (f"S{signal.SIGPIPE.value}", -signal.SIGPIPE),
}
IGNORED: Final = (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT)
TYPED: Final = "typed \u00fc\nlast\n"
READ: Final = "read: typed \u00fc\nread: last\n"
SPEAKS: Final = "the program speaks"
STEP_SAYS: Final = "printed-by-a-step"
TELLS_FIRST: Final = '{"process": '

# A program that tells how it was started, repeats what it reads, and ends as told.
MAIN: Final = f"""\
#include <signal.h>
#define main tell_start
#include "tell_start.c"
#undef main

int main(void)
{{
    tell_start();
    char line[100];
    while (fgets(line, sizeof line, stdin))
        printf("read: %s", line);
    fflush(stdout);
    fputs("{SPEAKS}\\n", stderr);
    const char *end = getenv("TELL_END");
    if (!end || *end != 'S')
        return end ? atoi(end) : 0;
    raise(atoi(end + 1));
    return 99;
}}
"""
STEPS: Final = {
    NOT_GIVEN: "",
    "prints": (
        f"add_custom_target(speak ALL COMMAND ${{CMAKE_COMMAND}} -E echo {STEP_SAYS})\n"
    ),
    # Only in the console pool does Ninja give a step its own standard input.
    "reads": "add_custom_target(reader ALL COMMAND cat USES_TERMINAL)\n",
}
FAILING_STEP: Final = "add_custom_target(step ALL COMMAND ${CMAKE_COMMAND} -E false)\n"
# A preset of the project, with a folder outside of it and variables for the build.
MINE: Final = {
    "name": "mine",
    "binaryDir": "${sourceDir}/../build out/mine",
    "environment": {"A": "preset", "DISPLAY": ":99", "CHANNEL": "preset"},
}

WHICH_PROGRAM: Final = "only a real run can find out which program starts"
BUILT_LINE: Final = "devflow4qt: built "
DETAIL_LINE: Final = "devflow4qt: detail: "
# A command behind the text of a last line.
OFFERED: Final = re.compile(r": (devflow4qt .*)$")


def cases() -> list[pytest.ParameterSet]:
    """Return each row with the values of PICT as its id."""
    with TABLE.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    return [pytest.param(row, id="-".join(row.values())) for row in rows]


# What has to happen.


def name_of(row: Row) -> str | None:
    """Return the NAME of the command."""
    return {
        NOT_GIVEN: None,
        "given": CHOSEN[row["TARGET"]],
        "~library": LIBRARY,
        "~missing": OLD,
    }[row["NAME"]]


def programs_of(row: Row) -> Programs:
    """Return the programs of the project."""
    if row["SET"] == "~none":
        return {}
    names = [CHOSEN[row["TARGET"]]]
    if row["SET"] == "several":
        names += [INSTALLED, A_TEST]
    return {name: FILES[name] for name in names}


def earlier_programs(row: Row) -> Programs:
    """Return the programs that the project had when the folder was configured."""
    now, chosen = dict(programs_of(row)), CHOSEN[row["TARGET"]]
    if row["BEFORE"] == "added":
        del now[chosen]
    if row["BEFORE"] in ("added", "removed"):
        now[OLD] = FILES[OLD]
    if row["BEFORE"] == "moved":
        now[chosen] = MOVED[chosen]
    return now


def meant(programs: Programs, name: str | None) -> str | None:
    """Return the program with this name, or without one the only one there is."""
    if name is None:
        return next(iter(programs)) if len(programs) == 1 else None
    return name if name in programs else None


@dataclass(frozen=True)
class Expected:
    """What the runs of a row have to do.

    Attributes:
        status: The end of a real run: a status, or the negated number of a signal.
        program: The program that a real run starts; None when it starts none.
        foretold: The program that a dry run names; None when it cannot know it.
        said: What the last line of a run without a program has to name, in this order.
        offer: The program that the command of this line starts; None without one.
        refused: Whether there is no such program, which only a real run finds.
        wrong: Whether the arguments are wrong.
    """

    status: int
    program: str | None = None
    foretold: str | None = None
    said: Sequence[str] = ()
    offer: str | None = None
    refused: bool = False
    wrong: bool = False


def expect(row: Row) -> Expected:
    """Return what the requirements say about the runs of a row."""
    if row["JOBS"] == WRONG_JOBS:
        return Expected(2, said=("0",), wrong=True)
    if row["STRAY"] != NOT_GIVEN:
        return Expected(2, said=("after --",), wrong=True)
    name, now = name_of(row), programs_of(row)
    # Only the last configuring of a folder that keeps its settings tells a dry run.
    knows = row["FOLDER"] == "same" and row["DEFINE"] == "no"
    foretold = meant(earlier_programs(row), name) if knows else None
    if row["STATE"] == "no_configure":
        return Expected(1, foretold=foretold, said=("configuring",))
    program = meant(now, name)
    if program is None:
        return refusal(name, now, foretold)
    if row["STATE"] == "no_build":
        return Expected(1, foretold=foretold, said=("building",))
    return Expected(ENDS[row["END"]][1], program=program, foretold=foretold)


def refusal(name: str | None, programs: Programs, foretold: str | None) -> Expected:
    """Return the end of a real run that has no program to start."""
    # Those that are installed stand first, and the command has the first one.
    ordered = sorted(programs, key=lambda it: (it != INSTALLED, it))
    if not ordered:
        said = ["no program", "an option of the project can switch programs on"]
        said += ["after --"] if name else []
    elif name is None:
        said = list(map(repr, ordered))
    else:
        said = [repr(name), *map(repr, ordered), "after --"]
    offer = ordered[0] if ordered else None
    return Expected(2, foretold=foretold, said=said, offer=offer, refused=True)


def is_stale(row: Row) -> bool:
    """Whether a dry run names another program than the one that a real run means.

    The last configuring of the folder tells it, and the project has changed since.
    """
    foretold, program = expect(row).foretold, meant(programs_of(row), name_of(row))
    if foretold is None or program is None:
        return False
    before = (foretold, earlier_programs(row)[foretold])
    return before != (program, programs_of(row)[program])


# The lines with a program.


def words_of(line: str) -> tuple[str | None, list[str]]:
    """Return the folder of a line that starts a program, and its arguments.

    Raises:
        ValueError: The line is no line of a shell.
    """
    reader = shlex.shlex(line, posix=True, punctuation_chars=True)
    reader.whitespace_split = True
    words = list(reader)
    if words[:2] == ["(", "cd"] and words[3] == "&&" and words[-1] == ")":
        return words[2], words[4:-1]
    return None, words


# The project and its runs.


class Launch(NamedTuple):
    """A run as a process of its own, and the number of this process."""

    result: Result
    process: int


@contextmanager
def signals_of_caller(kind: str) -> Generator[None]:
    """Let this process ignore or block signals, as a child of it inherits them."""
    ignored = IGNORED if kind == "ignored" else ()
    blocked = {signal.SIGUSR1} if kind == "blocked" else set()
    handlers = {number: signal.signal(number, signal.SIG_IGN) for number in ignored}
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, blocked)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        for number, handler in handlers.items():
            signal.signal(number, handler)


@dataclass(frozen=True)
class Setting:
    """The folders of one row. Those that a run could change are below `root`.

    Their names have a space and a letter outside of ASCII, which printed lines have to
    carry. The files of the standard streams are beside `root`.
    """

    base: Path
    row: Row
    open_file: int

    @property
    def root(self) -> Path:
        return self.base / "root"

    @property
    def project(self) -> Path:
        return self.root / "my d\u00e9mo"

    @property
    def cwd(self) -> Path:
        return {
            "here": self.project,
            "below": self.project / "docs",
            "build": self.build,
            "absolute": self.root / "work",
        }[self.row["PROJECT"]]

    @property
    def build(self) -> Path:
        preset = self.row["PRESET"]
        if preset == "mine":
            return self.root / "build out/mine"
        return self.project / "build" / ("dev" if preset == NOT_GIVEN else preset)

    def file_of(self, programs: Programs, name: str) -> Path:
        return (self.build / programs[name]).resolve()

    @property
    def behind(self) -> list[str]:
        """The arguments of the program."""
        return list(BEHIND[self.row["BEHIND"]] or ())

    @property
    def env(self) -> dict[str, str]:
        """The variables of the caller that the row has, over those of the tests."""
        variables = {
            "bare": {"DISPLAY": ""},
            "ubsan": {"UBSAN_OPTIONS": "halt_on_error=0"},
            "jobs": {"CMAKE_BUILD_PARALLEL_LEVEL": "2"},
        }.get(self.row["CALLER"], {})
        return {
            "DISPLAY": ":0",
            "A": "caller",
            SECRET_NAME: SECRET,
            "TELL_END": ENDS[self.row["END"]][0],
            **variables,
        }

    def options(self) -> list[str]:
        """Return the options that `build` has too, without a wrong value."""
        row = self.row
        options = []
        if row["PRESET"] != NOT_GIVEN:
            options += ["--preset", row["PRESET"]]
        if row["PROJECT"] == "absolute":
            options += ["--project", str(self.project)]
        if row["JOBS"] not in (NOT_GIVEN, WRONG_JOBS):
            options += ["-j", row["JOBS"]]
        if row["VERBOSE"] == "on":
            options.append(VERBOSE)
        return options

    def arguments(self) -> list[str]:
        """Return the arguments of the row."""
        options = self.options()
        if self.row["DEFINE"] == "yes":
            options.append("-DB=1")
        if self.row["JOBS"] == WRONG_JOBS:
            options += ["-j", "0"]
        name = name_of(self.row)
        words = [] if name is None else [name]
        if self.row["STRAY"] != NOT_GIVEN:
            words.append(STRAY[self.row["STRAY"]])
        if self.row["PLACE"] == "before":
            words = [*options, *words]
        else:
            words = [*words, *options]
        if BEHIND[self.row["BEHIND"]] is not None:
            words += [END_OF_OPTIONS, *self.behind]
        return words

    def write(self, programs: Programs, state: str) -> None:
        """Write the project with these programs, as it can be built in this state."""
        body = BROKEN if state == "no_configure" else ""
        body += "enable_testing()\nadd_library(zlog STATIC lib.c)\n"
        for name, file in programs.items():
            # A test is often not part of the default target either.
            is_excluded = name in (CHOSEN["excluded"], A_TEST)
            excluded = "EXCLUDE_FROM_ALL " if is_excluded else ""
            body += f"add_executable({name} {excluded}main.c)\n"
            path = Path(file)
            if file != name:
                body += (
                    f"set_target_properties({name} PROPERTIES "
                    f'OUTPUT_NAME "{path.name}" RUNTIME_OUTPUT_DIRECTORY '
                    f'"${{CMAKE_BINARY_DIR}}/{path.parent}")\n'
                )
            if name == INSTALLED:
                body += f"install(TARGETS {name})\n"
            if name == A_TEST:
                body += f"add_test(NAME {name} COMMAND {name})\n"
        body += STEPS[self.row["STEP"]]
        if state == "no_build":
            body += FAILING_STEP
        files = {
            "main.c": MAIN,
            "tell_start.c": TELLS,
            "lib.c": "int zlog(void) { return 0; }\n",
            "docs/notes.txt": "",
        }
        write_project(self.project, body, languages="C", files=files)

    def launch(self, popen: Popen, *, is_dry: bool = False) -> Launch:
        """Run a command with the streams and the signals of the row.

        Args:
            popen: Starts a process, with the arguments of `subprocess.Popen` for the
                streams, the folder, the variables and the open files.
            is_dry: Whether it is a dry run, whose two streams are kept apart.
        """
        streams = self.base / "streams"
        given, out, err = (streams / name for name in ("in", "out", "err"))
        given.write_text(TYPED, encoding="utf-8")
        out.write_bytes(b"")
        err.write_bytes(b"")
        kind = "pipe" if is_dry else self.row["OUTPUT"]
        piped = self.row["INPUT"] == "pipe"
        with given.open("rb") as input_file, out.open("wb") as to_out:
            with err.open("wb") as to_err, signals_of_caller(self.row["SIGNALS"]):
                process = popen(
                    cwd=self.cwd,
                    env=self.env,
                    stdin=subprocess.PIPE if piped else input_file.fileno(),
                    stdout=to_out.fileno()
                    if kind in ("file", "both")
                    else subprocess.PIPE,
                    stderr={"errors": to_err.fileno(), "both": subprocess.STDOUT}.get(
                        kind, subprocess.PIPE
                    ),
                    pass_fds=(self.open_file,)
                    if self.row["CALLER"] == "open_file"
                    else (),
                )
            got_out, got_err = process.communicate(
                TYPED.encode() if piped else None, LIMIT_S
            )
        texts = [
            (data if data is not None else file.read_bytes()).decode(errors="replace")
            for data, file in ((got_out, out), (got_err, err))
        ]
        if kind == "both":
            texts = _apart(out.read_text(encoding="utf-8", errors="replace"))
        return Launch(Result(process.returncode, *texts), process.pid)


def _apart(text: str) -> list[str]:
    """Divide what one file got into what the program prints and what the others do.

    The program writes a line to standard error at its end; all from the line with which
    it begins up to this one is taken as its standard output.
    """
    lines = text.splitlines(keepends=True)
    for at, line in enumerate(lines):
        if line.startswith(TELLS_FIRST):
            return ["".join(lines[at:-1]), "".join([*lines[:at], lines[-1]])]
    return ["", text]


def prepare(setting: Setting, tool: Tool, programs: Mapping[str, Program]) -> None:
    """Leave the build folder as the row says, from the project of an earlier run."""
    folder = setting.row["FOLDER"]
    if folder == "new":
        return
    fails = folder == "failed"
    setting.write(earlier_programs(setting.row), "no_configure" if fails else "works")
    own = f"-D{OWN_VARIABLE}=of the developer"
    if folder == "plain":
        preset = ["--preset", "mine"] if setting.row["PRESET"] == "mine" else []
        ninja = f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path}"
        made = plain_cmake(
            programs,
            setting.project,
            *preset,
            "-G",
            "Ninja",
            ninja,
            own,
            env=setting.env,
            folder=str(setting.build),
        )
        assert made.returncode == 0, made.stderr
    else:
        # The build folder is not there yet.
        cwd = setting.cwd if setting.cwd.exists() else setting.project
        run = tool("build", *setting.options(), own, cwd=cwd, env=setting.env)
        assert run.status == (1 if fails else 0), run.err
    (setting.build / NOTES).write_text("of the developer\n", encoding="utf-8")


# The rules that only `run` has.


@dataclass
class Checks:
    """The checks of the runs of one row."""

    setting: Setting
    expected: Expected
    start: Start

    def is_program_line(self, line: str) -> bool:
        """Whether a line starts a program that the project has or had."""
        try:
            _, args = words_of(line)
        except ValueError:
            return False
        files = {*FILES.values(), *MOVED.values()}
        known = {(self.setting.build / file).resolve() for file in files}
        return bool(args) and (self.setting.project / args[0]).resolve() in known

    def commands(self, text: str) -> list[str]:
        """Return the lines that configure and build, and those that start a program."""
        cmake = set(cmake_lines(text))
        return [
            line
            for line in text.splitlines()
            if line in cmake or self.is_program_line(line)
        ]

    def tool(self, *arguments: str) -> Launch:
        """Run the command as a process of its own."""

        def popen(**how: object) -> subprocess.Popen[bytes]:
            return self.start("run", *arguments, **how)

        before = arguments[: [*arguments, END_OF_OPTIONS].index(END_OF_OPTIONS)]
        return self.setting.launch(popen, is_dry=DRY in before)

    def alone(self, *args: str) -> Launch:
        """Run a program without the tool, in the same way."""

        def popen(
            *,
            cwd: Path,
            env: Mapping[str, str],
            stdin: int,
            stdout: int,
            stderr: int,
            pass_fds: tuple[int, ...],
        ) -> subprocess.Popen[bytes]:
            return subprocess.Popen(
                args,
                cwd=cwd,
                env={**os.environ, **env},
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                pass_fds=pass_fds,
            )

        return self.setting.launch(popen)

    def run(self, arguments: Sequence[str]) -> Result:
        """Run the command and check what only `run` promises."""
        result, process = self.tool(*arguments)
        before = arguments[: [*arguments, END_OF_OPTIONS].index(END_OF_OPTIONS)]
        if DRY in before:
            if not self.expected.wrong:
                self.check_foretold(result)
            elif self.setting.row["STRAY"] != NOT_GIVEN:
                return _as_the_real_run(result)
        elif self.expected.program is None:
            self.check_nothing_started(result)
        else:
            self.check_started(result, process)
        return result

    def check_foretold(self, dry: Result) -> None:
        """Check which program a dry run names, from the last configuring alone.

        Requirement of `run`: "Dry run of the program".
        """
        setting, name = self.setting, self.expected.foretold
        assert dry.status == 0, dry.err
        lines = dry.out.splitlines()
        named = [line for line in lines if self.is_program_line(line)]
        if name is None:
            assert not named, dry.out
            assert WHICH_PROGRAM in dry.err, dry.err
            assert " --target " not in dry.out, dry.out
            return
        assert named == lines[-1:], dry.out
        assert WHICH_PROGRAM not in dry.err, dry.err
        assert f" --target all {name} " in f"{lines[-2]} ", dry.out
        folder, args = words_of(lines[-1])
        assert folder == (None if setting.cwd == setting.project else str(setting.cwd))
        file = setting.file_of(earlier_programs(setting.row), name)
        assert (setting.project / args[0]).resolve() == file, dry.out
        assert args[1:] == setting.behind, dry.out

    def check_nothing_started(self, result: Result) -> None:
        """Check a real run that has to end without a program.

        Requirements of `run`: "Run", "No such program", "Arguments of the program" and
        "Output of the steps before".
        """
        assert result.status == self.expected.status, result.err
        assert result.out == "", "standard output belongs to the program"
        assert SPEAKS not in result.err, result.err
        lines = result.err.splitlines()
        assert not any(map(self.is_program_line, lines)), result.err
        places = [result.last.find(words) for words in self.expected.said]
        assert -1 not in places, f"{self.expected.said} in: {result.last}"
        assert places == sorted(places), f"{self.expected.said} in: {result.last}"
        if self.expected.refused:
            # Refused after configuring and before building.
            assert len(cmake_lines(result.err)) == 1, result.err

    def check_started(self, result: Result, process: int) -> None:
        """Check a real run that has to become the program.

        Requirements of `run`: "Start of the program", "Exit status of the program",
        "Output of the steps before" and "Arguments of the program".
        """
        setting, expected = self.setting, self.expected
        assert expected.program is not None
        assert result.status == expected.status, result.err
        first, _, rest = result.out.partition("\n")
        assert rest == READ, result.out
        told = told_start(first)
        assert told.process == process, "the tool has not become the program"

        lines = result.err.splitlines()
        assert lines[-1] == SPEAKS, result.err
        line = lines[-2]
        assert self.is_program_line(line), result.err
        built = max(at for at, one in enumerate(lines) if one.startswith(BUILT_LINE))
        between = lines[built + 1 : -2]
        assert all(one.startswith(DETAIL_LINE) for one in between), result.err
        if setting.row["VERBOSE"] == "off":
            assert not between, result.err
        if setting.row["STEP"] == "prints":
            assert STEP_SAYS in result.err, result.err

        file = setting.file_of(programs_of(setting.row), expected.program)
        _, args = words_of(line)
        assert told.arguments == [args[0], *setting.behind], line
        assert args[1:] == setting.behind, line
        assert (Path(told.folder) / args[0]).resolve() == file, line
        assert told.folder == str(setting.cwd), told.folder

        # As if the user had started it alone.
        direct = self.alone(str(file), *setting.behind).result
        other = told_start(direct.out.partition("\n")[0])
        assert told.variables == other.variables
        assert _streams(told.files) == _streams(other.files)
        assert told.terminals == other.terminals
        assert (told.ignored, told.blocked, told.caught) == (
            other.ignored,
            other.blocked,
            other.caught,
        )
        self.check_line(line, expected.program)

    def check_line(self, line: str, program: str) -> None:
        """Check that a printed line alone starts the same program in the same way.

        Requirement of `cli`: "Printed commands".
        """
        setting = self.setting
        status = ENDS[setting.row["END"]][1]
        for folder in {setting.project, setting.cwd}:
            pasted = self.in_shell(line, folder)
            # A shell tells the end by a signal as a status, unless it has become the
            # program itself.
            assert pasted.status in (status, 128 - status), pasted
            told = told_start(pasted.out.partition("\n")[0])
            file = setting.file_of(programs_of(setting.row), program)
            assert (Path(told.folder) / told.arguments[0]).resolve() == file, line
            assert told.arguments[1:] == setting.behind, line
            assert told.folder == str(setting.cwd), line

    def in_shell(self, line: str, folder: Path) -> Result:
        """Run a line in a shell, with the variables of the row."""
        done = subprocess.run(
            ["sh", "-c", line],
            cwd=folder,
            env={**os.environ, **self.setting.env},
            input=TYPED.encode(),
            capture_output=True,
            timeout=LIMIT_S,
            check=False,
        )
        texts = (done.stdout, done.stderr)
        return Result(done.returncode, *(t.decode(errors="replace") for t in texts))

    def paste(self, lines: list[str]) -> None:
        """Run the lines of a real run, one after the other."""
        builds = lines if self.expected.program is None else lines[:-1]
        for line in builds:
            # One by one: a build step can read what follows in the input of the shell.
            paste([line], self.setting.project, self.setting.env)
        if self.expected.program is not None:
            self.check_line(lines[-1], self.expected.program)

    def check_offer(self, last: str) -> None:
        """Check that the command of the last line starts what it names.

        Requirements of `cli`: "Offered commands", and of `run`: "No such program".
        """
        setting, offer = self.setting, self.expected.offer
        offered = OFFERED.search(last)
        if offer is None:
            assert not offered, last
            return
        assert offered, last
        result = self.in_shell(offered[1], setting.cwd)
        assert result.status == ENDS[setting.row["END"]][1], result.err
        assert result.err.splitlines()[-1] == SPEAKS, result.err
        told = told_start(result.out.partition("\n")[0])
        file = setting.file_of(programs_of(setting.row), offer)
        assert (Path(told.folder) / told.arguments[0]).resolve() == file, offered[1]
        assert told.arguments[1:] == setting.behind, offered[1]


def _as_the_real_run(dry: Result) -> Result:
    """Return a dry run of a mistake before `--` as the real run has to say it.

    The command that corrects the mistake keeps `--dry-run`, which is the only
    difference: the rules then compare the rest.

    Requirement of `run`: "Arguments of the program".
    """
    _, found, command = dry.last.partition(", as in ")
    assert found, dry.last
    assert f" {DRY} " in f"{command.split(f' {END_OF_OPTIONS} ')[0]} ", dry.last
    return dry._replace(err=dry.err.replace(f" {DRY} ", " ", 1))


def _streams(files: Mapping[int, str]) -> dict[int, str]:
    """Return what the open files lead to, without the number of a pipe."""
    return {number: re.sub(r"\[\d+\]$", "", path) for number, path in files.items()}


@pytest.mark.parametrize("row", cases())
def test_the_rules_of_run(
    row: Row,
    *,
    tool: Tool,
    start: Start,
    programs: Mapping[str, Program],
    programs_home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    if row["CALLER"] == "bare":
        for name in [n for n in os.environ if n.startswith(("LC_", "LANG"))]:
            monkeypatch.delenv(name)
    for folder in ("root/work", "streams"):
        (tmp_path / folder).mkdir(parents=True)
    other = tmp_path / "streams/open"
    other.write_text("", encoding="utf-8")
    with other.open("rb") as open_file:
        setting = Setting(tmp_path, row, open_file.fileno())
        if row["PRESET"] == "mine":
            write_presets(setting.project, MINE)
        prepare(setting, tool, programs)
        setting.write(programs_of(row), row["STATE"])
        expected = expect(row)
        checks = Checks(setting, expected, start)
        results: list[Result] = []

        def run(arguments: Sequence[str]) -> Result:
            results.append(checks.run(arguments))
            return results[-1]

        check_rules(
            Case(
                run=run,
                options=setting.arguments(),
                root=setting.root,
                cwd=setting.cwd,
                project=setting.project,
                build=setting.build,
                commands=checks.commands,
                paste=checks.paste,
                wrong=expected.wrong,
                refused=expected.refused,
                starts=expected.program is not None,
                stale=is_stale(row),
                # Each of the two costs a row a second and more. The first compares a
                # run with and without --verbose; the second matters most without it,
                # where `--target` stands before `-- --quiet`.
                compares_verbose=row["VERBOSE"] == "on",
                pastes=row["VERBOSE"] == "off",
            )
        )
        if expected.refused and row["STATE"] == "works":
            checks.check_offer(results[-1].last)

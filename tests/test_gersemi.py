"""gersemi: the settings of a project, the results, and what is refused or left out."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import gersemi as module
from devflow4qt.formatters import Change, Refusal, wrong_settings
from devflow4qt.formatters import Result as Formatted
from devflow4qt.gersemi import Gersemi
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import QUESTION_LIMIT, Command, NoAnswerError, ask
from devflow4qt.programs import Program, gersemi_command
from devflow4qt.replacing import read
from devflow4qt.sources import Group, Language, LeftOut, Selection
from tests.processes import LIMIT_S
from tests.samples import CYRILLIC
from tests.support import not_as_root, snapshot

SETTINGS: Final = ".gersemirc"
MESSY: Final = "SET( A   1 )\n"
TIDY: Final = "set(A 1)\n"
BROKEN: Final = "set(A 1\n"
# A program that gersemi would run as an extension; it leaves a file.
EXTENSION: Final = """\
from pathlib import Path

Path(__file__).with_name("it_ran").touch()
command_definitions = {}
"""
# A definition of a command of the project.
MY_PLUGIN: Final = """\
function(my_add_plugin target)
    cmake_parse_arguments(PARSE_ARGV 1 arg "" "" "SOURCES;DEPENDS")
endfunction()
"""
LONG: Final = (
    "a_name_that_makes_the_call_too_long_for_a_single_line_of_eighty_characters"
)

# In the place of the module gersemi: it looks at the files and does something special
# for a word in them. Otherwise it becomes the real one.
STAND_IN: Final = """\
import os
import signal
import sys
import time
from pathlib import Path

names = [name for name in sys.argv if name.isdecimal()]
texts = [Path(name).read_text() for name in names]
if "SLEEP" in os.environ or any("SLEEP" in text for text in texts):
    time.sleep(600)
if any("VANISH" in text for text in texts):
    Path(names[0]).write_text("")
    raise SystemExit(0)
if "DIE" in os.environ or any("DIE" in text for text in texts):
    os.kill(os.getpid(), signal.SIGKILL)
os.environ["PYTHONPATH"] = {real!r}
os.execv(sys.executable, [sys.executable, "-P", "-m", "gersemi", *sys.argv[1:]])
"""

# A run in a process of its own that may only write files up to a size, after the check.
LIMITED: Final = """\
import resource
import sys
from pathlib import Path

from devflow4qt.gersemi import Gersemi
from devflow4qt.output import Output, ToolError
from devflow4qt.programs import Program
from devflow4qt.sources import Group, Language

program, project, work = map(Path, sys.argv[1:4])
files = tuple(sorted(project.glob("*.cmake")))
group = Group(project / ".gersemirc", Language.CMAKE, files)
gersemi = Gersemi(Program("gersemi", "1", program, "x"), work, Output())
gersemi.check([group])
limit = int(sys.argv[4])
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
try:
    result = gersemi.format([group])
except ToolError as error:
    print(error)
else:
    print([change.original.path.name for change in result.changes])
    for refusal in result.refusals:
        print(refusal.path.name, refusal.message, sep=": ")
"""

type Files = Mapping[str, str | bytes]


@pytest.fixture
def program(home: Path, programs: Mapping[str, Program]) -> Program:
    """The gersemi of the tool. It makes a folder of its own in HOME when it can."""
    return programs["gersemi"]


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """The temporary folder of a run.

    Of two definitions of a command gersemi takes the one whose path comes first. This
    one comes before those of the project.
    """
    folder = tmp_path / "a folder"
    folder.mkdir()
    return folder


@pytest.fixture
def gersemi(program: Program, work: Path) -> Gersemi:
    return Gersemi(program, work, Output())


@pytest.fixture
def stand_in(program: Program, tmp_path: Path) -> Program:
    """A program in the place of gersemi, see `STAND_IN`, with the real parser."""
    real = program.path.parents[1]
    folder = tmp_path / "stand_in"
    (folder / "gersemi").mkdir(parents=True)
    for package in ("yaml", "_yaml"):
        (folder / package).symlink_to(real / package)
    path = folder / "gersemi/__main__.py"
    path.write_text(STAND_IN.format(real=str(real)), encoding="utf-8")
    return replace(program, path=path)


def write(folder: Path, files: Files) -> Path:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    return folder


def group_of(project: Path, *names: str, settings: str = SETTINGS) -> Group:
    """Return the group of these files; without names that of all `*.cmake`."""
    files = [project / name for name in names] or project.glob("*.cmake")
    return Group(project / settings, Language.CMAKE, tuple(sorted(files)))


def look(gersemi: Gersemi, *groups: Group) -> Formatted:
    """Return the result for groups that the settings let through, nothing is written."""
    before = [snapshot(group.settings.parent) for group in groups]
    assert gersemi.check(groups) == Selection(groups)
    result = gersemi.format(groups)
    assert [snapshot(group.settings.parent) for group in groups] == before
    return result


def new_contents(result: Formatted) -> dict[str, bytes]:
    """Return the new content of each file that would change, by its name."""
    return {change.original.path.name: change.content for change in result.changes}


def pasted(line: str, folder: Path) -> str:
    """Return the errors of a printed command that a user pastes into a shell."""
    return subprocess.run(
        ["sh", "-c", line], cwd=folder, capture_output=True, text=True, check=False
    ).stderr


def refuse(
    gersemi: Gersemi, group: Group, capfd: pytest.CaptureFixture[str]
) -> tuple[ToolError, str, str]:
    """Return the end of a check, the printed command, and the message below it."""
    capfd.readouterr()
    with pytest.raises(ToolError) as error:
        gersemi.check([group])
    out, err = capfd.readouterr()
    assert out == ""
    line, message = err.removesuffix("\n").split("\n", 1)
    return error.value, line, message


# --- Results


def test_empty_settings(gersemi: Gersemi, home: Path, tmp_path: Path) -> None:
    """Of three files two change, and nothing is written into the project or HOME."""
    files = {"a.cmake": MESSY, "b.cmake": TIDY, "c.cmake": "", SETTINGS: ""}
    project = write(tmp_path / "demo", files)
    result = look(gersemi, group_of(project))
    assert result == Formatted(
        looked_at=3,
        changes=(
            Change(read(project / "a.cmake"), TIDY.encode()),
            Change(read(project / "c.cmake"), b"\n"),
        ),
    )
    assert list(home.iterdir()) == []


def test_nothing_to_do(gersemi: Gersemi) -> None:
    assert gersemi.check([]) == Selection(())
    assert gersemi.format([]) == Formatted(looked_at=0)


def test_each_group_has_its_settings(gersemi: Gersemi, tmp_path: Path) -> None:
    code = "if(A)\nset(B 1)\nendif()\n"
    two = write(tmp_path / "two", {SETTINGS: "indent: 2\n", "a.cmake": code})
    tabs = write(tmp_path / "tabs", {SETTINGS: "indent: tabs\n", "b.cmake": code})
    result = look(gersemi, group_of(two), group_of(tabs))
    assert result.looked_at == 2
    assert new_contents(result) == {
        "a.cmake": b"if(A)\n  set(B 1)\nendif()\n",
        "b.cmake": b"if(A)\n\tset(B 1)\nendif()\n",
    }


def test_line_ends_and_a_mark_stay(
    gersemi: Gersemi, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LC_ALL", "C")
    messy = f'\ufeffSET( A   "{CYRILLIC}" ) # {CYRILLIC}\r\nset(B)\r\n'
    tidy = f'\ufeffset(A "{CYRILLIC}") # {CYRILLIC}\r\nset(B)\r\n'
    project = write(tmp_path / "demo", {SETTINGS: "", "a.cmake": messy})
    contents = new_contents(look(gersemi, group_of(project)))
    assert contents == {"a.cmake": tidy.encode()}


def test_unusual_names(gersemi: Gersemi, tmp_path: Path) -> None:
    names = [
        "with space.cmake",
        "line\nbreak.cmake",
        "-i.cmake",
        "@a.cmake",
        "[1].cmake",
        "quote'\".cmake",
        os.fsdecode(b"\xff.cmake"),
    ]
    files = {SETTINGS: "", **dict.fromkeys(names, MESSY)}
    project = write(tmp_path / "demo", files)
    contents = new_contents(look(gersemi, group_of(project)))
    assert contents == dict.fromkeys(names, TIDY.encode())


def test_a_temporary_folder_in_the_project(program: Program, tmp_path: Path) -> None:
    """Neither the ignore file nor other settings above the copies count."""
    files = {SETTINGS: "indent: 2\n", ".gitignore": "*\n", "a.cmake": MESSY}
    project = write(tmp_path / "demo", files)
    write(project, {"sub/.gersemirc": "", "sub/a.cmake": "if(A)\nset(B 1)\nendif()\n"})
    work = project / "tmp/x"
    work.mkdir(parents=True)
    gersemi = Gersemi(program, work, Output())
    group = group_of(project / "sub")
    assert gersemi.check([group]) == Selection((group,))
    assert new_contents(gersemi.format([group])) == {
        "a.cmake": b"if(A)\n    set(B 1)\nendif()\n"
    }


# --- Settings


# What a `.gersemirc` holds, and what the message is; {project} is its folder.
WRONG: Final[Mapping[str, tuple[str | bytes, str]]] = {
    "a list": (
        "- indent\n",
        "names with values are expected, such as indent: 2, and not a list",
    ),
    "a text": (
        "indent\n",
        "names with values are expected, such as indent: 2, and not a str",
    ),
    "broken YAML": (
        "indent: [\n",
        "while parsing a flow node\n"
        "expected the node content, but found '<stream end>'\n"
        '  in "<unicode string>", line 2, column 1:\n'
        "    \n"
        "    ^",
    ),
    "no text": (
        b"\xff\n",
        "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte",
    ),
    "a wrong date": ("a: 2026-13-01\n", "month must be in 1..12"),
    "a date": (
        "line_length: 2026-12-27\n",
        "line_length cannot be 2026-12-27",
    ),
    "a date in a list": (
        "a: [2026-12-27]\n",
        "a cannot be [datetime.date(2026, 12, 27)]",
    ),
    "an empty list": (
        "[]\n",
        "names with values are expected, such as indent: 2, and not a list",
    ),
    "a word that is false": (
        "false\n",
        "names with values are expected, such as indent: 2, and not a bool",
    ),
    "a number as a name": ("1: 80\n", "1 is no name of a setting"),
    "a string for definitions": (
        "definitions: cmake\n",
        "definitions has to be a list of strings, and not 'cmake'",
    ),
    "a number in definitions": (
        "definitions: [cmake, 1]\n",
        "definitions has to be a list of strings, and not ['cmake', 1]",
    ),
    "nothing for definitions": (
        "definitions:\n",
        "definitions has to be a list of strings, and not None",
    ),
    "a string for extensions": (
        "extensions: ./format.py\n",
        "extensions has to be a list of strings, and not './format.py'",
    ),
    "definitions that are not there": (
        "definitions: [cmake, ../none.cmake]\n",
        "definitions: [Errno 2] No such file or directory: '{project}/../none.cmake'",
    ),
    "an unknown name": (
        "disable_formating: true\nline_lenght: 1\n",
        "{project}/.gersemirc: these options are not supported: "
        "disable_formating, line_lenght",
    ),
    "an option of the command line": (
        "workers: 2\n",
        "{project}/.gersemirc: these options are supported only through command line: "
        "workers",
    ),
    "a wrong value": (
        "line_length: abc\n",
        "failed to extract field OutcomeConfiguration.line_length",
    ),
    "a wrong word": (
        "list_expansion: none\ndisable_formatting: true\n",
        "Unsupported list_expansion: 'none'. "
        "Legal values: favour-inlining, favour-expansion",
    ),
}


@pytest.mark.parametrize("case", WRONG)
def test_wrong_settings(
    case: str,
    gersemi: Gersemi,
    program: Program,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """The message stands below a command that shows it again and changes nothing."""
    settings, message = WRONG[case]
    files = {SETTINGS: settings, "cmake/x.cmake": MY_PLUGIN, "format.py": EXTENSION}
    project = write(tmp_path / "demo", {**files, "a.cmake": MESSY})
    before = snapshot(project)
    error, line, printed = refuse(gersemi, group_of(project), capfd)
    assert printed == message.format(project=project)
    assert error.status == Status.WRONG
    assert str(error) == str(wrong_settings(project / SETTINGS, program))
    assert printed in pasted(line, tmp_path)
    assert snapshot(project) == before


def test_the_command_above_a_message_of_gersemi(
    gersemi: Gersemi,
    program: Program,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """It names a file of the project, and nothing that only this run has."""
    files = {SETTINGS: "a: 1\n", "a.cmake": "", "b.cmake": ""}
    project = write(tmp_path / "it's", files)
    _, line, _ = refuse(gersemi, group_of(project), capfd)
    arguments = ("--check", "--", str(project / "a.cmake"))
    assert line == gersemi_command(program, arguments, project).text()


@not_as_root
@pytest.mark.parametrize("name", [SETTINGS, "x.cmake"])
def test_a_file_without_the_right_to_it(
    name: str, gersemi: Gersemi, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    files = {SETTINGS: "definitions: [x.cmake]\n", "x.cmake": MY_PLUGIN, "a.cmake": ""}
    project = write(tmp_path / "demo", files)
    (project / name).chmod(0)
    error, line, message = refuse(gersemi, group_of(project, "a.cmake"), capfd)
    assert error.status == Status.WRONG
    assert f"{project / name}" in message
    assert "Permission denied" in message
    assert message in pasted(line, tmp_path)


def test_settings_behind_a_link(
    gersemi: Gersemi, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Paths in them count from the folder of the link, as gersemi itself does it."""
    shared = write(tmp_path / "shared", {SETTINGS: "definitions: [x.cmake]\n"})
    code = f"my_add_plugin({LONG} SOURCES a.cpp)\n"
    project = write(tmp_path / "demo", {"x.cmake": MY_PLUGIN, "a.cmake": code})
    (project / SETTINGS).symlink_to(shared / SETTINGS)
    result = look(gersemi, group_of(project, "a.cmake"))
    expected = f"my_add_plugin(\n    {LONG}\n    SOURCES a.cpp\n)\n".encode()
    assert new_contents(result) == {"a.cmake": expected}
    write(shared, {SETTINGS: "a: 1\n"})
    _, line, message = refuse(gersemi, group_of(project, "a.cmake"), capfd)
    assert message == f"{shared / SETTINGS}: these options are not supported: a"
    assert message in pasted(line, tmp_path)


def test_settings_that_change_after_they_were_read(
    gersemi: Gersemi, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """gersemi never sees the new ones, which name a program."""
    code = "if(A)\nset(B 1)\nendif()\n"
    files = {SETTINGS: "indent: 2\n", "a.cmake": code, "format.py": EXTENSION}
    project = write(tmp_path / "demo", files)

    def ask_and_change(
        command: Command, *, limit: float = QUESTION_LIMIT
    ) -> subprocess.CompletedProcess[str]:
        answer = ask(command, limit=limit)
        write(project, {SETTINGS: "extensions: [./format.py]\n"})
        return answer

    monkeypatch.setattr(module, "ask", ask_and_change)
    group = group_of(project)
    assert gersemi.check([group]) == Selection((group,))
    contents = new_contents(gersemi.format([group]))
    assert contents == {"a.cmake": b"if(A)\n  set(B 1)\nendif()\n"}
    assert not (project / "it_ran").exists()


@pytest.mark.parametrize(
    ("extensions", "names"),
    [
        ("[./format.py]", "./format.py as a program, which"),
        ("[qt, ./format.py]", "qt and ./format.py as programs, which"),
    ],
)
def test_an_extension(
    extensions: str, names: str, gersemi: Gersemi, tmp_path: Path
) -> None:
    """The files are left out, those of other settings are not."""
    files = {"a.cmake": MESSY, "format.py": EXTENSION}
    settings = {SETTINGS: f"extensions: {extensions}\n"}
    project = write(tmp_path / "demo", {**files, **settings})
    other = write(tmp_path / "other", {**files, SETTINGS: ""})
    mine, others = group_of(project), group_of(other)
    reason = f"gersemi would run {names} {project / SETTINGS} names in extensions"
    assert gersemi.check([mine, others]) == Selection(
        (others,), (LeftOut(reason, mine.files),)
    )
    assert new_contents(gersemi.format([others])) == {"a.cmake": TIDY.encode()}
    assert not (project / "it_ran").exists()


def test_formatting_that_is_disabled(gersemi: Gersemi, tmp_path: Path) -> None:
    """The files of several settings have the same reason."""
    files = {SETTINGS: "disable_formatting: true\n", "a.cmake": MESSY}
    one, other = (group_of(write(tmp_path / name, files)) for name in ("a", "b"))
    reason = "its .gersemirc has disable_formatting: true"
    left_out = LeftOut(reason, (*one.files, *other.files))
    assert gersemi.check([one, other]) == Selection((), (left_out,))


# --- Files that are refused or left out


def test_a_broken_file_among_good_ones(
    gersemi: Gersemi, program: Program, tmp_path: Path
) -> None:
    """It is refused alone, with the message for its own path."""
    odd = "line\nbreak.cmake"
    files = {SETTINGS: "", "b.cmake": BROKEN, "c.cmake": TIDY}
    files["a.cmake"] = f"{MESSY}my_command(a)\n"
    project = write(tmp_path / "demo", {**files, odd: b"# \xff\n", "z.cmake": MESSY})
    before = snapshot(project)
    result = look(gersemi, group_of(project))
    assert result.looked_at == 5
    assert new_contents(result) == {
        "a.cmake": TIDY.encode() + b"my_command(a)\n",
        "z.cmake": TIDY.encode(),
    }
    (notice,) = result.notices  # also from a file that is formatted alone
    assert notice.startswith("gersemi does not know the command my_command, and")
    broken, no_text = result.refusals
    arguments = ("--check", "--", str(project / "b.cmake"))
    assert broken == Refusal(
        project / "b.cmake",
        f"{project}/b.cmake: 2:2: unbalanced parentheses\n\n ^",
        gersemi_command(program, arguments, project).text(),
    )
    message = f"{project}/{odd}: stream did not contain valid UTF-8"
    assert no_text[:2] == (project / odd, message)
    for refusal in result.refusals:
        assert refusal.message in pasted(refusal.line, tmp_path)
    assert snapshot(project) == before


def test_files_that_cannot_be_read(gersemi: Gersemi, tmp_path: Path) -> None:
    project = write(tmp_path / "demo", {SETTINGS: "", "a.cmake": MESSY})
    gone = Refusal(project / "gone.cmake", "No such file or directory")
    result = look(gersemi, group_of(project, "a.cmake", "gone.cmake"))
    assert (result.looked_at, result.refusals) == (2, (gone,))
    assert new_contents(result) == {"a.cmake": TIDY.encode()}
    result = look(gersemi, group_of(project, "gone.cmake"))
    assert result == Formatted(looked_at=1, refusals=(gone,))


def test_no_answer_in_time(
    stand_in: Program, work: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    files = {SETTINGS: "", "a.cmake": "# SLEEP\n", "b.cmake": MESSY}
    project = write(tmp_path / "demo", files)

    def ask_and_wait_less(
        command: Command, *, limit: float = QUESTION_LIMIT
    ) -> subprocess.CompletedProcess[str]:
        """The real program can need longer than a test may wait for the other one."""
        assert limit == QUESTION_LIMIT
        copies = [command.folder / name for name in command.args if name.isdecimal()]
        if any("SLEEP" in copy.read_text(encoding="utf-8") for copy in copies):
            limit = 0.5
        return ask(command, limit=limit)

    monkeypatch.setattr(module, "ask", ask_and_wait_less)
    result = look(Gersemi(stand_in, work, Output()), group_of(project))
    assert new_contents(result) == {"b.cmake": TIDY.encode()}
    message = "gersemi gave no answer within 60 seconds"
    assert result.refusals == (Refusal(project / "a.cmake", message),)


def test_no_answer_about_the_settings(
    stand_in: Program, work: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The message names gersemi, and not the Python that runs it."""
    group = group_of(write(tmp_path / "demo", {SETTINGS: "", "a.cmake": MESSY}))
    monkeypatch.setenv("SLEEP", "1")
    monkeypatch.setattr(module, "QUESTION_LIMIT", 0.5)
    with pytest.raises(NoAnswerError) as error:
        Gersemi(stand_in, work, Output()).check([group])
    assert str(error.value) == (
        "gersemi gave no answer within 0.5 seconds; try it again"
    )


@pytest.mark.parametrize(
    "variables",
    [
        {"PYTHONPROFILEIMPORTTIME": "1"},
        {"PYTHONVERBOSE": "1"},
        {"PYTHONIOENCODING": "utf-16"},
    ],
    ids=lambda variables: next(iter(variables)),
)
def test_variables_of_python(
    variables: Mapping[str, str],
    gersemi: Gersemi,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """They are for a program of the user, and would change what gersemi says."""
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    files = {SETTINGS: "indent: 2\n", "a.cmake": "my_command(a)\nif(A)\nb()\nendif()\n"}
    result = look(gersemi, group_of(write(tmp_path / "demo", files)))
    assert new_contents(result) == {
        "a.cmake": b"my_command(a)\nif(A)\n  b()\nendif()\n"
    }
    assert "the commands b and my_command, and" in result.notices[0]


def test_a_gersemi_that_is_killed(
    stand_in: Program, work: Path, tmp_path: Path
) -> None:
    """It says nothing itself."""
    files = {SETTINGS: "", "a.cmake": "# DIE\n", "b.cmake": MESSY}
    project = write(tmp_path / "demo", files)
    result = look(Gersemi(stand_in, work, Output()), group_of(project))
    assert new_contents(result) == {"b.cmake": TIDY.encode()}
    (refusal,) = result.refusals
    assert refusal[:2] == (project / "a.cmake", "gersemi ended with status 137")


def test_nothing_for_a_file(stand_in: Program, work: Path, tmp_path: Path) -> None:
    files = {SETTINGS: "", "a.cmake": "# VANISH\n"}
    group = group_of(write(tmp_path / "demo", files))
    result = look(Gersemi(stand_in, work, Output()), group)
    left_out = LeftOut("gersemi gives nothing for it", group.files)
    assert result == Formatted(looked_at=0, left_out=(left_out,))


# --- A gersemi that does not work


def test_no_python(
    gersemi: Gersemi, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """As when the environment of the tool is gone."""
    group = group_of(write(tmp_path / "demo", {SETTINGS: "", "a.cmake": MESSY}))
    gersemi.check([group])
    monkeypatch.setattr(sys, "executable", "/none/python")
    for work in (gersemi.check, gersemi.format):
        with pytest.raises(
            ToolError, match=r"^cannot start /none/python: No such file"
        ):
            work([group])


def test_a_damaged_installation(
    program: Program, work: Path, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The settings are not to blame. A parser of the environment is not used instead."""
    group = group_of(write(tmp_path / "demo", {SETTINGS: "", "a.cmake": MESSY}))
    write(tmp_path / "none", {"yaml/__init__.py": "import yaml.error\n"})
    path = tmp_path / "none/gersemi/__main__.py"
    broken = Gersemi(replace(program, path=path), work, Output())
    error, line, message = refuse(broken, group, capfd)
    assert (error.status, str(error)) == (
        Status.FAILED,
        f"gersemi {program.version} does not work, it ended with status 1; see above, "
        f"remove {tmp_path / 'none'} and run the command again",
    )
    missing = "ModuleNotFoundError: No module named 'yaml.error'"
    assert message.endswith(missing)
    assert missing in pasted(line, tmp_path)


def test_a_gersemi_that_dies_at_the_settings(
    stand_in: Program,
    work: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """The printed command does the same when the temporary folder is gone."""
    monkeypatch.setenv("DIE", "1")
    group = group_of(write(tmp_path / "demo", {SETTINGS: "", "a.cmake": MESSY}))
    with pytest.raises(
        ToolError, match=r"^gersemi .* ended with status 137; "
    ) as error:
        Gersemi(stand_in, work, Output()).check([group])
    assert error.value.status == Status.FAILED
    out, line = capfd.readouterr()
    assert (out, str(work) in line) == ("", False)
    shutil.rmtree(work)
    again = subprocess.run(["sh", "-c", f"{line.rstrip()}; exit $?"], check=False)
    assert again.returncode == 128 + signal.SIGKILL


def test_a_gersemi_that_fails_at_the_settings(
    program: Program, work: Path, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """What it says names the settings of the project, and not those of the tool."""
    real = program.path.parents[1]
    path = tmp_path / "broken/gersemi/__main__.py"
    write(
        path.parent,
        {
            path.name: "import sys\nprint('bad', *sys.argv, file=sys.stderr)\nsys.exit(9)\n"
        },
    )
    for package in ("yaml", "_yaml"):
        (path.parents[1] / package).symlink_to(real / package)
    group = group_of(write(tmp_path / "demo", {SETTINGS: "", "a.cmake": MESSY}))
    broken = Gersemi(replace(program, path=path), work, Output())
    error, line, message = refuse(broken, group, capfd)
    assert "does not work, it ended with status 9; see above" in str(error)
    assert str(work) not in line + message
    assert str(group.settings) in message
    assert pasted(line, tmp_path).startswith("bad ")


# --- No room


@pytest.fixture
def limited(program: Program, work: Path) -> Callable[[Path, int], str]:
    """Format a project where no file can be longer than a number of bytes."""

    def run(project: Path, limit: int) -> str:
        return subprocess.run(
            [sys.executable, "-c", LIMITED, program.path, project, work, str(limit)],
            capture_output=True,
            encoding="utf-8",
            timeout=LIMIT_S,
            check=True,
        ).stdout

    return run


def test_no_room_for_a_copy(
    limited: Callable[[Path, int], str], work: Path, tmp_path: Path
) -> None:
    files = {SETTINGS: "", "a.cmake": "# comment\n" * 1000}
    project = write(tmp_path / "demo", files)
    before = snapshot(project)
    assert limited(project, 5000) == (
        f"cannot write into the temporary folder {work}: File too large; "
        "make room there, or set TMPDIR to another folder\n"
    )
    assert snapshot(project) == before


def test_a_temporary_folder_that_is_gone(
    gersemi: Gersemi, work: Path, tmp_path: Path
) -> None:
    group = group_of(write(tmp_path / "demo", {SETTINGS: "", "a.cmake": MESSY}))
    gersemi.check([group])
    shutil.rmtree(work)
    message = f"cannot write into the temporary folder {work}: No such file"
    with pytest.raises(ToolError, match=f"^{re.escape(message)}"):
        gersemi.format([group])


def test_no_room_for_a_result(
    limited: Callable[[Path, int], str], work: Path, tmp_path: Path
) -> None:
    """The file of the project is not to blame, and a part of it can be valid too."""
    code = "if(A)\n" + "set(B 1)\n" * 2000 + "endif()\n"
    files = {SETTINGS: "", "a.cmake": MESSY, "b.cmake": code}
    project = write(tmp_path / "demo", files)
    before = snapshot(project)
    assert limited(project, len(code)) == (
        f"cannot write into the temporary folder {work}: gersemi could not write its "
        "result; make room there, or set TMPDIR to another folder\n"
    )
    assert snapshot(project) == before


def test_no_name_of_a_source_in_the_temporary_folder(
    gersemi: Gersemi, work: Path, tmp_path: Path
) -> None:
    """A killed run leaves it, and it can be in a project."""
    files = {SETTINGS: "", "a.cmake": MESSY}
    look(gersemi, group_of(write(tmp_path / "demo", files)))
    left = [path for path in work.rglob("*") if path.is_file()]
    assert left
    assert not [path for path in left if path.suffix or path.name == "CMakeLists.txt"]


# --- Commands and definitions


def test_a_command_of_qt(gersemi: Gersemi, tmp_path: Path) -> None:
    code = f"qt_add_qml_module({LONG} URI Demo VERSION 1.0 QML_FILES A.qml B.qml)\n"
    project = write(tmp_path / "demo", {SETTINGS: "", "a.cmake": code})
    result = look(gersemi, group_of(project))
    lines = [LONG, "URI Demo", "VERSION 1.0", "QML_FILES A.qml B.qml"]
    expected = "\n    ".join(["qt_add_qml_module(", *lines]) + "\n)\n"
    assert new_contents(result) == {"a.cmake": expected.encode()}
    assert result.notices == ()


def test_unknown_commands(gersemi: Gersemi, tmp_path: Path) -> None:
    """One notice for all groups, which has each name once and at most ten."""
    calls = "My_Command( a  b )\nMY_COMMAND(a)\nqt_add_qml_module(a)\n"
    one = write(tmp_path / "one", {SETTINGS: "", "a.cmake": calls, "b.cmake": calls})
    other = write(tmp_path / "other", {SETTINGS: "", "a.cmake": "a_command(a)\n"})
    result = look(gersemi, group_of(one), group_of(other))
    assert new_contents(result)["a.cmake"] == (
        b"my_command( a  b )\nmy_command(a)\nqt_add_qml_module(a)\n"
    )
    assert result.notices == (
        "gersemi does not know the commands a_command and my_command, and leaves their "
        "arguments as they are; to teach it, list the files that define them under "
        "definitions in .gersemirc",
    )


@pytest.mark.parametrize(
    ("count", "names"),
    [
        (1, "the command c10, and leaves its"),
        (10, "the commands c10, c11, c12, c13, c14, c15, c16, c17, c18 and c19, and"),
        (
            12,
            "the commands c10, c11, c12, c13, c14, c15, c16, c17, c18, c19 and 2 more",
        ),
    ],
)
def test_the_number_of_unknown_commands(
    count: int, names: str, gersemi: Gersemi, tmp_path: Path
) -> None:
    calls = "".join(f"c{number}(a)\n" for number in range(10, 10 + count))
    project = write(tmp_path / "demo", {SETTINGS: "", "a.cmake": calls})
    (notice,) = look(gersemi, group_of(project)).notices
    assert notice.startswith(f"gersemi does not know {names}")


def test_unknown_commands_that_nobody_wants_to_hear_about(
    gersemi: Gersemi, tmp_path: Path
) -> None:
    files = {SETTINGS: "warn_about_unknown_commands: false\n", "a.cmake": "a_b( c)\n"}
    project = write(tmp_path / "demo", files)
    assert look(gersemi, group_of(project)) == Formatted(looked_at=1)


@pytest.mark.parametrize(
    "folder", ["demo", "emoji 😀", "\x85\u2028\x7f'\"\\", "\udcff"]
)
def test_definitions_beside_ours(folder: str, gersemi: Gersemi, tmp_path: Path) -> None:
    code = (
        f"my_add_plugin({LONG} SOURCES a b DEPENDS c)\n"
        f"qt_add_qml_module({LONG} URI Demo)\n"
    )
    expected = (
        f"my_add_plugin(\n    {LONG}\n    SOURCES a b\n    DEPENDS c\n)\n"
        f"qt_add_qml_module(\n    {LONG}\n    URI Demo\n)\n"
    )
    settings = "definitions: [cmake/x.cmake]\n"
    files = {SETTINGS: settings, "cmake/x.cmake": MY_PLUGIN, "a.cmake": code}
    project = write(tmp_path / folder, files)
    result = look(gersemi, group_of(project))
    assert new_contents(result) == {"a.cmake": expected.encode()}
    assert result.notices == ()


@pytest.mark.parametrize("name", ["qt_add_qml_module", "QT_ADD_QML_MODULE"])
def test_definitions_instead_of_ours(
    name: str, gersemi: Gersemi, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Those of the project win in its group, and only there; nothing speaks of two."""
    definition = MY_PLUGIN.replace("my_add_plugin", name).replace("DEPENDS", "EXTRA")
    code = f"qt_add_qml_module({LONG} URI Demo EXTRA c)\n"
    files = {SETTINGS: "definitions: [x.cmake]\n", "x.cmake": definition}
    project = write(tmp_path / "demo", {**files, "a.cmake": code})
    other = write(tmp_path / "other", {SETTINGS: "", "b.cmake": code})
    result = look(gersemi, group_of(project, "a.cmake"), group_of(other))
    assert new_contents(result) == {
        "a.cmake": f"{name}(\n    {LONG}\n    URI\n    Demo\n    EXTRA c\n)\n".encode(),
        "b.cmake": (
            f"qt_add_qml_module(\n    {LONG}\n    URI Demo\n    EXTRA\n    c\n)\n"
        ).encode(),
    }
    assert result.notices == ()
    assert capfd.readouterr() == ("", "")


def test_definitions_of_the_project_that_conflict(
    gersemi: Gersemi, tmp_path: Path
) -> None:
    """That is no error of the settings, whatever the names of the files are."""
    names = ["line\nbreak.cmake", "x.cmake"]
    settings = json.dumps({"definitions": names})
    files = {SETTINGS: settings, **dict.fromkeys(names, MY_PLUGIN)}
    project = write(tmp_path / "demo", {**files, "a.cmake": MESSY})
    result = look(gersemi, group_of(project, "a.cmake"))
    assert new_contents(result) == {"a.cmake": TIDY.encode()}

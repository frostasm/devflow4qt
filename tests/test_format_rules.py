"""The general rules of `format`, in combinations of arguments and projects from PICT.

`data/format.pict` says what the columns of `data/format.tsv` mean and how the table is
made, `format_rules.py` what has to hold for every row. No result is written by hand:
which files count and which settings they have follows from the small model in `Model`,
and what a formatter makes of a file from this formatter started alone, on a copy.
"""

import csv
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import IO, Final

import pytest

from devflow4qt.output import COMMAND, shown
from devflow4qt.programs import CLANG_FORMAT, GERSEMI, Program
from tests.format_rules import Case, Expected, _check_result, check_rules
from tests.processes import LIMIT_S
from tests.rules import SECRET, SECRET_NAME, VERBOSE
from tests.samples import CYRILLIC
from tests.support import Result, git

type Row = Mapping[str, str]

TABLE: Final = Path(__file__).parent / "data/format.tsv"
VALUES: Final = TABLE.with_suffix(".pict")
NOT_GIVEN: Final = "-"
CXX: Final = "CXX"
CMAKE: Final = "CMAKE"
PROGRAM: Final = {CXX: CLANG_FORMAT, CMAKE: GERSEMI}
# The names of the settings in a folder; the first one counts.
SETTINGS: Final = {CXX: (".clang-format", "_clang-format"), CMAKE: (".gersemirc",)}
# A settings file of this value has no section for Objective-C.
ONLY_CPP: Final = "Language: Cpp"
# The settings of the root of the project, and of one folder that differs from them.
NEAR: Final = {
    CXX: "Language: Cpp\nBasedOnStyle: LLVM\nIndentWidth: 4\n",
    CMAKE: "indent: 2\n",
}
FAR: Final = {
    CXX: "Language: Cpp\nBasedOnStyle: LLVM\nIndentWidth: 8\n",
    CMAKE: "indent: 7\n",
}
SPECIAL: Final = {
    CXX: {
        "off": "Language: Cpp\nDisableFormat: true\n",
        "~broken": "Language: Cpp\nIndentWidth: [\n",
        "~unknown": "Language: Cpp\nNoSuchKey: true\n",
    },
    CMAKE: {
        "off": "disable_formatting: true\n",
        "extensions": "extensions: [./extension.py]\n",
        "~broken": "indent: [\n",
        "~unknown": "disable_formating: true\n",
    },
}
SWITCHED_OFF: Final = ("off", "extensions")
WRONG_SETTINGS: Final = ("~broken", "~unknown")
# Would be run by gersemi as an extension.
EXTENSION: Final = "from pathlib import Path\nPath(__file__).with_name('ran').touch()\n"
DEFINITIONS: Final = (
    "function(my_command)\n"
    '  cmake_parse_arguments(A "" "" "SOURCES" ${ARGN})\n'
    "endfunction()\n"
)

UNFORMATTED: Final = {
    CXX: b"int   f( int a ){\nif(a){return 1;}\nreturn 0;}\n",
    CMAKE: b"if(A)\nSET(B    1)\nendif()\n",
}
CONTENT: Final = {
    "objc": b"@interface   A : B\n- (void)f ;\n@end\n",
    "blank": b"   ",
    "broken": b"SET(B    1\n",
    "command": b"my_command(name SOURCES  first.cpp    second.cpp)\nSET(B    1)\n",
}
# The names of the two files, without the suffix.
NAMES: Final = {
    "plain": "one",
    "space": "my file",
    "dash": "-x",
    "newline": "a\nb",
    "bytes": os.fsdecode(b"q\xff"),
    "brackets": "[1]",
    "at": "@list",
    "cyrillic": CYRILLIC,
}
PROJECTS: Final = {
    "plain": "app",
    "odd": "a *[1]",
    "newline": "a\nb",
    "cyrillic": CYRILLIC,
}
# The folder of the file of the row, by what is special about it.
FOLDERS: Final = {CXX: "src", CMAKE: "cmake"}
SPECIAL_FOLDERS: Final = {
    "ignored": {CXX: "build", CMAKE: "build"},
    "generated": {CXX: "out", CMAKE: "out"},
    "foreign": {CXX: "sub", CMAKE: "sub2"},
    # A folder of its own, which is moved or closed after the commit.
    "sealed": {CXX: "src/inner", CMAKE: "cmake/inner"},
    "behind": {CXX: "src/inner", CMAKE: "cmake/inner"},
}
# git does not list what is in such a file or behind such a link.
NOT_LISTED: Final = (
    "ignored",
    "generated",
    "foreign",
    "link",
    "removed",
    "behind",
)
# Changed, but cannot be replaced.
STAYS: Final = ("locked", "linked", "sealed")
# git does not track these.
UNTRACKED: Final = ("new", "ignored", "generated", "foreign")


@dataclass
class File:
    """A source file of the project of a row, as the model knows it.

    Attributes:
        kind: `CXX` or `CMAKE`.
        path: Its place in the project.
        state: What is special about it, a value of the parameter of its kind.
    """

    kind: str
    path: Path
    state: str = "plain"

    @property
    def is_there(self) -> bool:
        return self.state != "removed"

    @property
    def is_listed(self) -> bool:
        """Whether git tracks it or would add it, so that it counts in a folder."""
        return self.state not in NOT_LISTED


class Model:
    """The project of a row, and what the requirements say about a run in it.

    The folders: `work/app` is the project; with PLACE `below`, `work` is the root of the
    repository, otherwise `app` is it, and with `bare` there is none. `away` is another
    folder, `foreign` has files of somebody else.
    """

    def __init__(self, root: Path, row: Row) -> None:
        self.row = row
        self.root = root
        self.work = root / "work"
        self.project = self.work / PROJECTS[row["FOLDER"]]
        self.repository = None
        if row["PLACE"] != "bare":
            self.repository = self.work if row["PLACE"] == "below" else self.project
        self.top = self.repository or self.project
        name = NAMES[row["NAME"]]
        self.files = {
            key: File(kind, self.project / place)
            for key, kind, place in (
                ("main", CXX, "src/main.cpp"),
                ("util", CXX, "util.cpp"),
                ("generated", CXX, "out/gen.cpp"),
                ("moc", CXX, "build/moc.cpp"),
                ("lists", CMAKE, "CMakeLists.txt"),
            )
        }
        self.files["generated"].state = "generated"
        self.files["moc"].state = "ignored"
        for kind, key, usual in ((CXX, "cxx", ".cpp"), (CMAKE, "cmake", ".cmake")):
            state = row[kind]
            suffix = ".h" if state == "objc" else usual
            folder = SPECIAL_FOLDERS.get(state, FOLDERS)[kind]
            self.files[key] = File(kind, self.project / folder / (name + suffix), state)
        if row["CMAKESET"] == "defs":
            self.files["definitions"] = File(CMAKE, self.project / "defs.cmake")
        self.settings = self._settings()
        # What `.clang-format-ignore` of the project names, if there is one. Whether it
        # counts, clang-format tells: it takes `[` in the path of the project for a
        # pattern, and then ignores nothing.
        self.ignore_file = None
        if row[CXX] == "clangignore":
            ignored = self.files["cxx"].path.parent.relative_to(self.project)
            self.ignore_file = ignored.as_posix()

    def _settings(self) -> dict[Path, str]:
        """Return the settings files, each with the value that says what is in it."""
        found = {}
        for kind, key in ((CXX, "cxx"), (CMAKE, "cmake")):
            value = self.row[f"{kind}SET"]
            beside = self.files[key].path.parent
            name = SETTINGS[kind][0]
            if value in ("root", "both", "defs", *SPECIAL[kind]):
                found[self.project / name] = value if value == "defs" else "near"
            if value in ("empty", "linked"):
                found[self.project / name] = value
            if value == "underscore":
                found[self.project / SETTINGS[kind][1]] = "near"
            if value in ("beside", "both"):
                found[beside / name] = "far"
            if value == "above":
                found[self.work / name] = "near"
            if value in SPECIAL[kind]:
                found[beside / name] = value
        return found

    def settings_of(self, file: File) -> Path | None:
        """Return the nearest settings file, up to the root of the work tree."""
        for folder in file.path.parents:
            for name in SETTINGS[file.kind]:
                if (path := folder / name) in self.settings:
                    return path
            if folder == self.top:
                return None
        return None

    def value_of(self, file: File) -> str:
        """Return what is in the settings of a file that has some."""
        path = self.settings_of(file)
        assert path, file
        return self.settings[path]

    def settings_text(self, path: Path) -> str:
        value = self.settings[path]
        kind = CXX if path.name in SETTINGS[CXX] else CMAKE
        if value == "empty":
            return ""
        if value == "linked":
            return NEAR[kind]
        if value == "defs":
            return f"{NEAR[CMAKE]}definitions: [defs.cmake]\n"
        return {"near": NEAR[kind], "far": FAR[kind], **SPECIAL[kind]}[value]

    def cwd(self) -> Path:
        return {
            "project": self.project,
            "inside": self.project / "src",
            "parent": self.work,
            "away": self.root / "away",
        }[self.row["CWD"]]

    def arguments(self) -> list[str]:
        """Return the arguments of the row, without `--dry-run`."""
        words = []
        if self.row["CWD"] == "parent":
            words += ["--project", self.project.name]
        if self.row["CWD"] == "away":
            words += ["--project", str(self.project)]
        if self.row["VERBOSE"] == "on":
            words.append(VERBOSE)
        if self.row["DASHES"] == "yes":
            words.append("--")
        paths = [self.spelled(target) for target in self.named()]
        if self.row["NAMED"] == "twice":
            paths[1] = str(self.named()[1])  # the same file in other words
        return words + paths

    def named(self) -> list[Path | str]:
        """Return what the row names: paths, or words that are no path."""
        cxx, cmake = self.files["cxx"].path, self.files["cmake"].path
        found: dict[str, list[Path | str]] = {
            NOT_GIVEN: [],
            "cxx": [cxx],
            "cmake": [cmake],
            "both": [cxx, cmake],
            "twice": [cxx, cxx],
            "folder": [self.project / "src"],
            "dot": [self.cwd()],
            "above": [self.work],
            "other": [self.project / "notes.txt"],
            "barren": [self.project / "qml"],
            "~missing": [self.project / "src/no-such.cpp"],
            "~outside": [self.root / "foreign/theirs.cpp"],
            "~empty": [""],
        }
        return found[self.row["NAMED"]]

    def spelled(self, target: Path | str) -> str:
        """Return a path as the row writes it."""
        if isinstance(target, str):
            return target
        cwd, spell = self.cwd(), self.row["SPELL"]
        if self.row["NAMED"] == "dot":
            return "."
        if spell == "absolute":
            return str(target)
        if spell == "linked" and target.is_relative_to(self.project):
            inside = target.relative_to(self.project)
            return f"{self.root}/alias/{inside}"
        relative = os.path.relpath(target, cwd)
        if spell == "dotted":
            back = os.path.relpath(self.project / "src", cwd)
            return f"{back}/../{os.path.relpath(target, self.project)}"
        return relative


class Outcome(Enum):
    """What becomes of a file that counts and gets no new content."""

    LEFT_OUT = auto()
    FAILS = auto()
    STAYS_AS_IT_IS = auto()


@dataclass(frozen=True)
class Choice:
    """Which files a run is about, before any formatter sees one.

    Attributes:
        status: 2 or 3 when the run ends before it, otherwise 0.
        counted: The files that count and have settings.
        left_out: What a notice has to name.
    """

    status: int = 0
    counted: tuple[File, ...] = ()
    left_out: tuple[Path, ...] = ()


def choose(model: Model) -> Choice:
    """Say which files a run takes, as the requirements of `format` say it."""
    named = model.named()
    if not named and model.row["DASHES"] == "yes":
        return Choice()  # an empty list
    if not named:
        return _from_folders(model, [model.project], {}, [], is_named=False)
    taken: dict[Path, File] = {}
    folders: list[Path] = []
    left_out: list[Path] = []
    for target in named:
        match _take(model, target):
            case None:
                return Choice(2)
            case File() as file:
                taken[file.path] = file
            case "folder", path:
                folders.append(path)
            case "left out", path:
                left_out.append(path)
    return _from_folders(model, folders, taken, left_out, is_named=True)


def _from_folders(
    model: Model,
    folders: Sequence[Path],
    taken: dict[Path, File],
    left_out: list[Path],
    *,
    is_named: bool,
) -> Choice:
    """Add the files of the folders, and keep those with settings."""
    if folders:
        if not model.repository:
            return Choice(2)
        if model.row["PLACE"] == "nogit":
            return Choice(3)
        for folder in folders:
            _take_folder(model, folder, taken, left_out, is_named=is_named)
    counted = []
    for path, file in sorted(taken.items()):
        if model.settings_of(file):
            counted.append(file)
        else:
            left_out.append(path)
    if not is_named and not counted:
        return Choice(2)
    return Choice(0, tuple(counted), tuple(left_out))


def _take(model: Model, target: Path | str) -> File | tuple[str, Path] | None:
    """Say what a named path is: a file, a folder, left out; None when it is wrong."""
    if isinstance(target, str):
        return None  # empty
    file = next((one for one in model.files.values() if one.path == target), None)
    # A link in the folder of a path is followed, out of the repository here.
    if (file and file.state == "behind") or not target.is_relative_to(model.top):
        return None
    if model.project.is_relative_to(target) or target.name in ("src", "qml"):
        # In a folder that holds the project, only the files of the project count.
        return "folder", max(target, model.project, key=lambda path: len(path.parts))
    if file and not file.is_there:
        # Without git nothing shows that it was removed.
        known = model.repository and model.row["PLACE"] != "nogit"
        return ("left out", target) if known else None
    if file and file.state not in ("link", "foreign"):
        return file
    return ("left out", target) if file or target.name == "notes.txt" else None


def _take_folder(
    model: Model,
    folder: Path,
    taken: dict[Path, File],
    left_out: list[Path],
    *,
    is_named: bool,
) -> None:
    """Take the files of a folder, and what of them a notice has to name."""
    inside = [one for one in model.files.values() if one.path.is_relative_to(folder)]
    found = [one for one in inside if one.is_listed]
    taken.update((one.path, one) for one in found)
    # What git names there, but what does not count.
    hidden = [
        one.path for one in inside if one.state == "generated" and one.path not in taken
    ]
    left_out += hidden
    if is_named and not found and not hidden:
        left_out.append(folder)


def expect(
    model: Model,
    choice: Choice,
    installed: set[str],
    alone: Callable[[File], bytes | None],
) -> Expected:
    """Say what a run has to end with, when only these formatters are asked.

    Args:
        model: The project of the row.
        choice: The files of the run.
        installed: The names of the formatters that are asked: all for a real run.
        alone: What the formatter of a file makes of it, on its own; None when it
            refuses the file.
    """
    cwd = model.cwd()

    def name(path: Path) -> str:
        return shown(os.path.relpath(path, cwd))

    if choice.status:
        return Expected(choice.status, wrong=choice.status == 2)
    asked = [one for one in choice.counted if PROGRAM[one.kind] in installed]
    if any(model.value_of(one) in WRONG_SETTINGS for one in asked):
        return Expected(2, wrong=True)
    noticed = [name(path) for path in choice.left_out]
    looked_at = {PROGRAM[one.kind]: 0 for one in asked}
    changes = dict.fromkeys(looked_at, 0)
    failed, written, unknown = [], {}, False
    for file in asked:
        program = PROGRAM[file.kind]
        match _outcome(model, file, alone):
            case Outcome.LEFT_OUT:
                noticed.append(name(file.path))
                continue
            case Outcome.FAILS:
                failed.append(name(file.path))
                # gersemi says it for a file that it refuses; the tool for the others.
                if file.state == "unreadable" or file.state in STAYS:
                    noticed.append(name(file.path))
            case bytes() as new:
                changes[program] += 1
                written[file.path] = new
        looked_at[program] += 1
        unknown |= file.state == "command" and model.row["CMAKESET"] != "defs"
    printed = sorted(written, key=os.fsencode)
    return Expected(
        1 if failed else 0,
        printed=tuple(map(name, printed)),
        written={path: written[path] for path in printed},
        failed=tuple(failed),
        noticed=tuple(noticed),
        counts={one: (looked_at[one], changes[one]) for one in looked_at},
        unknown=unknown,
    )


def _outcome(
    model: Model, file: File, alone: Callable[[File], bytes | None]
) -> Outcome | bytes:
    """Say what becomes of a file that counts; bytes are its new content."""
    value = model.value_of(file)
    if value in SWITCHED_OFF:
        return Outcome.LEFT_OUT
    if file.state == "unreadable":
        return Outcome.FAILS
    old = file.path.read_bytes()
    new = alone(file)
    path = model.settings_of(file)
    assert path
    objc = file.state == "objc" and ONLY_CPP in model.settings_text(path)
    if objc or (new == b"" and old):
        return Outcome.LEFT_OUT
    if new is None or (new != old and file.state in STAYS):
        return Outcome.FAILS
    return new if new != old else Outcome.STAYS_AS_IT_IS


def formatter(programs: Mapping[str, Program], kind: str, path: Path) -> bytes | None:
    """Return what its formatter alone makes of a file; None when it refuses the file.

    clang-format gives nothing for a file that it ignores. gersemi writes into the file,
    which is a copy here.
    """
    program = programs[PROGRAM[kind]].path
    env = dict(os.environ)
    command = [str(program), "--", str(path)]
    if kind == CMAKE:
        env["PYTHONPATH"] = str(program.parents[1])
        command = [sys.executable, "-P", "-m", "gersemi", "--no-cache", "-i", str(path)]
    done = subprocess.run(
        command,
        cwd=path.parent,
        env=env,
        capture_output=True,
        timeout=LIMIT_S,
        check=False,
    )
    if done.returncode:
        return None
    return path.read_bytes() if kind == CMAKE else done.stdout


def build(model: Model, programs: Mapping[str, Program], oracle: Path) -> None:
    """Write the project of a row, and keep a copy for the formatters alone."""
    _write_others(model)
    _write_settings(model)
    _write_sources(model)
    shutil.copytree(model.work, oracle, symlinks=True)
    _format_done(model, programs, oracle)
    _commit(model)
    _make_special(model)


def _write_others(model: Model) -> None:
    """Write what no run may change."""
    project, root = model.project, model.root
    for folder in (project / "src", project / "qml", project / "out"):
        folder.mkdir(parents=True)
    (root / "away").mkdir()
    (root / "tmp").mkdir()
    (root / "foreign").mkdir()
    for theirs in (root / "foreign/theirs.cpp", model.work / "outer.cpp"):
        theirs.write_bytes(UNFORMATTED[CXX])
    (root / "alias").symlink_to(project)
    (project / "notes.txt").write_bytes(UNFORMATTED[CXX])
    (project / "qml/Main.qml").write_text("Item{  }\n", encoding="utf-8")
    (project / "config.h.in").write_bytes(UNFORMATTED[CXX])
    (project / "out/CMakeCache.txt").write_text("", encoding="utf-8")
    (project / ".gitignore").write_text("build/\n", encoding="utf-8")


def _write_settings(model: Model) -> None:
    for path, value in model.settings.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        text = model.settings_text(path)
        if value == "linked":
            theirs = model.root / "foreign" / f"settings{path.name}"
            theirs.write_text(text, encoding="utf-8")
            path.symlink_to(theirs)
        else:
            path.write_text(text, encoding="utf-8")
    if model.row["CMAKESET"] == "extensions":
        beside = model.files["cmake"].path.parent
        beside.mkdir(parents=True, exist_ok=True)
        (beside / "extension.py").write_text(EXTENSION, encoding="utf-8")
    if model.ignore_file:
        (model.project / ".clang-format-ignore").write_text(
            f"{model.ignore_file}/*\n", encoding="utf-8"
        )


def _write_sources(model: Model) -> None:
    for key, file in model.files.items():
        file.path.parent.mkdir(parents=True, exist_ok=True)
        content = CONTENT.get(file.state, UNFORMATTED[file.kind])
        if file.state == "crlf":
            content = content.replace(b"\n", b"\r\n")
        if key == "definitions":
            content = DEFINITIONS.encode()
        if key == "lists":
            head = (
                b"cmake_minimum_required(VERSION 3.21)\nproject(demo LANGUAGES NONE)\n"
            )
            content = head + content
        file.path.write_bytes(content)


def _format_done(model: Model, programs: Mapping[str, Program], oracle: Path) -> None:
    """Give the files that are formatted already what their formatter gives them."""
    for file in model.files.values():
        if file.state == "done" and model.settings_of(file):
            copy = oracle / file.path.relative_to(model.work)
            if done := formatter(programs, file.kind, copy):
                file.path.write_bytes(done)
                copy.write_bytes(done)


def _commit(model: Model) -> None:
    """Add to git what the row does not leave untracked."""
    for file in model.files.values():
        if file.state == "link":
            target = model.root / "foreign" / file.path.name
            target.write_bytes(UNFORMATTED[file.kind])
            file.path.unlink()
            file.path.symlink_to(target)
    repository = model.repository
    if not repository:
        return
    git(repository, "init", "--quiet")
    git(repository, "add", "--all")
    for file in model.files.values():
        if file.state in UNTRACKED:
            path = str(file.path.relative_to(repository))
            untrack = ("rm", "--cached", "--quiet", "--ignore-unmatch", "--", path)
            git(repository, "--literal-pathspecs", *untrack)
    git(repository, "commit", "--quiet", "--message", "first")


def _make_special(model: Model) -> None:
    for file in model.files.values():
        if file.state == "foreign":
            git(file.path.parent, "init", "--quiet")
        if file.state == "removed":
            file.path.unlink()
        if file.state == "linked":
            os.link(file.path, model.root / f"second-{file.kind}")
        if file.state == "locked":
            file.path.chmod(0o444)
        if file.state == "executable":
            file.path.chmod(0o751)
        if file.state == "sealed":
            file.path.parent.chmod(0o555)
        if file.state == "behind":
            theirs = model.root / "foreign" / f"inner-{file.kind}"
            file.path.parent.rename(theirs)
            file.path.parent.symlink_to(theirs)
        if file.state == "unreadable":
            file.path.chmod(0o000)


def environment(model: Model, programs_home: Path, data: Path) -> dict[str, str]:
    """Return the variables of the caller of a row, and give it its folder of data."""
    row, root = model.row, model.root
    env = {
        **os.environ,
        "XDG_DATA_HOME": str(data),
        "TMPDIR": str(root / "tmp"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        SECRET_NAME: SECRET,
    }
    there = data / COMMAND / "programs"
    there.mkdir(parents=True)
    wanted = {"both": (CLANG_FORMAT, GERSEMI), "none": (), "clang": (CLANG_FORMAT,)}
    for name in wanted.get(row["INSTALLED"], (GERSEMI,)):
        for folder in (programs_home / COMMAND / "programs").glob(f"{name}-*"):
            (there / folder.name).symlink_to(folder)
    if row["PLACE"] == "nogit":
        only = root / "only-uv"
        only.mkdir()
        uv = env.get("UV") or shutil.which("uv")
        assert uv
        (only / "uv").symlink_to(uv)
        env["PATH"] = str(only)
    match row["CALLER"]:
        case "c":
            env["LC_ALL"] = "C"
        case "tmp_odd":
            (root / "t m [1]\n").mkdir()
            env["TMPDIR"] = str(root / "t m [1]\n")
        case "tmp_inside":
            (model.project / "tmp").mkdir()
            env["TMPDIR"] = str(model.project / "tmp")
        case "hook":
            assert model.repository
            env["GIT_DIR"] = str(model.repository / ".git")
            env["GIT_WORK_TREE"] = str(model.repository)
            # As for a commit of some files. No list of the run may come from it.
            env["GIT_INDEX_FILE"] = str(root / "other-index")
        case "stray":
            _stray(model, env)
    return env


def _stray(model: Model, env: dict[str, str]) -> None:
    """Put programs, packages and settings around that no run may use."""
    stray = model.root / "stray"
    (stray / "bin").mkdir(parents=True)
    (stray / "yaml.py").write_text("raise SystemExit(9)\n", encoding="utf-8")
    for name in (CLANG_FORMAT, GERSEMI):
        program = stray / "bin" / name
        program.write_text("#!/bin/sh\nexit 9\n", encoding="utf-8")
        program.chmod(0o755)
    env["PYTHONPATH"] = env["VIRTUAL_ENV"] = str(stray)
    env["PATH"] = f"{stray / 'bin'}{os.pathsep}{env['PATH']}"
    if model.repository:
        trap = stray / "fsmonitor"
        trap.write_text(f"#!/bin/sh\ntouch {stray}/ran\n", encoding="utf-8")
        trap.chmod(0o755)
        git(model.repository, "config", "core.fsmonitor", str(trap))


def runner(
    tool: Path, model: Model, env: Mapping[str, str], words: Sequence[str]
) -> Callable[[Sequence[str]], Result]:
    """Return what runs the command of a row, with the outputs that the row has."""
    output = model.row["OUTPUT"]
    place = model.root.parent

    def run(first: Sequence[str]) -> Result:
        command = [str(tool), "format", *first, *words]
        out: int | IO[bytes] = subprocess.PIPE
        err: int | IO[bytes] = subprocess.PIPE
        closed = None
        with (
            (place / "out").open("wb") as out_file,
            (place / "err").open("wb") as other,
        ):
            match output:
                case "file":
                    out = out_file
                case "errors":
                    err = other
                case "both":
                    out, err = other, subprocess.STDOUT
                case "closed":
                    reader, closed = os.pipe()
                    os.close(reader)
                    out = closed
            done = subprocess.run(
                command,
                cwd=model.cwd(),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                timeout=LIMIT_S,
                check=False,
            )
            if closed is not None:
                os.close(closed)
        texts = [done.stdout or b"", done.stderr or b""]
        if output == "file":
            texts[0] = (place / "out").read_bytes()
        if output == "errors":
            texts[1] = (place / "err").read_bytes()
        if output == "both":
            texts = [(place / "err").read_bytes()] * 2
        return Result(done.returncode, *map(os.fsdecode, texts))

    return run


def rows() -> list[Row]:
    """Return the rows of the table."""
    with TABLE.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


def cases() -> list[pytest.ParameterSet]:
    """Return the rows of the table, each with its values as its name."""
    return [
        pytest.param(row, id=f"{number:02}-{row['NAMED']}-{row[CXX]}-{row[CMAKE]}")
        for number, row in enumerate(rows(), 1)
    ]


def test_what_the_rows_reach() -> None:
    """A value proves nothing in a row that ends before, or that does not name its file."""
    states = {"cxx": CXX, "cmake": CMAKE}
    wanted: set[tuple[str, str]] = set()
    for line in VALUES.read_text(encoding="utf-8").splitlines():
        name, _, values = line.partition(": ")
        if name.removesuffix("SET") in states.values():
            wanted.update((name, value) for value in values.split(", "))
    for kind in states.values():
        # No formatter sees such a file, or one without settings.
        wanted -= {(kind, state) for state in ("link", "removed", "foreign", "behind")}
        wanted.remove((f"{kind}SET", "none"))
    reached: set[tuple[str, str]] = set()
    for row in rows():
        model = Model(Path("/row"), row)
        counted = choose(model).counted
        is_refused = any(model.value_of(file) in WRONG_SETTINGS for file in counted)
        for key, kind in states.items():
            settings = row[f"{kind}SET"]
            if model.files[key] not in counted:
                continue
            if settings in WRONG_SETTINGS or not is_refused:
                reached.add((f"{kind}SET", settings))
            if settings not in SWITCHED_OFF and not is_refused:
                reached.add((kind, row[kind]))
    assert wanted - reached == set()


@pytest.mark.parametrize("output", ["pipes", "both"])
def test_a_path_too_many_is_noticed(output: str, tmp_path: Path) -> None:
    """The rules see it also between the lines of the tool."""
    expected = Expected(0, printed=("a.cpp",), counts={CLANG_FORMAT: (2, 1)})
    case = Case(
        run=lambda _: pytest.fail("nothing is started"),
        root=tmp_path,
        project=tmp_path,
        temporary=tmp_path,
        installed=set,
        dry=expected,
        real=expected,
        installs=set(),
        output=output,
        verbose=False,
        names=frozenset({"a.cpp", "b.cpp"}),
    )

    def check(paths: str) -> None:
        told = (
            "devflow4qt: clang-format 23.1.8: 2 files, 1 changed\n"
            "devflow4qt: formatted 1 of 2 files; 1 was formatted already\n"
        )
        texts = (paths, told) if output == "pipes" else (paths + told,) * 2
        _check_result(case, Result(0, *texts), expected, is_dry=False)

    check("a.cpp\n")
    for paths in ("", "a.cpp\nb.cpp\n", "a.cpp\na.cpp\n"):
        with pytest.raises(AssertionError):
            check(paths)


@pytest.mark.parametrize("row", cases())
@pytest.mark.usefixtures("home")
def test_the_rules_of_format(
    row: Row,
    tmp_path: Path,
    programs_home: Path,
    programs: Mapping[str, Program],
    tool_in_path: Path,
) -> None:
    states = {row[CXX], row[CMAKE]}
    if os.geteuid() == 0 and states & {"unreadable", "sealed"}:
        pytest.skip("root reads every file and writes into every folder")
    root = tmp_path / "row"
    model = Model(root, row)
    build(model, programs, tmp_path / "oracle")
    env = environment(model, programs_home, tmp_path / "data")

    def alone(file: File) -> bytes | None:
        copy = tmp_path / "oracle" / file.path.relative_to(model.work)
        old = copy.read_bytes()
        try:
            return formatter(programs, file.kind, copy)
        finally:
            copy.write_bytes(old)

    def installed() -> set[str]:
        there = tmp_path / "data" / COMMAND / "programs"
        return {one.name.rpartition("-")[0] for one in there.glob("*-*")}

    choice = choose(model)
    before = installed()
    real = expect(model, choice, {CLANG_FORMAT, GERSEMI}, alone)
    dry = expect(model, choice, before, alone)
    groups = {PROGRAM[file.kind] for file in choice.counted}
    words = model.arguments()
    case = Case(
        run=runner(tool_in_path / COMMAND, model, env, words),
        root=root,
        project=model.project,
        temporary=Path(env["TMPDIR"]),
        installed=installed,
        dry=dry,
        real=real,
        installs=groups - before,
        output=row["OUTPUT"],
        verbose=row["VERBOSE"] == "on",
        names=frozenset(
            shown(os.path.relpath(path, model.cwd()))
            for path in root.rglob("*")
            if not path.is_dir()
        ),
    )
    try:
        check_rules(case)
        assert not list(root.rglob("ran")), "a program of the project has run"
    finally:
        for file in model.files.values():
            if file.state == "sealed":
                file.path.parent.chmod(0o755)
            if file.state == "unreadable" and file.path.exists():
                file.path.chmod(0o644)

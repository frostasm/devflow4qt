"""The programs that the tool starts: their versions and their folders."""

import contextlib
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import sys
import sysconfig
import time
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Final, override

from devflow4qt.output import COMMAND, Output, Status, ToolError, shown, unreadable
from devflow4qt.process import Command, ask, run

CLANG_FORMAT: Final = "clang-format"
GERSEMI: Final = "gersemi"
CLANG_TIDY: Final = "clang-tidy"

# Where the package of a program has it, below the folder of its installation. The last
# place is that of the version of the tool. Older packages of Ninja have a script of
# Python there, so their place stands first. clang-format has had another one before
# version 10. gersemi has no program file: its script in `bin` does not find its
# packages. Its place is that of the module which Python runs.
_PLACES: Final = {
    "cmake": ("cmake/data/bin/cmake",),
    "ninja": ("ninja/data/bin/ninja", "bin/ninja"),
    CLANG_FORMAT: (
        "clang_format/bin/clang-format",
        "clang_format/data/bin/clang-format",
    ),
    CLANG_TIDY: ("clang_tidy/data/bin/clang-tidy",),
    GERSEMI: ("gersemi/__main__.py",),
}
# The packages that a program needs beside its own. Each has a version too.
_NEEDS: Final = {GERSEMI: ("pyyaml",)}  # to read its settings
# The first version of a program that the tool can work with. An older gersemi needs
# other packages too, whose versions nobody would fix. clang-tidy 15 is the first with
# `--verify-config`, which names the checks that it does not know.
_OLDEST: Final = {GERSEMI: "0.28.0", CLANG_TIDY: "15"}
_LOCK_FILE: Final = "uv.lock"  # also the origin of a version that it fixes
# The markers that compare all numbers of the version of Python. uv writes them also for
# one that a project has written with `python_version`.
_OF_ALL_NUMBERS: Final = ("python_full_version", "implementation_version")
_IGNORED: Final = ".gitignore"
_PYPROJECT: Final = "pyproject.toml"
_GROUP: Final = "dev"
# The name at the start of a requirement.
_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_UV_ADDRESS: Final = "https://docs.astral.sh/uv/getting-started/installation/"
_LEFT_OVER_AGE: Final = 24 * 60 * 60  # seconds
# Stands for a version in the path of a program when nobody knows it.
_UNKNOWN: Final = "VERSION"


@dataclass(frozen=True)
class Program:
    """A program that the tool starts.

    Attributes:
        name: Its name, which is that of its package.
        version: Its version; empty when a dry run cannot know it.
        path: The program itself, which a dry run may not have installed. For gersemi
            the module `gersemi/__main__.py`, which cannot be started alone; see
            `gersemi_command()`. It is never there when a dry run has no uv to ask for
            the version that the project fixes.
        origin: Who has named the version: `devflow4qt` or `uv.lock`.
    """

    name: str
    version: str
    path: Path
    origin: str


@dataclass(frozen=True)
class _Locked:
    """What a lock file says about a program: the requirements, with their markers."""

    lock: Path
    lines: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class _Installation(Command):
    """`uv pip install` into a temporary folder.

    Its line also does what the tool does itself before and after: it makes the folder
    of data and gives the temporary folder its final name. It writes no `.gitignore`,
    which only helps when somebody has this folder in a repository.
    """

    temporary: Path
    final: Path

    @override
    def text(self) -> str:
        data, temporary, final = (
            shlex.quote(str(path))
            for path in (self.final.parents[1], self.temporary, self.final)
        )
        return f"mkdir -p {data} && {super().text()} && mv -T {temporary} {final}"


def data_folder() -> Path:
    """Return the folder of data of the tool, which may not be there yet."""
    base = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not base.is_absolute():
        base = Path.home() / ".local/share"
    return base / COMMAND


def programs_folder() -> Path:
    """Return the folder of the installed programs, which may not be there yet."""
    return data_folder() / "programs"


def find_programs(
    names: Sequence[str], project: Path, output: Output
) -> dict[str, Program]:
    """Return programs of the tool, and install those that are not there.

    A version that the `uv.lock` of the project fixes for its group `dev` wins over
    that of the tool.

    Args:
        names: The programs that are needed, such as `cmake`.
        project: The folder of the project.
        output: Where the commands and notices go. A dry run installs nothing.

    Returns:
        Each program by its name.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: A setting of the project is wrong, uv is missing, or a program
            cannot be installed.
    """
    fixed = _locked_requirements(names, project, output)
    programs = {}
    for name in names:
        program = None
        if locked := fixed.get(name):
            program = _locked_program(name, locked, project, output)
            if program is None:
                output.notice(
                    f"no line of {shown(locked.lock)} for {name} is for this "
                    "computer; the version of the tool is used"
                )
        elif name in fixed:
            path = programs_folder() / f"{name}-{_UNKNOWN}" / _PLACES[name][-1]
            program = Program(name, "", path, _LOCK_FILE)
        programs[name] = program or _program_of_the_tool(name, project, output)
        output.detail(_described(programs[name]))
    return programs


def gersemi_command(
    program: Program, arguments: Sequence[str], folder: Path
) -> Command:
    """Return the command that starts gersemi with the Python of the tool.

    Args:
        program: That of `find_programs()`.
        arguments: Those of gersemi. It gets `--no-cache` besides, because it would take a
            file with the same size and time of change for the same file.
        folder: Where it starts. No file in it, such as a `yaml.py`, is taken for a module
            of Python.
    """
    # Those of the caller, such as PYTHONVERBOSE, would change what gersemi says.
    changes: dict[str, tuple[str, ...] | None] = {
        name: None for name in sorted(os.environ) if name.startswith("PYTHON")
    }
    changes["PYTHONPATH"] = (str(program.path.parents[1]),)
    return Command(
        (sys.executable, "-P", "-m", GERSEMI, "--no-cache", *arguments), folder, changes
    )


def _described(program: Program) -> str:
    if not program.version:
        return f"{program.name}, whose version is not known yet ({program.origin} fixes it)"
    place = ", not installed yet"
    if program.path.exists():
        place = f" at {shown(program.path)}"
    return f"{program.name} {program.version}{place} (the version of {program.origin})"


def versions_of_the_tool() -> dict[str, str]:
    """Return the versions that the tool installs when a project fixes none."""
    data = resources.files("devflow4qt").joinpath("data", "programs.json")
    versions: dict[str, str] = json.loads(data.read_text(encoding="utf-8"))
    return versions


def _program_of_the_tool(name: str, project: Path, output: Output) -> Program:
    versions = versions_of_the_tool()
    packages = (name, *_NEEDS.get(name, ()))
    program = _provide(
        name,
        versions[name],
        [f"{package}=={versions[package]}" for package in packages],
        origin=COMMAND,
        project=project,
        output=output,
    )
    assert program is not None  # noqa: S101 - its lines have no marker
    return program


def _locked_program(
    name: str, locked: _Locked, project: Path, output: Output
) -> Program | None:
    """Return the program of the lines of a lock; None when none is for this computer.

    Raises:
        ToolError: The lock fixes a version that the tool cannot work with.
    """
    packages = {_name_of(line) for line in locked.lines}
    if name not in packages:
        return None
    # A project can take a package out of its lock, which the program still needs.
    missing = [need for need in _NEEDS.get(name, ()) if need not in packages]
    requirements = [
        *locked.lines,
        *(f"{need}=={versions_of_the_tool()[need]}" for need in missing),
    ]
    # Only a single line without a marker tells the version; otherwise uv has to choose.
    own = "\n".join(line for line in locked.lines if _name_of(line) == name)
    pin = re.fullmatch(rf"{name}==([\w.+!-]+)", own)
    version = pin[1] if pin else ""
    _refuse_too_old(name, version, locked.lock)  # before anything is installed
    program = _provide(
        name, version, requirements, origin=_LOCK_FILE, project=project, output=output
    )
    if program is not None:
        _refuse_too_old(name, program.version, locked.lock)
    return program


def _refuse_too_old(name: str, version: str, lock: Path) -> None:
    """End the run for a fixed version that is too old; an unknown one passes."""
    oldest = _OLDEST.get(name)
    if oldest and version and _numbers(version) < _numbers(oldest):
        raise ToolError(
            f"{shown(lock)} fixes {name} {version}, and {COMMAND} needs {oldest} or "
            f"newer; name {name}>={oldest} in the group {_GROUP} of {_PYPROJECT}, and "
            "run uv lock",
            Status.WRONG,
        )


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(map(int, re.findall(r"\d+", version)))


def _provide(
    name: str,
    version: str,
    requirements: Sequence[str],
    *,
    origin: str,
    project: Path,
    output: Output,
) -> Program | None:
    """Return the program of the folder for these requirements, installed if needed.

    Args:
        name: The program.
        version: The version of the program; empty when uv has to choose.
        requirements: What uv is asked to install.
        origin: Who has named the requirements.
        project: The folder of the project.
        output: Where the command goes.

    Returns:
        The program, or None when no requirement is for this computer.
    """
    # The version of a program does not tell those of the packages that it needs.
    is_alone = version and len(requirements) == 1
    choice = version if is_alone else _digest(requirements)
    folder = programs_folder() / f"{name}-{choice}"
    try:
        there = folder.exists()
    except OSError as error:
        raise _cannot_make(folder, error) from error
    if not there:
        _install(name, folder, requirements, project, output)
        if output.dry_run:
            if not version:
                output.unknown(f"which version of {name} is for this computer")
            elif origin != COMMAND and len(_PLACES[name]) > 1:
                output.unknown(
                    f"where the package of {name} {version} has its program; "
                    "the commands name the place of newer packages"
                )
            return Program(name, version, folder / _PLACES[name][-1], origin)
    found = version or _installed_version(folder, name)
    if found is None:
        return None
    path = _program_in(folder, name)
    if path is None:
        problem = f"{shown(folder)} has no program {name}; remove this folder"
        if not output.dry_run:
            raise ToolError(f"{problem} and run the command again")
        output.notice(f"a real run would fail, because {problem}")
        path = folder / _PLACES[name][-1]
    return Program(name, found, path, origin)


def _install(
    name: str,
    folder: Path,
    requirements: Sequence[str],
    project: Path,
    output: Output,
) -> None:
    """Install requirements into a folder, which has its name only when complete."""
    uv = _find_uv()
    if uv is None:
        if not output.dry_run:
            raise _no_uv()
        _tell_no_uv(f"install {name}", output)
        uv = "uv"
    programs, data = folder.parents[:2]
    temporary = _temporary(folder)
    command = _Installation(
        (
            *(uv, "pip", "install", "--directory", str(data)),
            *("--python", sys.executable, "--only-binary", ":all:"),
            *("--link-mode", "copy", "--target", str(temporary), *requirements),
        ),
        project,
        temporary=temporary,
        final=folder,
    )
    if not output.dry_run:
        _remove_left_overs(programs)
        shutil.rmtree(temporary, ignore_errors=True)
        try:
            programs.mkdir(parents=True, exist_ok=True)
            # A CI can want the folder in the project; its files are not those of this one.
            with (
                contextlib.suppress(FileExistsError),
                (programs / _IGNORED).open("x", encoding="utf-8") as file,
            ):
                file.write("*\n")
        except OSError as error:
            raise _cannot_make(programs, error) from error
    wanted = " ".join(requirements)
    if run(command, output, what=f"installing {wanted} with uv") != 0:
        shutil.rmtree(temporary, ignore_errors=True)
        raise ToolError(
            f"uv could not install {wanted}; see its message above, "
            "and run the command again when the reason is gone"
        )
    if output.dry_run:
        return
    # Without a package, no requirement is for this computer: that is an answer too.
    if _installed_version(temporary, name) and not _program_in(temporary, name):
        shutil.rmtree(temporary)
        raise ToolError(
            f"the package {wanted} has no program {name} at the known places; "
            f"report this to {COMMAND}"
        )
    try:
        temporary.rename(folder)
    except OSError as error:
        if not folder.is_dir():
            raise _cannot_make(folder, error) from error
        shutil.rmtree(temporary)  # another run was faster


def _cannot_make(folder: Path, error: OSError) -> ToolError:
    return ToolError(
        f"cannot make {shown(folder)}: {error.strerror}; "
        "allow writing there or set XDG_DATA_HOME"
    )


def _temporary(folder: Path) -> Path:
    """Return where this process installs what is `folder` when it is complete."""
    return folder.with_name(f"{folder.name}.{os.getpid()}.tmp")


# The names that `_temporary()` makes, for any program and in any process: with a version,
# or with what `_digest()` returns.
_TEMPORARY_NAME: Final = re.compile(
    rf"(?:{'|'.join(_PLACES)})-(?:\d.*|[0-9a-f]{{16}})\.\d+\.tmp"
)


def _remove_left_overs(programs: Path) -> None:
    """Remove what interrupted installations have left, once it is old."""
    oldest = time.time() - _LEFT_OVER_AGE
    for folder in programs.glob("*.tmp"):
        if not _TEMPORARY_NAME.fullmatch(folder.name):
            continue  # not from the tool
        with contextlib.suppress(OSError):  # another run removes it too
            if folder.stat().st_mtime < oldest:
                shutil.rmtree(folder)


def _digest(requirements: Sequence[str]) -> str:
    """Name the choice that uv makes, which can differ on another computer.

    Of the version of Python only the first two numbers count, so that a runner with
    another patch release installs nothing anew; unless a marker compares all of them.
    """
    python = platform.python_version()
    if not any(marker in line for line in requirements for marker in _OF_ALL_NUMBERS):
        python = python.rpartition(".")[0]
    text = "\n".join([*requirements, python, sysconfig.get_platform()])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _installed_version(folder: Path, name: str) -> str | None:
    """Return the version of the package in a folder; None when it is not there."""
    for found in folder.glob("*.dist-info"):
        # The package can be spelled in another way, such as `clang_format`.
        package, _, version = found.name.removesuffix(".dist-info").rpartition("-")
        if _normalized(package) == name:
            return version
    return None


def _program_in(folder: Path, name: str) -> Path | None:
    paths = (folder / place for place in _PLACES[name])
    return next((path for path in paths if path.is_file()), None)


def _find_uv() -> str | None:
    """Return the path of the uv that has started the tool, or of that in PATH."""
    found = shutil.which(os.environ.get("UV") or "uv")
    return str(Path(found).absolute()) if found else None


def _tell_no_uv(task: str, output: Output) -> None:
    """Say in a dry run for what a real run needs uv, and where to get it."""
    output.notice(f"uv is not there, and a real run needs it to {task}: {_UV_ADDRESS}")


def _no_uv() -> ToolError:
    return ToolError(f"uv is not there; install it: {_UV_ADDRESS}", Status.MISSING)


def _locked_requirements(
    names: Sequence[str], project: Path, output: Output
) -> dict[str, _Locked | None]:
    """Return what `uv.lock` says about the programs that the group `dev` names.

    None stands for a program about which a dry run cannot ask uv.
    """
    pyproject = project / _PYPROJECT
    in_group = _names_in_group(_read_toml(pyproject))
    wanted = [name for name in names if name in in_group]
    if not wanted:
        return {}
    lock = _lock_file(project)
    if lock is None:
        output.notice(
            f"the versions of {' and '.join(wanted)} in the group {_GROUP} of "
            f"{shown(pyproject)} do not count without {_LOCK_FILE}; "
            "run uv lock to fix them"
        )
        return {}
    uv = _find_uv()
    if uv is None:
        if not output.dry_run:
            raise _no_uv()
        output.unknown(f"which versions {shown(lock)} fixes, because uv is not there")
        _tell_no_uv(f"read {shown(lock)}", output)
        return dict.fromkeys(wanted)
    lines = _export(uv, lock, project, output)
    packages = {name: (name, *_NEEDS.get(name, ())) for name in wanted}
    return {
        name: _Locked(
            lock, tuple(line for line in lines if _name_of(line) in packages[name])
        )
        for name in wanted
    }


def _export(uv: str, lock: Path, project: Path, output: Output) -> list[str]:
    """Ask uv for the fixed versions of the group `dev`; it installs nothing."""
    command = Command(
        (
            *(uv, "export", "--locked", "--only-group", _GROUP, "--no-emit-project"),
            *("--no-header", "--no-annotate", "--no-hashes"),
            *("--project", str(project)),
        ),
        project,
        # The variables of the caller that would leave the group out or refuse --locked.
        changes={
            "UV_FROZEN": None,
            "UV_NO_DEV": None,
            "UV_NO_GROUP": None,
            "UV_PYTHON_DOWNLOADS": ("never",),
        },
    )
    answer = ask(command)
    if answer.returncode != 0:
        output.failure(command.text(), answer.stderr)
        raise ToolError(
            f"{shown(lock)} does not give the versions of the group {_GROUP}; see the "
            f"message of uv above, and run uv lock in {shown(lock.parent)} "
            "when the file is out of date",
            Status.WRONG,
        )
    return answer.stdout.splitlines()


def _lock_file(project: Path) -> Path | None:
    """Return the lock of the project, or of the workspace that it is a member of."""
    if (project / _LOCK_FILE).is_file():
        return project / _LOCK_FILE
    for folder in project.parents:
        if _is_workspace_root(folder / _PYPROJECT):
            lock = folder / _LOCK_FILE
            return lock if lock.is_file() else None
    return None


def _is_workspace_root(pyproject: Path) -> bool:
    try:
        data = _read_toml(pyproject)
    except ToolError:
        return False  # not a file of this project
    match data:
        case {"tool": {"uv": {"workspace": _}}}:
            return True
    return False


def _read_toml(path: Path) -> dict[str, Any]:
    """Return the content of a TOML file, empty when there is none."""
    try:
        with path.open("rb") as file:
            return tomllib.load(file)
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise unreadable(error) from error
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ToolError(
            f"{shown(path)} is no valid TOML: {error}; correct it", Status.WRONG
        ) from error


def _names_in_group(pyproject: dict[str, Any]) -> set[str]:
    """Return the names of the packages in the group `dev` and those that it includes.

    What has another shape than a group is left to uv to complain about.
    """
    match pyproject:
        case {"dependency-groups": dict(table)}:
            groups = {_normalized(name): entries for name, entries in table.items()}
        case _:
            return set()
    names: set[str] = set()
    waiting, seen = [_GROUP], set()
    while waiting:
        group = waiting.pop()
        entries = groups.get(group)
        if group in seen or not isinstance(entries, list):
            continue
        seen.add(group)
        for entry in entries:
            match entry:
                case str():
                    names.add(_name_of(entry))
                case {"include-group": str(included)}:
                    waiting.append(_normalized(included))
    return names


def _name_of(requirement: str) -> str:
    """Return the package of a requirement; empty for a line without one."""
    found = _NAME.match(requirement.lstrip())
    return _normalized(found[0]) if found else ""


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()

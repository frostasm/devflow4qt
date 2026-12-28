"""Which files of a project a program looks at, and which settings count for them."""

import errno
import os
import shutil
import stat
import subprocess
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.cmake import CACHE
from devflow4qt.folder import GIT_OPTIONS, NOT_FOR_GIT, REPOSITORY, RESERVED
from devflow4qt.output import Output, Status, ToolError, shown
from devflow4qt.process import QUESTION_LIMIT, Command, ask_bytes, stop_if_asked
from devflow4qt.programs import programs_folder
from devflow4qt.qt import real_path


class Language(Enum):
    """What a source file is written in, as its name says it."""

    C = auto()
    CXX = auto()
    CMAKE = auto()


class Kind(Enum):
    """What the files of a run are for."""

    FORMAT = auto()
    CLANG_TIDY = auto()


class NoSettingsError(ToolError):
    """No file has settings for its program, or there is no file.

    Attributes:
        reason: Which of both it is, in a few words, without how to write settings.
    """

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message, Status.WRONG, reason=reason)


class NoRepositoryError(ToolError):
    """A project is in no git repository, so nobody can name its files."""

    def __init__(self, message: str) -> None:
        super().__init__(message, Status.WRONG)


class Group(NamedTuple):
    """Files of one language for which the same settings file counts.

    Attributes:
        settings: The absolute path of the settings file, by the name that was found: a
            link stays a link.
        language: The language of all the files.
        files: Their absolute paths, sorted, each once.
    """

    settings: Path
    language: Language
    files: tuple[Path, ...]


class LeftOut(NamedTuple):
    """Files and folders that are left out for the same reason.

    Attributes:
        reason: Reads well behind the names, such as "no .gersemirc for it".
        paths: Their absolute paths.
    """

    reason: str
    paths: tuple[Path, ...]


class Selection(NamedTuple):
    """What a program looks at, and what it does not.

    Attributes:
        groups: The files that count. No group is empty, and no two have the same settings
            and the same language.
        left_out: What the user has to hear about.
    """

    groups: tuple[Group, ...]
    left_out: tuple[LeftOut, ...] = ()


# The names of the files that count, as `docs/project-interface.md` lists them.
_CMAKE_LISTS: Final = "CMakeLists.txt"
# The sources that a compiler gets; clang-tidy sees headers only through these.
_COMPILED: Final = (".c", ".cc", ".cpp", ".cxx", ".C")
HEADERS: Final = (".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp", ".tpp")
MODULES: Final = (".ixx", ".cppm")
_LANGUAGES: Final = {
    **dict.fromkeys((*_COMPILED, *HEADERS, *MODULES), Language.CXX),
    ".c": Language.C,
    ".cmake": Language.CMAKE,
}
_AGAIN: Final = "try it again"
C_AND_CPP: Final = tuple(
    ending for ending, language in _LANGUAGES.items() if language is not Language.CMAKE
)
# The names that the settings of each formatter can have. In a folder the first one counts.
_CLANG_FORMAT_SETTINGS: Final = (".clang-format", "_clang-format")
_GERSEMI_SETTINGS: Final = (".gersemirc",)
_CLANG_TIDY_SETTINGS: Final = (".clang-tidy",)
_SETTINGS: Final[Mapping[Kind, Mapping[Language, tuple[str, ...]]]] = {
    Kind.FORMAT: {
        Language.C: _CLANG_FORMAT_SETTINGS,
        Language.CXX: _CLANG_FORMAT_SETTINGS,
        Language.CMAKE: _GERSEMI_SETTINGS,
    },
    Kind.CLANG_TIDY: dict.fromkeys((Language.C, Language.CXX), _CLANG_TIDY_SETTINGS),
}
# The folder of a project that holds the builds of the tool.
_BUILDS: Final = "build"
_READ_BY_CLANG_FORMAT: Final = (*_CLANG_FORMAT_SETTINGS, ".clang-format-ignore")
# All that a formatter reads in the folder of a file and in those above it.
_READ: Final = {
    Language.C: _READ_BY_CLANG_FORMAT,
    Language.CXX: _READ_BY_CLANG_FORMAT,
    Language.CMAKE: _GERSEMI_SETTINGS,
}

# Why something is left out. Each stands behind one name or behind several.
IS_MODULE: Final = "modules of C++ are not supported"  # by clang-tidy here
_OUTSIDE: Final = "outside of the project"
_FOREIGN: Final = "in another git repository, such as a submodule"
_LINK: Final = "links are not followed; name the file or the folder itself"
_NO_FILE: Final = "no regular file"
_OTHER_KIND: Final = "neither C, C++ nor CMake by the name"
_REMOVED: Final = "known to git, but not on the disk"
_EMPTY: Final = "it has no C, C++ or CMake file, or git ignores it; see .gitignore"
_GENERATED: Final = (
    f"not tracked by git, and below a folder with a {CACHE}; name the build folder in "
    ".gitignore, or add the files to git"
)

# In a warning of git about a file that says what to ignore: git then names all that this
# file would leave out.
_NOT_READ: Final = "unable to access '"
# The end of this warning for a link. Git never follows one in the work tree, so the files
# are not ignored for anybody.
_IS_LINK: Final = f": {os.strerror(errno.ELOOP)}"


class _Words(NamedTuple):
    """What the messages of a run say that depends on its kind.

    Attributes:
        empty: Why a folder without a file is left out.
        lacking: That no file has settings, in a few words.
        no_settings: The same with what helps, and with `{project}` for the folder.
    """

    empty: str
    lacking: str
    no_settings: str


class _Advice(NamedTuple):
    """What helps when git does not name the files. Not every run can take their names.

    Attributes:
        no_repository: What helps outside of a repository.
        no_git: What helps besides installing git.
        instead: What helps besides when git cannot give its answer.
    """

    no_repository: str = ""
    no_git: str = ""
    instead: str = ""


_NO_ADVICE: Final = _Advice()
_NAME_FILES: Final = _Advice(
    no_repository="; name the files to format",
    no_git=", or name the files to format",
    instead=", or name only files that are there",  # which needs no git
)

ABOVE: Final = "in its folder or above it in the repository"
_WORDS: Final = {
    Kind.FORMAT: _Words(
        empty=_EMPTY,
        lacking=(
            "no C or C++ file has a .clang-format, and no CMake file a .gersemirc, "
            f"{ABOVE}"
        ),
        no_settings=(
            "no file in {project} has settings for its formatter; put a .clang-format "
            "for C and C++, such as one with the line BasedOnStyle: LLVM, or a "
            ".gersemirc, which can be empty, for CMake into this folder"
        ),
    ),
    Kind.CLANG_TIDY: _Words(
        empty="it has no C or C++ source, or git ignores it; see .gitignore",
        lacking=f"no C or C++ source has a .clang-tidy {ABOVE}",
        no_settings=(
            "no C or C++ source in {project} has settings for clang-tidy; put a "
            ".clang-tidy, such as one with the line Checks: 'bugprone-*', into this "
            "folder"
        ),
    ),
}


def select(project: Path, names: Sequence[str] | None, output: Output) -> Selection:
    """Return the files of a run of `format`.

    Args:
        project: The folder of the project.
        names: The paths as the user has written them, from the current folder; None for
            the whole project. An empty list never comes here.
        output: Where the message of a git that fails goes.

    Raises:
        Stopped: A signal has asked the tool to stop.
        NoRepositoryError: The files of a folder count, and it is in no repository.
        NoSettingsError: No file of the whole project counts or has settings.
        ToolError: A path is wrong, or git gives no list.
    """
    return _select(project, names, Kind.FORMAT, _NAME_FILES, output)


def select_for(project: Path, kind: Kind, output: Output) -> Selection:
    """Return the files of the whole project that a kind of program looks at.

    For a run in which nobody can name a file, so no message advises to do it.

    Args:
        project: The folder of the project.
        kind: Which names and which settings count.
        output: Where the message of a git that fails goes.

    Raises:
        Stopped: A signal has asked the tool to stop.
        NoRepositoryError: The project is in no repository.
        NoSettingsError: No file counts or has settings.
        ToolError: Git is not there, or gives no list.
    """
    return _select(project, None, kind, _NO_ADVICE, output)


def has_settings_without_git(project: Path, kind: Kind) -> bool:
    """Whether a kind of program has settings for which git would have to name the files.

    They are looked for in the folder of the project, without its build folders and other
    repositories, and above it up to the root of the git work tree.

    Raises:
        Stopped: A signal has asked the tool to stop.
    """
    project = real_path(project)
    folders = _Folders(_repository_of(project) or project, project)
    wanted = set(_SETTINGS[kind].values())
    for folder, below, _ in os.walk(project):
        stop_if_asked()
        path = Path(folder)
        around = folders[path]
        is_build = path != project and _is_seen((path / CACHE).is_file)
        if around.is_foreign or around.is_of_the_tool or is_build:
            below.clear()
            continue
        if wanted & around.settings.keys():
            return True
        if REPOSITORY in below:
            below.remove(REPOSITORY)  # git keeps its data there
    return False


def files_of_the_project(project: Path, output: Output) -> frozenset[Path]:
    """Return all files of a project that git tracks or would add, as absolute paths.

    Whatever their names are, and also those that git names but the disk does not have.
    Nothing below the folder `build` of the project is among them.

    Raises:
        Stopped: A signal has asked the tool to stop.
        NoRepositoryError: The project is in no repository.
        ToolError: Git is not there, or gives no list.
    """
    project = real_path(project)
    builds, git = project / _BUILDS, git_of(project, output)
    found = git.tracked((project,)) | git.untracked((project,))
    return frozenset(path for path in found if builds not in path.parents)


def files_that_count(project: Path, output: Output) -> frozenset[Path]:
    """Return the files of a project in which a finding counts, as absolute paths.

    These are all that git tracks, and those that it would add, but for what a build has
    made: that is below a folder with a `CMakeCache.txt`, whatever its name is, or in one
    of the folders below `build` that the tool keeps for itself.

    Raises:
        Stopped: A signal has asked the tool to stop.
        NoRepositoryError: The project is in no repository.
        ToolError: Git is not there, or gives no list.
    """
    project = real_path(project)
    git = git_of(project, output)
    return would_add(git, project, project) | git.tracked((project,))


def would_add(git: "Git", project: Path, place: Path) -> frozenset[Path]:
    """Return what git does not track and does not ignore, but for the work of a build.

    What a build has made is said at `files_that_count()`. A link is named by its own
    path, and another repository by its folder.

    Args:
        git: The questions to git.
        project: The folder of the project, its links resolved.
        place: The folder in the repository in which it is looked for, such as `git.root`.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Git gives no list.
    """
    folders = _Folders(git.root, project)
    of_the_tool = {project / _BUILDS / name for name in RESERVED}
    return frozenset(
        path
        for path in git.untracked((place,))
        if not folders[path.parent].is_build and of_the_tool.isdisjoint(path.parents)
    )


def is_c_or_cpp(path: Path) -> bool:
    """Whether a file is one of C or C++ by its name, also a header."""
    return path.suffix in C_AND_CPP


def clang_tidy_settings_above(path: Path) -> Path | None:
    """Return the settings of clang-tidy nearest to a file that is in no group.

    That is a header: the sources with their settings are in the groups of `select_for()`.

    Args:
        path: The absolute path of the file, its links resolved.

    Returns:
        The settings file; None when there is none up to the root of the work tree.
    """
    for folder in path.parents:
        if settings := _settings_in(folder).get(_CLANG_TIDY_SETTINGS):
            return settings
        if _has_repository(folder):
            break
    return None


def _select(
    project: Path,
    names: Sequence[str] | None,
    kind: Kind,
    advice: _Advice,
    output: Output,
) -> Selection:
    """Do what `select()` does, for the files of a kind of program."""
    project = real_path(project)
    run = _Run(project, kind, advice, output)
    run.take_folders((project,) if names is None else run.take_names(names))
    if names is None and not run.files:
        message = f"no file in {shown(project)} counts: {'; '.join(run.left_out)}"
        raise NoSettingsError(message, message)
    groups = run.groups()
    if names is None and not groups:
        words = _WORDS[kind]
        message = words.no_settings.format(project=shown(project))
        raise NoSettingsError(message, words.lacking)
    left_out = (
        LeftOut(why, tuple(sorted(paths))) for why, paths in run.left_out.items()
    )
    return Selection(groups, tuple(left_out))


def settings_around(groups: Iterable[Group]) -> dict[Path, bytes | str]:
    """Read all settings that can count for some files, to see later whether they change.

    They are looked for up to the root of the disk, because those of clang-format can
    inherit from there. What `definitions` of a `.gersemirc` names is not among them.

    Returns:
        The content of each place where a settings file can stand. When none is there that
        can be read, what the system says instead.
    """
    return {
        folder / name: _content(folder / name)
        for group in groups
        for folder in _with_parents({file.parent for file in group.files})
        for name in _READ[group.language]
    }


def _content(path: Path) -> bytes | str:
    try:
        # Only a file: reading a pipe with this name could wait for ever.
        return path.read_bytes() if path.is_file() else os.strerror(errno.ENOENT)
    except OSError as error:
        return str(error.strerror)


def _language(path: Path, kind: Kind) -> Language | None:
    """Return the language of a file by its name; None when it does not count."""
    if kind is Kind.CLANG_TIDY:
        return _LANGUAGES[path.suffix] if path.suffix in _COMPILED else None
    if path.name == _CMAKE_LISTS:
        return Language.CMAKE
    return _LANGUAGES.get(path.suffix)


def _is_file(path: Path) -> bool:
    """Whether a name of git is that of a regular file; it also names links and folders."""
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except PermissionError:
        return True  # reading it will tell why it cannot be formatted
    except OSError:
        return False  # removed, or not checked out


def _with_parents(paths: Iterable[Path]) -> set[Path]:
    return {above for path in paths for above in (path, *path.parents)}


class _Folder(NamedTuple):
    """What holds for the files of a folder, because of it or of one above it.

    Attributes:
        is_outside: It is not in the project.
        is_link: It is reached through a link below the root.
        is_foreign: It is in another repository than the root.
        is_build: CMake has configured a build in it or above it.
        is_of_the_tool: It is that of the installed programs of the tool, or below it.
        settings: The nearest settings file of a program, by the names of such files.
    """

    is_outside: bool
    is_link: bool
    is_foreign: bool
    is_build: bool
    is_of_the_tool: bool
    settings: Mapping[tuple[str, ...], Path]


_ABOVE_THE_ROOT: Final = _Folder(
    is_outside=True,
    is_link=False,
    is_foreign=False,
    is_build=False,
    is_of_the_tool=False,
    settings={},
)


class _Folders(dict[Path, _Folder]):
    """The folders of a work tree. Each is looked at once, when it is asked for."""

    def __init__(self, root: Path, project: Path) -> None:
        super().__init__()
        self._root = root
        self._project = project
        self._programs = real_path(programs_folder())

    def __missing__(self, folder: Path) -> _Folder:
        """Look at a folder of the work tree, and before at those above it.

        A path that is not there can have more folders than Python has levels of calls.
        """
        waiting = [folder]
        for above in folder.parents:
            if waiting[-1] == self._root or above in self:
                break
            waiting.append(above)
        for each in reversed(waiting):
            self[each] = self._look_at(each)
        return self[folder]

    def _look_at(self, folder: Path) -> _Folder:
        found = self.get(folder.parent, _ABOVE_THE_ROOT)
        is_inner = folder != self._root
        if folder == self._project:
            found = found._replace(is_outside=False)
        return found._replace(
            is_link=found.is_link or _is_seen(folder.is_symlink),
            is_foreign=found.is_foreign or (is_inner and _has_repository(folder)),
            is_build=found.is_build or _is_seen((folder / CACHE).is_file),
            is_of_the_tool=found.is_of_the_tool or folder == self._programs,
            settings={**found.settings, **_settings_in(folder)},
        )


def _has_repository(folder: Path) -> bool:
    """Whether a folder has `.git`, also as a link to a closed place or to nothing.

    For a folder that nobody may enter the answer is no: reading a file in it fails.
    """
    return os.path.lexists(folder / REPOSITORY)


def _is_seen(question: Callable[[], bool]) -> bool:
    """Ask a path something. Where nobody can look, reading a file will fail and say so."""
    try:
        return question()
    except OSError:
        return False


def _settings_in(folder: Path) -> dict[tuple[str, ...], Path]:
    """Return the settings file of each program that stands in a folder itself."""
    return {
        names: folder / name
        for names in (_CLANG_FORMAT_SETTINGS, _GERSEMI_SETTINGS, _CLANG_TIDY_SETTINGS)
        for name in reversed(names)
        if _is_settings(folder / name)
    }


def _is_settings(path: Path) -> bool:
    """Whether a name is that of a file; a link to a closed place counts too."""
    try:
        return stat.S_ISREG(path.stat().st_mode)
    except PermissionError:
        return _is_seen(path.is_symlink)  # its formatter will say what is wrong
    except OSError:
        return False


class _Run:
    """What a run has found so far.

    Attributes:
        files: The files that count, each with its language.
        left_out: The paths that the user has to hear about, by the reason.
    """

    def __init__(
        self, project: Path, kind: Kind, advice: _Advice, output: Output
    ) -> None:
        """Look for the repository of a project, in whose path is no link."""
        repository = _repository_of(project)
        self._project = project
        self._kind = kind
        self._advice = advice
        self._root = repository or project
        self._git = (
            Git(repository, project, output, _find_git(), advice.instead)
            if repository
            else None
        )
        self._folders = _Folders(self._root, project)
        self._holders = {project, *project.parents}
        self.files: dict[Path, Language] = {}
        self.left_out: defaultdict[str, set[Path]] = defaultdict(set)

    def take_names(self, names: Iterable[str]) -> set[Path]:
        """Take the files that the user has named, and return the named folders."""
        folders, missing = set(), {}
        for name in names:
            stop_if_asked()
            path, mode = self._find(name)
            language = _language(path, self._kind)
            if mode is None:
                missing[path] = name
            elif reason := self._why_not(path, mode):
                self.left_out[reason].add(path)
            elif stat.S_ISDIR(mode):
                folders.add(path)
            elif language is None:
                self.left_out[_OTHER_KIND].add(path)
            else:
                self.files[path] = language
        if missing:
            self._take_removed(missing)
        return folders

    def _find(self, name: str) -> tuple[Path, int | None]:
        """Return where a path of the user leads, and the mode of what is there.

        A link at the end is not followed, unless a slash behind it asks for it. The mode
        is None when nothing is there, as the system sees it: in `none/../a.cpp` the file
        can be there, but the folder is not.
        """
        if not name:
            raise ToolError(
                "a PATH is empty; leave it out, or give the variable behind it a value",
                Status.WRONG,
            )
        try:
            mode = os.lstat(name).st_mode
        except (FileNotFoundError, NotADirectoryError):
            mode = None
        except OSError as error:
            raise ToolError(
                f"cannot look at {shown(name)}: {error.strerror}; correct the path, or "
                "allow reading its folder",
                Status.WRONG,
            ) from error
        folder, last = os.path.split(name)
        if last in ("", os.curdir, os.pardir):
            path = real_path(name)
        else:
            path = real_path(folder) / last
            is_link = mode is not None and stat.S_ISLNK(mode)
            if is_link and not path.is_relative_to(self._project):
                target = real_path(name)
                if target in self._holders:  # as `"$PWD"` in a folder behind a link
                    path, mode = target, target.stat().st_mode
        if not path.is_relative_to(self._root):
            raise ToolError(
                f"{shown(name)} is outside of the project {shown(self._project)}: it is "
                f"{shown(path)}; name files of the project, or choose another one with "
                "--project",
                Status.WRONG,
            )
        # In a folder that holds the project, only the files of the project count.
        return self._project if path in self._holders else path, mode

    def _why_not(self, path: Path, mode: int) -> str | None:
        """Return why something that is there cannot count, whatever its name is."""
        is_folder = stat.S_ISDIR(mode)
        around = self._folders[path if is_folder else path.parent]
        reasons = (
            (_OUTSIDE, around.is_outside),
            (_FOREIGN, around.is_foreign),
            (_LINK, stat.S_ISLNK(mode)),
            (_NO_FILE, not is_folder and not stat.S_ISREG(mode)),
        )
        return next((reason for reason, applies in reasons if applies), None)

    def _take_removed(self, missing: Mapping[Path, str]) -> None:
        """Leave out the missing paths that git knows, and refuse any other one."""
        questions = [
            path
            for path in missing
            if not os.path.lexists(path) and not self._folders[path.parent].is_foreign
        ]
        known = set[Path]()
        if questions and self._git and self._git.program:
            known = self._git.known(questions)
        for path, name in missing.items():
            if path not in known:
                raise ToolError(
                    f"{shown(name)} does not exist, and git does not show that it was "
                    "removed; correct the path, or leave it out",
                    Status.WRONG,
                )
        self.left_out[_REMOVED].update(missing)

    def take_folders(self, folders: Collection[Path]) -> None:
        """Take the files below folders that git tracks or would add."""
        if not folders:
            return
        if self._git is None:
            raise _no_repository(self._project, self._advice.no_repository)
        if not self._git.program:
            raise _no_git(self._advice.no_git)
        tracked = self._git.tracked(folders)
        wanted = tracked | self.files.keys()  # not only something that a build has made
        not_empty = set[Path]()
        for path in tracked | self._git.untracked(folders):
            stop_if_asked()
            language, around = _language(path, self._kind), self._folders[path.parent]
            if language is None or around.is_link or around.is_of_the_tool:
                continue
            if not _is_file(path):
                continue
            not_empty.add(path.parent)
            if around.is_foreign:
                self.left_out[_FOREIGN].add(path)
            elif around.is_build and path not in wanted:
                self.left_out[_GENERATED].add(path)
            else:
                self.files[path] = language
        if empty := set(folders) - _with_parents(not_empty):
            self.left_out[_WORDS[self._kind].empty].update(empty)

    def groups(self) -> tuple[Group, ...]:
        """Return the files with settings, and leave out the others."""
        found = defaultdict[tuple[Path, Language], list[Path]](list)
        for path, language in sorted(self.files.items()):
            names = _SETTINGS[self._kind][language]
            settings = self._folders[path.parent].settings.get(names)
            if settings is None:
                kind = "CMake" if language is Language.CMAKE else "C and C++"
                self.left_out[
                    f"no {' or '.join(names)} for {kind} in the folder or above it, up "
                    f"to {shown(self._root)}"
                ].add(path)
            else:
                found[settings, language].append(path)
        return tuple(Group(*key, tuple(paths)) for key, paths in found.items())


def _repository_of(folder: Path) -> Path | None:
    """Return the root of the git work tree around a folder; None when there is none."""
    return next(filter(_has_repository, (folder, *folder.parents)), None)


def _no_repository(project: Path, helps: str) -> NoRepositoryError:
    """Return the end of a run that needs the files of a project outside of git."""
    return NoRepositoryError(
        f"{shown(project)} is in no git repository, and only git tells which files of a "
        f"folder count{helps}"
    )


def _no_git(helps: str) -> ToolError:
    """Return the end of a run that needs git on a computer without it."""
    return ToolError(
        "git is not there, and only git tells which files of a folder count; install "
        f"git{helps}",
        Status.MISSING,
    )


def git_of(project: Path, output: Output) -> "Git":
    """Return git for the questions about the repository of a project.

    Args:
        project: The folder of the project.
        output: Where messages of git go.

    Raises:
        NoRepositoryError: The project is in no repository.
        ToolError: Git is not there.
    """
    project = real_path(project)
    root = _repository_of(project)
    if root is None:
        raise _no_repository(project, "")
    program = _find_git()
    if program is None:
        raise _no_git("")
    return Git(root, project, output, program)


def _find_git() -> str | None:
    """Return the path of git; it starts in another folder than the tool."""
    found = shutil.which("git")
    return str(Path(found).absolute()) if found else None


@dataclass(frozen=True)
class Git:
    """The questions to git about the repository of a project.

    Its names are bytes of any kind, and are never taken for patterns. All questions for
    names get at least one path: without one, git would tell about the whole project. None
    of them waits for a lock of the repository, or writes down there what git has seen.

    Attributes:
        root: The top of the work tree, its links resolved.
        project: The folder of the project, in which git starts.
        output: Where messages of git go.
        program: The path of git; None when it is not there, and then nothing can be asked.
        instead: What a message says besides that helps without an answer of git.
    """

    root: Path
    project: Path
    output: Output
    program: str | None
    instead: str = ""

    def read(
        self,
        *question: str,
        variables: Mapping[str, str | None] = {},
        limit: float = QUESTION_LIMIT,
        helps: str = _AGAIN,
    ) -> bytes:
        """Return an answer as it is, and pass on what git says besides.

        Args:
            question: The command of git and its arguments. Options of git itself can stand
                before the command.
            variables: The variables that git gets besides; None removes one.
            limit: How many seconds git has.
            helps: What a message says when they are over.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: Git has failed, below its message, or its time is over.
        """
        command = self._command(*question, variables=variables)
        return self._checked(command, self._ask(command, limit, helps))

    def find(self, *question: str) -> bytes | None:
        """Return an answer as `read()` does; None when git ends with 1, which says no."""
        command = self._command(*question)
        answer = self._ask(command)
        return None if answer.returncode == 1 else self._checked(command, answer)

    def commit(self, name: str) -> str | None:
        """Return the full name of the commit to which a name leads; None without one."""
        question = ("rev-parse", "--verify", "--quiet", "--end-of-options")
        answer = self.find(*question, f"{name}^{{commit}}")
        return None if answer is None else os.fsdecode(answer).strip()

    def tracked(self, paths: Iterable[Path]) -> set[Path]:
        """Return the names in the index that are one of the paths or below it."""
        return self._list("ls-files", "-z", "--cached", paths=paths)

    def untracked(self, paths: Iterable[Path]) -> set[Path]:
        """Return the same for what git does not track and does not ignore."""
        question = ("ls-files", "-z", "--others", "--exclude-standard")
        return self._list(*question, paths=paths)

    def known(self, paths: Sequence[Path]) -> set[Path]:
        """Return the paths that the index or the last commit has, and some more."""
        known = _with_parents(self.tracked(paths))
        if rest := [path for path in paths if path not in known]:
            command = self._command("ls-tree", "-z", "--name-only", "HEAD", paths=rest)
            answer = self._ask(command)
            if answer.returncode == 0 or self._has_commit():
                known |= _with_parents(self._names(command, answer))
        return known

    def _has_commit(self) -> bool:
        head = self._command("rev-parse", "--verify", "--quiet", "HEAD")
        return self._ask(head).returncode != 1

    def _list(self, *question: str, paths: Iterable[Path]) -> set[Path]:
        command = self._command(*question, paths=paths)
        return self._names(command, self._ask(command))

    def _command(
        self,
        *question: str,
        paths: Iterable[Path] = (),
        variables: Mapping[str, str | None] = {},
    ) -> Command:
        names = [os.path.relpath(path, self.project) for path in paths]
        assert self.program is not None  # noqa: S101 - see `program`
        start = (self.program, *GIT_OPTIONS, "--no-optional-locks")
        changes = {
            name: None if value is None else (value,)
            for name, value in variables.items()
        }
        return Command(
            (*start, *question, *(("--", *names) if names else ())),
            self.project,
            # Its warnings are read, so nobody may have translated them.
            {**dict.fromkeys(NOT_FOR_GIT), "LC_ALL": ("C",), **changes},
        )

    def _ask(
        self, command: Command, limit: float = QUESTION_LIMIT, helps: str = _AGAIN
    ) -> subprocess.CompletedProcess[bytes]:
        return ask_bytes(command, limit=limit, helps=f"{helps}{self.instead}")

    def _names(
        self, command: Command, answer: subprocess.CompletedProcess[bytes]
    ) -> set[Path]:
        """Return the names in an answer, and pass on what git says besides."""
        return {
            Path(os.path.normpath(self.project / os.fsdecode(name)))
            for name in self._checked(command, answer).split(b"\0")
            if name
        }

    def _checked(
        self, command: Command, answer: subprocess.CompletedProcess[bytes]
    ) -> bytes:
        """Return the output of an answer, and pass on what git says besides.

        Raises:
            ToolError: Git has failed, below its message, or it names files that it would
                ignore if it could read what says so.
        """
        errors = os.fsdecode(answer.stderr)
        if answer.returncode != 0:
            self.output.failure(command.text(), errors)
            raise ToolError(
                f"git cannot read the repository of {shown(self.project)}; see its "
                f"message above{self.instead}"
            )
        for line in errors.splitlines():
            if _NOT_READ in line and not line.endswith(_IS_LINK):
                raise ToolError(
                    f"git cannot read what it has to ignore: {shown(line)}; correct this"
                    f"{self.instead}"
                )
            self.output.notice(f"git says: {shown(line)}")
        return answer.stdout

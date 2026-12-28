"""The build folders of `check` and of the hook: whose they are, emptying, and their lock.

This empties folders of a user. What protects the files of somebody else is the order:

1. `held()` locks the place of the folders, such as `build/check`, so that no other run
   works in it.
2. `Held.look()` opens each folder, follows no link, and changes nothing. It refuses one
   that holds something, unless the record in this open folder proves that such a run of
   this project has made it, and git, the mounts and the run itself leave it free.
3. `Held.empty()` removes only what is in the open folders with this proof, by their
   numbers and not by their paths, and the proof last. A run that is killed leaves it.
4. `Held.begin()` makes sure that a path still leads to the folder that was emptied.

The hook uses a folder again. `Held.keep()` stands between 2 and 3 then, and takes only one
with the proof of 2; `empty()` leaves it as it is. After 4:

5. `Held.remove_in()` removes entries of this open folder, and only when its path still
   leads to it. It looks at the path once more afterwards, because removing can take long,
   and what comes next writes the record by this path.
6. `Held.empty_again()` begins with 2 once more, because the programs of a build have worked
   in the folder since then.

A mark in a folder says whether it is worth keeping: `Held.finish()` writes it, and
`Held.finished()` reads it. It is the first that goes, so a run that is killed leaves none.
"""

import os
import re
import shlex
import shutil
import stat
from collections.abc import Generator, Iterable, Mapping, Sequence
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.folder import (
    BUILDS,
    check_usable,
    leads_into,
    lock_folder,
    questions_for_git,
)
from devflow4qt.output import Output, Status, ToolError, shown, unreadable
from devflow4qt.process import ask, stop_if_asked
from devflow4qt.programs import programs_folder
from devflow4qt.qt import real_path
from devflow4qt.record import RECORD, Record, is_leftover, read_record_in

PLACE: Final = Path(BUILDS, "check")  # from the folder of a project
# The mark in a folder whose run has configured it completely, for one that keeps it.
FINISHED: Final = "devflow4qt-finished.txt"
_NO_LINK: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_NEW_FILE: Final = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
# What goes first and last when a folder is emptied: the mark that it can be kept, and the
# proof whose it is.
_ORDER: Final = {FINISHED: -1, RECORD: 1}
# Where Linux names the mounted folders, one in a line. The fifth word is the folder, in
# which a space and a line break are written as octal numbers.
_MOUNTS: Final = Path("/proc/self/mountinfo")
_MOUNT_WORD: Final = 4
_OCTAL: Final = re.compile(rb"\\([0-3][0-7]{2})")
# What `find -path` takes for a part of a pattern.
_PATTERN: Final = re.compile(r"[\\*?\[]")
_LOOK: Final = "look into it, and move it away or remove it"


class Words(NamedTuple):
    """What works in the folders, as the messages name it.

    Attributes:
        one: A run of it, such as "a check", which has made a folder or is running.
        killed: Such a run that was killed.
        last: The last one.
    """

    one: str
    killed: str
    last: str


CHECK: Final = Words("a check", "one that was killed", "the last check")
HOOK: Final = Words("the hook", "a run that was killed", "the last run of the hook")


class _Folder(NamedTuple):
    """A build folder as `Held` has found or made it.

    Attributes:
        path: Its absolute path.
        number: That of the open folder; None when it is not there.
        is_ours: Whether something is in it, and all of it may be removed.
        is_kept: Whether what is in it stays for this run.
    """

    path: Path
    number: int | None = None
    is_ours: bool = False
    is_kept: bool = False


@contextmanager
def held(
    project: Path, output: Output, *, place: Path = PLACE, words: Words = CHECK
) -> Generator["Held"]:
    """Keep every other run that builds in the same place out of a project.

    When the place is not there yet, this begins with `Held.empty()`. The lock lasts until
    every program that has got it has ended too.

    Args:
        project: The folder of the project.
        output: Where commands and notices go. A dry run takes no lock and changes nothing.
        place: The folder that holds the build folders, from the folder of the project.
        words: What works there, for the messages.

    Yields:
        The folders of the run, which stay open until the end of the block.

    Raises:
        ToolError: Another run is working there, or the place is a link or cannot be used.
    """
    with ExitStack() as files:
        yield Held(project, output, files, place, words)


class Held:
    """The place of a project with the build folders of a run; only `held()` makes one.

    Attributes:
        lock: The number of the open folder with its lock, for all that the run starts; None
            before the folder is there, on a file system without locks, and in a dry run.
    """

    def __init__(
        self,
        project: Path,
        output: Output,
        files: ExitStack,
        place: Path,
        words: Words,
    ) -> None:
        self.lock: int | None = None
        self._project = project
        self._output = output
        self._files = files  # closes the open folders
        self._place = place
        self._words = words
        self._path = project / place
        self._number: int | None = None  # that of the open place
        self._folders: Mapping[str, _Folder] = {}
        self._needed: Sequence[Path] = ()
        self._has_title = False  # above the lines that empty the folders
        with _using(self._path):
            if self._path.exists(follow_symlinks=False):
                self._number = self._open_place()
            else:
                check_usable(self._path)

    def look(self, names: Sequence[str], needed: Iterable[Path]) -> None:
        """Look whether the folders of some builds may be emptied, and change nothing.

        Args:
            names: The names of the folders in the place.
            needed: What the run needs, as `needed_paths()` names it for each build.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: One of them may not be emptied, or nobody knows it. Then `empty()`
                changes none.
        """
        self._folders = {}
        self._needed = [*needed, self._project, programs_folder()]
        self._folders = {name: self._look_at(name) for name in names}

    def finished(self, name: str) -> str | None:
        """Return the text of the mark in a folder that a run has configured completely.

        Args:
            name: One of the names for `look()`.

        Returns:
            What `finish()` has got; None without a mark, and when a link or something else
            that is no file has its name, or when it is empty: then a run was killed as it
            wrote the mark.

        Raises:
            ToolError: The mark cannot be read.
        """
        folder = self._folders[name]
        if folder.number is None:
            return None
        try:
            status = os.stat(FINISHED, dir_fd=folder.number, follow_symlinks=False)
            if not stat.S_ISREG(status.st_mode):
                return None
            number = os.open(
                FINISHED, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder.number
            )
            with os.fdopen(number, "rb") as file:
                return file.read().decode(errors="surrogateescape") or None
        except FileNotFoundError:
            return None
        except OSError as error:
            error.filename = folder.path / FINISHED
            raise unreadable(error) from error

    def keep(self, name: str) -> None:
        """Let `empty()` leave a folder as it is, and `begin()` accept what is in it.

        Args:
            name: One of the names for `look()`; something has to be in this folder.
        """
        folder = self._folders[name]
        assert folder.is_ours  # noqa: S101 - nothing says whose an empty one is
        self._folders = {**self._folders, name: folder._replace(is_kept=True)}

    def empty(self) -> None:
        """Empty the folders that `look()` has seen, and make those that are not there.

        One for which there was a `keep()` stays as it is. Each command that does the same is
        printed. A dry run only prints them.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: Another run is working there, something else has changed a folder
                meanwhile, or something cannot be made or removed.
        """
        if self._output.dry_run:
            for folder in self._folders.values():
                self._print_line(folder)
            return
        if self._number is None:
            with _using(self._path, Status.FAILED):
                self._path.mkdir(parents=True, exist_ok=True)
                self._number = self._open_place()
        self._folders = {
            name: self._emptied(name, folder, self._number)
            for name, folder in self._folders.items()
        }

    def empty_again(self, name: str) -> None:
        """Empty a folder that was kept, after a build in it has failed.

        First it is looked at once more, as `look()` does it. Afterwards it is like one that
        was not kept. In a dry run no build fails, so then this does nothing.

        Args:
            name: The name for `keep()`.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: The folder may not be emptied any more, something else has changed
                it, or something cannot be removed.
        """
        if self._output.dry_run:
            return
        self._still_open(name)
        folder, place = self._look_at(name), _still_open(self._path, self._number)
        self._folders = {**self._folders, name: self._emptied(name, folder, place)}

    def remove_in(self, name: str, *entries: str) -> None:
        """Remove files, links and folders of a folder that is kept, as far as they are there.

        One command that does the same is printed; a dry run only prints it. In a folder that
        is not kept nothing happens: `empty()` has emptied it, or will do so.

        Args:
            name: The name for `keep()`.
            entries: The names in this folder, in the order in which they go. A path with
                more than a name is none, so nothing outside of the folder is reached.

        Raises:
            Stopped: A signal has asked the tool to stop.
            ToolError: Something else has changed the folder, also while the entries were
                removed, or an entry cannot be removed.
        """
        folder = self._folders[name]
        if not folder.is_kept:
            return
        with _using(folder.path, Status.FAILED):
            number = self._still_open(name)
            there = {entry.name: entry for entry in _all_in(number)}
        found = [there[entry] for entry in entries if entry in there]
        if not found:
            return
        paths = [str(folder.path / entry.name) for entry in found]
        self._output.command(shlex.join(["rm", "-rf", *paths]))
        if not self._output.dry_run:
            for entry in found:
                _remove(entry, number, folder.path / entry.name)
            self._still_open(name)

    def finish(self, name: str, text: str) -> None:
        """Mark a folder as configured completely, for a later run that can keep it.

        A dry run writes nothing.

        Args:
            name: One of the names for `look()`, after `begin()`.
            text: What `finished()` returns then; not empty.

        Raises:
            ToolError: Something else has changed the folder, or the mark cannot be written.
        """
        if self._output.dry_run:
            return
        number = self._still_open(name)
        try:
            with suppress(FileNotFoundError):
                os.unlink(FINISHED, dir_fd=number)
            mark = os.open(FINISHED, _NEW_FILE, 0o666, dir_fd=number)
            with os.fdopen(mark, "wb") as file:
                file.write(text.encode(errors="surrogateescape"))
        except OSError as error:
            raise ToolError(
                f"cannot write {shown(self._folders[name].path / FINISHED)}: "
                f"{error.strerror}; allow writing into its folder and keep space free on "
                "its disk"
            ) from error

    def begin(self, name: str) -> None:
        """Make sure that a build begins in the folder that was emptied or kept for it.

        The programs of a build use the path of the folder. A dry run has nothing to look at.

        Args:
            name: One of the names for `look()`.

        Raises:
            ToolError: The path leads to another folder by now, or something has come into
                one that was emptied.
        """
        if self._output.dry_run:
            return
        folder, number = self._folders[name], self._still_open(name)
        if not folder.is_kept and (entries := _entries(number)):
            raise ToolError(
                f"{shown(folder.path / entries[0].name)} has come into the build folder after "
                "the tool has emptied it; move it to another place, and run the command "
                "again"
            )

    def _still_open(self, name: str) -> int:
        """Return the number of an open folder when its path still leads to it."""
        _still_open(self._path, self._number)
        folder = self._folders[name]
        return _still_open(folder.path, folder.number)

    def _open_place(self) -> int:
        """Open the place, which has to be there, and lock it; a dry run only opens it."""
        number = os.open(self._path, _NO_LINK)
        self._files.callback(os.close, number)
        in_use = (
            f"{self._words.one} is running in {shown(self._project)}; wait until it has "
            f"ended, and after {self._words.killed} until its last program has"
        )
        another = f"lead {BUILDS} to another disk with a link"
        if not self._output.dry_run and lock_folder(
            number, self._path, self._output, in_use, another
        ):
            self.lock = number
        return number

    def _open_in(self, place: int, name: str) -> int:
        """Open a folder in the open place."""
        number = os.open(name, _NO_LINK, dir_fd=place)
        self._files.callback(os.close, number)
        return number

    def _look_at(self, name: str) -> _Folder:
        """Do what `look()` does for one folder."""
        path = self._path / name
        if self._number is None:
            return _Folder(path)
        with _using(path):
            try:
                number = self._open_in(self._number, name)
            except FileNotFoundError:
                return _Folder(path)
            is_empty = not _entries(number)
        _check_mounts(path, is_empty=is_empty)
        if is_empty:
            return _Folder(path, number)
        self._check_record(name, path, number)
        self._check_needed(path)
        _check_git(path, self._output)
        return _Folder(path, number, is_ours=True)

    def _check_record(self, name: str, path: Path, number: int) -> None:
        """Refuse a folder whose record does not prove that such a run has made it here."""
        record = read_record_in(number, path)
        if record is None or record.folder is None:
            raise ToolError(
                f"{shown(path)} is not empty, and no {RECORD} in it says that "
                f"{self._words.one} has made it; {_LOOK}",
                Status.WRONG,
            )
        if not self._is_proof(record, record.folder, name, path, number):
            raise ToolError(
                f"{shown(path)} is not empty, and its {RECORD} is not that of "
                f"{self._words.one} of this project: it names {shown(record.folder)} of the project "
                f"{shown(record.project)}; {_LOOK}",
                Status.WRONG,
            )

    def _is_proof(
        self, record: Record, made: Path, name: str, path: Path, number: int
    ) -> bool:
        """Whether such a run of this project has written a record into this folder.

        Args:
            record: The record that is in the folder.
            made: The folder that it names.
            name: The name of the folder in the place.
            path: The path of the folder.
            number: The number of the open folder.
        """
        if made != record.project / self._place / name:
            return False  # such as a copy of another build
        if _is_same(made, os.fstat(number)):
            return _is_same(record.project, self._project.stat())
        # The project had another path, as in a container or before it was renamed. Behind
        # a link the folder could be that of another project.
        return real_path(path).is_relative_to(real_path(self._project))

    def _check_needed(self, path: Path) -> None:
        """Refuse a folder with something in it that this run needs."""
        place = real_path(path)
        if Path.cwd().is_relative_to(place):
            raise _kept(
                path,
                "the current folder is in it",
                f"change into another one, such as {shown(self._project)}",
            )
        for way in self._needed:
            if leads_into(way, place):
                raise _kept(
                    path,
                    f"this run needs {shown(way)}, which is in it",
                    "move that to another place",
                )

    def _emptied(self, name: str, folder: _Folder, place: int) -> _Folder:
        """Do what `empty()` does for one folder, and return it as it is then."""
        if folder.is_kept:
            return folder
        path, number = folder.path, folder.number
        with _using(path, Status.FAILED):  # another one can be empty already
            if number is None:
                try:
                    os.mkdir(name, dir_fd=place)
                except FileExistsError as error:
                    raise _changed(path) from error
                return _Folder(path, self._open_in(place, name))
            if folder.is_ours:
                _still_open(path, number)
                self._print_line(folder)
                try:
                    _remove_all(number, path)
                except RecursionError as error:
                    raise ToolError(
                        f"cannot empty {shown(path)}: its folders are nested too deep for "
                        "this tool; run the line above instead, in the folder of the "
                        "project, and then the command again"
                    ) from error
        return _Folder(path, number)

    def _print_line(self, folder: _Folder) -> None:
        """Print the command that empties a folder, but for the proof whose it is.

        It has the whole path: pasted elsewhere, it may not empty the folder of another
        project.
        """
        if folder.is_ours and not folder.is_kept:
            if not self._has_title:
                self._has_title = True
                does = "would empty" if self._output.dry_run else "empties"
                self._output.last(f"{does} what {self._words.last} has left:")
            proof = _PATTERN.sub(r"\\\g<0>", str(folder.path / RECORD))
            line = ["find", str(folder.path), "-xdev", "-mindepth", "1"]
            line += ["!", "-path", proof, "-delete"]
            self._output.command(shlex.join(line))


@contextmanager
def _using(path: Path, status: Status = Status.WRONG) -> Generator[None]:
    """End the command with this status when the system refuses a folder of the check."""
    try:
        yield
    except OSError as error:
        if os.path.islink(path):  # noqa: PTH114 - raises nothing for a closed place
            raise ToolError(
                f"{shown(path)} is a link, but a build of this command needs a folder of "
                "its own there; remove the link",
                status,
            ) from error
        raise ToolError(
            f"cannot use {shown(path)} as the build folder: {error.strerror}; "
            "remove what is in its way, or allow reading and writing there",
            status,
        ) from error


def _all_in(folder: int) -> list[os.DirEntry[str]]:
    """Return what is in an open folder by now."""
    # On Btrfs an open folder shows nothing new until it is read from its begin again.
    os.lseek(folder, 0, os.SEEK_SET)
    with os.scandir(folder) as entries:
        return list(entries)


def _entries(folder: int) -> list[os.DirEntry[str]]:
    """Return what is in an open folder, but for records that a killed run has begun."""
    return [entry for entry in _all_in(folder) if not is_leftover(entry)]


def _check_mounts(path: Path, *, is_empty: bool) -> None:
    """Refuse a folder that is mounted, or in which one is."""
    place = real_path(path)
    try:
        mounts = _MOUNTS.read_bytes()
    except OSError as error:
        if is_empty:
            return  # there is nothing to lose
        raise _kept(
            path, f"{_MOUNTS} does not say what is mounted there", _LOOK
        ) from error
    for line in mounts.split(b"\n"):
        words = line.split(b" ")
        if len(words) <= _MOUNT_WORD:
            continue
        name = _OCTAL.sub(lambda found: bytes([int(found[1], 8)]), words[_MOUNT_WORD])
        mount = Path(os.fsdecode(name))
        if mount.is_relative_to(place):
            raise _kept(path, f"{shown(mount)} is mounted there", "unmount it")


def _check_git(path: Path, output: Output) -> None:
    """Refuse a folder with a file that git knows, or about which it says nothing."""
    place = real_path(path)
    questions = questions_for_git(place)
    if questions and shutil.which(questions[0].args[0]) is None:
        raise ToolError(
            "git is not there, and only git tells whether it knows a file in "
            f"{shown(path)}; install git, or move that folder away",
            Status.MISSING,
        )
    for question in questions:
        answer = ask(question)
        if answer.returncode != 0:
            output.failure(question.text(), answer.stderr)
            raise ToolError(
                f"git does not say whether it knows a file in {shown(path)}; see its "
                "message above"
            )
        if answer.stdout:
            name = answer.stdout.partition("\0")[0]
            first = question.folder / name
            if first.is_relative_to(place):  # not when its work tree is elsewhere
                name = os.path.relpath(first, place)
            raise _kept(
                path,
                f"git knows {shown(name)} in it",
                "move that to another place with git mv",
            )


def _is_same(path: Path, status: os.stat_result) -> bool:
    """Whether a path of a record leads to a file or folder with this status."""
    try:
        return os.path.samestat(path.stat(), status)
    except (OSError, ValueError):  # not there, or no path at all
        return False


def _still_open(path: Path, number: int | None) -> int:
    """Return the number of an open folder when its path still leads to it.

    Raises:
        ToolError: Something else is there now, also a link to the same folder.
    """
    try:
        if number is not None and os.path.samestat(path.lstat(), os.fstat(number)):
            return number
    except OSError:
        pass  # nothing is there any more
    raise _changed(path)


def _remove_all(folder: int, path: Path) -> None:
    """Remove what is in an open folder, its mark first and the proof whose it is last.

    Args:
        folder: The number of the open folder.
        path: Its path, for a message.
    """
    for entry in sorted(_all_in(folder), key=lambda entry: _ORDER.get(entry.name, 0)):
        stop_if_asked()
        _remove(entry, folder, path / entry.name)


def _remove(entry: os.DirEntry[str], folder: int, path: Path) -> None:
    """Remove an entry of an open folder with all that is in it; of a link only the link.

    Args:
        entry: What to remove.
        folder: The number of the open folder in which it is.
        path: Its path, for a message.
    """
    try:
        if not entry.is_dir(follow_symlinks=False):
            os.unlink(entry.name, dir_fd=folder)
            return
        below = os.open(entry.name, _NO_LINK, dir_fd=folder)
        try:
            if not os.access(".", os.W_OK | os.X_OK, dir_fd=below):
                os.fchmod(below, stat.S_IRWXU)  # a test can have left it like this
            _remove_all(below, path)
        finally:
            os.close(below)
        os.rmdir(entry.name, dir_fd=folder)
    except OSError as error:
        raise ToolError(
            f"cannot remove {shown(path)}: {error.strerror}; allow it, or remove that "
            "yourself, and run the command again"
        ) from error


def _kept(path: Path, reason: str, helps: str) -> ToolError:
    """Return the end of a command that may not empty a folder of a check."""
    return ToolError(
        f"{shown(path)} cannot be emptied, because {reason}; {helps}", Status.WRONG
    )


def _changed(path: Path) -> ToolError:
    """Return the end of a command whose folder is not the one of before any more."""
    return ToolError(
        f"{shown(path)} was changed by something else during this run; run the command "
        "again when nothing else changes it"
    )

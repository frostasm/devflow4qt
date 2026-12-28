"""A Qt as a folder with a version, and what names one."""

import os
import platform
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, override

from devflow4qt.cmake import HOME_VARIABLE
from devflow4qt.output import Status, ToolError, shown, unreadable

_PACKAGE: Final = "Qt6"
_CONFIG: Final = "Config.cmake"
_QT_CONFIG: Final = f"{_PACKAGE}{_CONFIG}"
_VERSION: Final = re.compile(
    r'^\s*set\(PACKAGE_VERSION\s+"?([0-9][0-9.]*)"?\)', re.MULTILINE
)
# The variables that name the folder of Qt6Config.cmake, and those that name a
# folder above it. Both are direct names.
FOLDER_VARIABLES: Final = ("Qt6_DIR", "QT_DIR")
ROOT_VARIABLES: Final = ("Qt6_ROOT", "QT_ROOT")
PREFIX_VARIABLE: Final = "CMAKE_PREFIX_PATH"
# The packages that are libraries although their names end in "Tools"; the others
# with this end have the programs of the computer that builds.
_TOOLS_LIBRARIES: Final = tuple(
    f"{_PACKAGE}{name}" for name in ("Tools", "UiTools", "ShaderTools")
)


def real_path(path: Path | str) -> Path:
    """Return a path with its links resolved.

    Unlike `Path.resolve()` of Python 3.12, this does not raise for a loop of links.
    """
    return Path(os.path.realpath(path))


@dataclass(frozen=True)
class Qt:
    """A Qt 6.

    Attributes:
        cmake_folder: The folder of its `Qt6Config.cmake`.
        version: Its version; empty for a Qt that is gone.
    """

    cmake_folder: Path
    version: str

    @property
    def folder(self) -> Path:
        """The folder of the Qt as a user names it."""
        folder = self.cmake_folder.parent
        if folder.name == "cmake":
            folder = folder.parent
        if folder.name in ("lib", "lib64"):
            return folder.parent
        if folder.parent.name == "lib":  # lib/<arch>
            return folder.parent.parent
        return folder

    @override
    def __str__(self) -> str:
        """Return the Qt as a message names it."""
        words = ("Qt", self.version, "in", shown(self.folder))
        return " ".join(filter(None, words))

    @property
    def _identity(self) -> tuple[Path, str]:
        """What two equal Qts share: the folder, links resolved, and the minor version."""
        return real_path(self.cmake_folder), _minor(self.version)

    def is_same(self, other: "Qt") -> bool:
        """Whether both are one Qt; a Qt that is gone is never the same as another."""
        return (
            bool(self.version and other.version) and self._identity == other._identity
        )


@dataclass(frozen=True)
class Named:
    """A Qt that a run names.

    Attributes:
        qt: The Qt.
        by: What names it, as a message says it.
        direct: Whether the name leaves CMake no other Qt to take.
    """

    qt: Qt
    by: str
    direct: bool

    @override
    def __str__(self) -> str:
        """Return the Qt and its name as a message shows them."""
        return f"{self.qt} (named by {self.by})"


def qt_at(cmake_folder: Path) -> Qt | None:
    """Return the Qt whose `Qt6Config.cmake` is, or was, in this folder.

    Args:
        cmake_folder: A folder, such as the value of `Qt6_DIR`.

    Returns:
        The Qt; without a version when a folder `Qt6` has no `Qt6Config.cmake` any
        more; None for every other folder.

    Raises:
        ToolError: A file of the Qt cannot be read.
    """
    if _has_config(cmake_folder):
        return Qt(cmake_folder, _version_of(cmake_folder, _PACKAGE))
    if cmake_folder.name == _PACKAGE:
        return Qt(cmake_folder, "")
    return None


def qt_below(folder: Path) -> Qt | None:
    """Return the Qt that is installed below a folder, as `--qt-path` names one.

    Args:
        folder: The folder of a Qt, or the one that holds its `Qt6Config.cmake`, which
            CMake takes too.

    Returns:
        The Qt; None without one. Of those in `lib/*`, the one for this computer comes
        first.

    Raises:
        ToolError: The folder, or a file of the Qt, cannot be read.
    """
    try:
        of_architectures = sorted(
            folder.glob(f"lib/*/cmake/{_PACKAGE}"),
            # lib/<arch>/cmake/Qt6, and <arch> begins with the name of the machine.
            key=lambda found: (
                not found.parts[-3].startswith(platform.machine()),
                found,
            ),
        )
    except OSError as error:
        raise unreadable(error) from error
    candidates = [
        folder,
        folder / "cmake" / _PACKAGE,
        folder / _PACKAGE,
        folder / "lib/cmake" / _PACKAGE,
        folder / "lib64/cmake" / _PACKAGE,
        *of_architectures,
    ]
    return next((qt_at(found) for found in candidates if _has_config(found)), None)


def installed_qts(home: Path) -> list[Qt]:
    """Return the Qts for this computer in `~/Qt`, the newest first.

    A folder that cannot be read is skipped.
    """
    kit = _kit_of_this_computer()
    # Not `Qt/*/<kit>` at once: one version that nobody may pass would end the search.
    folders = sorted(version / kit for version in home.glob("Qt/*"))
    found = [qt for folder in folders if (qt := _qt_if_readable(folder))]
    return sorted(found, key=_numbers, reverse=True)


def qts_in(folder: Path) -> list[Qt]:
    """Return the Qts below the folders in a folder, such as the kits of one version.

    When one of them is the kit for this computer, only this one. A folder that cannot be
    read is skipped.
    """
    if own := _qt_if_readable(folder / _kit_of_this_computer()):
        return [own]
    return [qt for entry in sorted(folder.glob("*")) if (qt := _qt_if_readable(entry))]


def named_by(
    values: Mapping[str, str],
    by: str,
    *,
    environment: bool,
    skip: Collection[Path] = (),
    base: Path = Path(),
) -> list[Named]:
    """Return the Qts that variables name.

    Args:
        values: Variables by their name; others than those that name a Qt are
            ignored.
        by: What has set them, as a message says it.
        environment: Whether these are variables of the environment, which CMake
            splits at `:`; it splits those of the cache at `;`.
        skip: Folders of `CMAKE_PREFIX_PATH` that do not count, as the value has them.
        base: The folder where CMake runs, from which a relative path counts.

    Returns:
        The direct names first. A value without a Qt names nothing. Of the folders of
        a `Qt6_ROOT` or `QT_ROOT`, the first one with a Qt counts.

    Raises:
        ToolError: A direct name leads to what cannot be read. Such a folder of
            `CMAKE_PREFIX_PATH` is skipped.
    """
    separator = ":" if environment else ";"
    direct = [
        qt_at(folder)
        for name in FOLDER_VARIABLES
        # An empty value would be the current folder.
        if (value := values.get(name))
        and _has_config(folder := path_as_cmake(base, value))
    ]
    for name in ROOT_VARIABLES:
        items = values.get(name, "").split(separator)
        below = (qt_below(path_as_cmake(base, item)) for item in items if item)
        direct.append(next((qt for qt in below if qt), None))
    prefixes = [
        _qt_if_readable(path_as_cmake(base, item))
        for item in values.get(PREFIX_VARIABLE, "").split(separator)
        if item and Path(item) not in skip
    ]
    return [Named(qt, by, direct=True) for qt in direct if qt] + [
        Named(qt, by, direct=False) for qt in prefixes if qt
    ]


def expected_qts(named: Sequence[Named]) -> list[Named]:
    """Return the names of which CMake has to take one.

    Args:
        named: All names of a Qt that count for this run.

    Returns:
        The direct names when there are some, else all of them.

    Raises:
        ToolError: Two direct names lead to different Qts.
    """
    direct = [name for name in named if name.direct]
    if not direct:
        return list(named)
    first = direct[0]
    for other in direct[1:]:
        if not other.qt.is_same(first.qt):
            raise ToolError(
                f"{_described(first)}, {_described(other)}; name only one",
                Status.WRONG,
            )
    return direct


def qts_of_files(files: Iterable[Path]) -> list[Qt]:
    """Return the different Qts whose packages a configuring has read.

    Args:
        files: Every CMake file that it has read.

    Returns:
        The Qts of `Qt6Config.cmake` first, then those of the modules.
    """
    umbrellas: list[Qt | None] = []
    modules: list[Qt | None] = []
    for file in files:
        if file.name == _QT_CONFIG:
            umbrellas.append(qt_at(file.parent))
        elif is_module(file):
            modules.append(qt_at(file.parent.parent / _PACKAGE))
    return _different([*umbrellas, *modules])


def qts_of_cache(cache: Mapping[str, str]) -> list[Qt]:
    """Return the different Qts that a `CMakeCache.txt` names, also one that is gone.

    Args:
        cache: The values of the cache.

    Returns:
        The Qts of `Qt6_DIR` and `QT_DIR` first, then those of the modules.
    """
    qts = [qt_of_cache(cache, name) for name in FOLDER_VARIABLES]
    for name, value in cache.items():
        package = name.removesuffix("_DIR")
        if package != name:
            folder = _path_of_cache(cache, value)
            if is_module(folder / f"{package}{_CONFIG}"):
                qts.append(qt_at(folder.parent / _PACKAGE))
    return _different(qts)


def qt_of_cache(cache: Mapping[str, str], name: str) -> Qt | None:
    """Return the Qt that `Qt6_DIR` or `QT_DIR` of a cache names, also one that is gone.

    Args:
        cache: The values of the cache.
        name: The variable.
    """
    value = cache.get(name)
    return qt_at(_path_of_cache(cache, value)) if value else None


def names_of_other_qts(cache: Mapping[str, str], qts: Sequence[Qt]) -> list[str]:
    """Return the variables of a `CMakeCache.txt` that lead to another Qt than these.

    Args:
        cache: The values of the cache.
        qts: The Qts whose variables are left out.

    Returns:
        The names of `Qt6_DIR`, `QT_DIR`, `Qt6_ROOT`, `QT_ROOT` and of every package of
        another Qt, also of its tools.
    """
    names = []
    for name, value in cache.items():
        package, folder = name.removesuffix("_DIR"), _path_of_cache(cache, value)
        if name in ROOT_VARIABLES:
            qt = _qt_of_root(cache, name)
        elif name in FOLDER_VARIABLES:
            qt = qt_at(folder)
        elif package != name and _is_of_qt(package, folder):
            qt = qt_at(folder.parent / _PACKAGE)
        else:
            continue
        if qt and not any(map(qt.is_same, qts)):
            names.append(name)
    return names


def _qt_of_root(cache: Mapping[str, str], name: str) -> Qt | None:
    """Return the Qt to which `Qt6_ROOT` or `QT_ROOT` of a cache leads."""
    base = _path_of_cache(cache, "")
    named = named_by({name: cache[name]}, name, environment=False, base=base)
    return named[0].qt if named else None


def is_module(config: Path) -> bool:
    """Whether a `Qt6<Name>Config.cmake` belongs to the Qt that it lies beside.

    A library that only has such a name has another version. The tools of the
    computer do not count: a build for another system takes them from its Qt.
    """
    package = config.name.removesuffix(_CONFIG)
    if package in (config.name, f"{_PACKAGE}HostInfo") or (
        package.endswith("Tools") and package not in _TOOLS_LIBRARIES
    ):
        return False
    return _is_of_qt(package, config.parent)


def _is_of_qt(package: str, folder: Path) -> bool:
    """Whether a package in this folder is a part of the Qt that it lies beside."""
    if not package.startswith(_PACKAGE) or package == _PACKAGE:
        return False
    version = _minor(_version_of(folder, package))
    beside = folder.parent / _PACKAGE
    return bool(version) and version == _minor(_version_of(beside, _PACKAGE))


def _kit_of_this_computer() -> str:
    """Return how the official installer calls the folder with the Qt for this computer."""
    return "gcc_arm64" if platform.machine() in ("aarch64", "arm64") else "gcc_64"


def path_as_cmake(base: Path, value: str) -> Path:
    """Return a path as CMake reads it in the value of a variable: it replaces `~` too.

    Args:
        base: The folder from which a relative one counts.
        value: The value.
    """
    # Unlike `Path.expanduser()`, this does not raise for a user who is not there.
    return base / os.path.expanduser(value)  # noqa: PTH111


def _path_of_cache(cache: Mapping[str, str], value: str) -> Path:
    """Return the folder that a cache names; CMake leaves a relative one as it is."""
    return path_as_cmake(Path(cache.get(HOME_VARIABLE, "")), value)


def _has_config(cmake_folder: Path) -> bool:
    try:
        return (cmake_folder / _QT_CONFIG).is_file()
    except OSError as error:
        raise unreadable(error) from error


def _qt_if_readable(folder: Path) -> Qt | None:
    """Return `qt_below()` of a folder in which the tool only looks around."""
    try:
        return qt_below(folder)
    except ToolError:
        return None


def _version_of(folder: Path, package: str) -> str:
    # The second file of a Qt 6 only includes the first one, which older ones lack.
    for name in (f"{package}ConfigVersionImpl.cmake", f"{package}ConfigVersion.cmake"):
        try:
            text = (folder / name).read_text(encoding="utf-8", errors="replace")
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            raise unreadable(error) from error
        if found := _VERSION.search(text):
            return found[1]
    return ""


def _minor(version: str) -> str:
    return ".".join(version.split(".")[:2])


def _numbers(qt: Qt) -> list[int]:
    return [int(number) for number in qt.version.split(".") if number]


def _different(qts: Iterable[Qt | None]) -> list[Qt]:
    first: dict[tuple[Path, str], Qt] = {}
    for qt in qts:
        if qt:
            first.setdefault(qt._identity, qt)
    return list(first.values())


def _described(name: Named) -> str:
    return f"{name.by} names {name.qt}"

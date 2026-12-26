"""A Qt as a folder with a version, and what names one."""

import platform
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from devflow4qt.output import Status, ToolError

_PACKAGE: Final = "Qt6"
_CONFIG: Final = "Config.cmake"
_QT_CONFIG: Final = f"{_PACKAGE}{_CONFIG}"
_VERSION: Final = re.compile(
    r'^\s*set\(PACKAGE_VERSION\s+"?([0-9][0-9.]*)"?\)', re.MULTILINE
)
# The variables that name the folder of Qt6Config.cmake, and those that name a
# folder above it. Both are direct names.
_FOLDER_VARIABLES: Final = ("Qt6_DIR", "QT_DIR")
_ROOT_VARIABLES: Final = ("Qt6_ROOT", "QT_ROOT")
_PREFIX_VARIABLE: Final = "CMAKE_PREFIX_PATH"
# A list of CMake is separated by `;`, a variable of the environment by `:`.
_SEPARATORS: Final = re.compile("[;:]")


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

    @property
    def _identity(self) -> tuple[Path, str]:
        """What two equal Qts share: the folder, links resolved, and the minor version."""
        return self.cmake_folder.resolve(), _minor(self.version)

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


def qt_at(cmake_folder: Path) -> Qt | None:
    """Return the Qt whose `Qt6Config.cmake` is, or was, in this folder.

    Args:
        cmake_folder: A folder, such as the value of `Qt6_DIR`.

    Returns:
        The Qt; without a version when a folder `Qt6` has no `Qt6Config.cmake` any
        more; None for every other folder.
    """
    if (cmake_folder / _QT_CONFIG).is_file():
        return Qt(cmake_folder, _version_of(cmake_folder, _PACKAGE))
    if cmake_folder.name == _PACKAGE:
        return Qt(cmake_folder, "")
    return None


def qt_below(folder: Path) -> Qt | None:
    """Return the Qt that is installed below a folder, as `--qt-path` names one."""
    candidates = [
        folder / "cmake" / _PACKAGE,
        folder / _PACKAGE,
        folder / "lib/cmake" / _PACKAGE,
        folder / "lib64/cmake" / _PACKAGE,
        *sorted(folder.glob(f"lib/*/cmake/{_PACKAGE}")),
    ]
    return next(
        (qt_at(found) for found in candidates if (found / _QT_CONFIG).is_file()), None
    )


def installed_qts(home: Path) -> list[Qt]:
    """Return the Qts for this computer in `~/Qt`, the newest first."""
    arm = platform.machine() in ("aarch64", "arm64")
    folders = sorted(home.glob(f"Qt/*/{'gcc_arm64' if arm else 'gcc_64'}"))
    found = [qt for folder in folders if (qt := qt_below(folder))]
    return sorted(found, key=_numbers, reverse=True)


def named_by(
    values: Mapping[str, str], by: str, skip: Collection[Path] = ()
) -> list[Named]:
    """Return the Qts that variables name.

    Args:
        values: Variables by their name; others than those that name a Qt are
            ignored.
        by: What has set them, as a message says it.
        skip: Folders of `CMAKE_PREFIX_PATH` that do not count.

    Returns:
        The direct names first. A value without a Qt names nothing.
    """
    direct = [
        qt_at(Path(value))
        for name in _FOLDER_VARIABLES
        # An empty value would be the current folder.
        if (value := values.get(name)) and (Path(value) / _QT_CONFIG).is_file()
    ]
    direct += [
        qt_below(Path(value)) for name in _ROOT_VARIABLES if (value := values.get(name))
    ]
    prefixes = [
        qt_below(Path(item))
        for item in _SEPARATORS.split(values.get(_PREFIX_VARIABLE, ""))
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
    qts = [
        qt_at(Path(value)) for name in _FOLDER_VARIABLES if (value := cache.get(name))
    ]
    for name, value in cache.items():
        package = name.removesuffix("_DIR")
        if package != name and is_module(Path(value) / f"{package}{_CONFIG}"):
            qts.append(qt_at(Path(value).parent / _PACKAGE))
    return _different(qts)


def is_module(config: Path) -> bool:
    """Whether a `Qt6<Name>Config.cmake` belongs to the Qt that it lies beside.

    A library that only has such a name has another version. The tools of the
    computer do not count: a build for another system takes them from its Qt.
    """
    package = config.name.removesuffix(_CONFIG)
    if (
        package == config.name
        or not package.startswith(_PACKAGE)
        or package in (_PACKAGE, f"{_PACKAGE}HostInfo")
        or package.endswith("Tools")
    ):
        return False
    version = _minor(_version_of(config.parent, package))
    beside = config.parent.parent / _PACKAGE
    return bool(version) and version == _minor(_version_of(beside, _PACKAGE))


def _version_of(folder: Path, package: str) -> str:
    # The second file of a Qt 6 only includes the first one, which older ones lack.
    for name in (f"{package}ConfigVersionImpl.cmake", f"{package}ConfigVersion.cmake"):
        try:
            text = (folder / name).read_text(encoding="utf-8", errors="replace")
        except (FileNotFoundError, NotADirectoryError):
            continue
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
    return f"{name.by} names Qt {name.qt.version} in {name.qt.folder}"

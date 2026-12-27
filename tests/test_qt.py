"""A Qt as a folder with a version, what names one, and the stand-in of the tests."""

import os
import platform
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from devflow4qt.output import Status, ToolError
from devflow4qt.programs import Program
from devflow4qt.qt import (
    Named,
    Qt,
    expected_qts,
    installed_qts,
    is_module,
    named_by,
    names_of_other_qts,
    qt_at,
    qt_below,
    qts_of_cache,
    qts_of_files,
    real_path,
)
from tests.support import (
    ISOLATED,
    configure,
    fake_qt,
    not_as_root,
    write_project,
)

PREFIX_LAYOUTS = (
    "cmake/Qt6",
    "Qt6",
    "lib/cmake/Qt6",
    "lib64/cmake/Qt6",
    "lib/x86_64-linux-gnu/cmake/Qt6",
)

# The small projects that the stand-in has to answer like a real Qt. What they
# find out is in the lines that begin with RESULT.
COMPONENT = """\
find_package(Qt6 REQUIRED COMPONENTS Core)
message(NOTICE "RESULT version=${Qt6_VERSION}")
message(NOTICE "RESULT found=${Qt6_FOUND} core=${Qt6Core_FOUND}")
message(NOTICE "RESULT qt=${Qt6_DIR}")
message(NOTICE "RESULT core_dir=${Qt6Core_DIR}")
"""
QT_NAMES = """\
find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
find_package(Qt${QT_VERSION_MAJOR} REQUIRED COMPONENTS Core)
message(NOTICE "RESULT version=${QT_VERSION} major=${QT_VERSION_MAJOR}")
message(NOTICE "RESULT qt=${QT_DIR}")
message(NOTICE "RESULT core_dir=${Qt6Core_DIR}")
"""
QT_NAMES_MISSING = """\
find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS NoSuch)
message(NOTICE "RESULT found=${QT_FOUND}")
"""
TOO_OLD = """\
find_package(Qt6 6.99 QUIET COMPONENTS Core)
message(NOTICE "RESULT found=${Qt6_FOUND}")
"""
TOO_OLD_REQUIRED = """\
find_package(Qt6 6.99 REQUIRED COMPONENTS Core)
"""
MISSING = """\
find_package(Qt6 COMPONENTS NoSuch Core)
message(NOTICE "RESULT found=${Qt6_FOUND} qt=${Qt6_DIR}")
message(NOTICE "RESULT core=${Qt6Core_FOUND}")
"""
MISSING_REQUIRED = """\
find_package(Qt6 REQUIRED COMPONENTS Core NoSuch)
"""
MISSING_OPTIONAL = """\
find_package(Qt6 REQUIRED COMPONENTS Core OPTIONAL_COMPONENTS NoSuch)
message(NOTICE "RESULT found=${Qt6_FOUND} missing=${Qt6NoSuch_FOUND}")
"""


def make_config(cmake_folder: Path, version: str, package: str = "Qt6") -> Path:
    """Write the two files of a package that the tool reads."""
    cmake_folder.mkdir(parents=True, exist_ok=True)
    (cmake_folder / f"{package}Config.cmake").write_text("", encoding="utf-8")
    (cmake_folder / f"{package}ConfigVersion.cmake").write_text(
        f'set(PACKAGE_VERSION "{version}")\n', encoding="utf-8"
    )
    return cmake_folder


def a_qt(folder: Path, version: str, *modules: str) -> Qt:
    """Write a stand-in for a Qt and return it as the tool sees it."""
    fake_qt(folder, version, modules or ("Core",))
    return Qt(folder / "lib/cmake/Qt6", version)


@pytest.mark.parametrize("layout", PREFIX_LAYOUTS)
def test_qt_below(layout: str, tmp_path: Path) -> None:
    cmake_folder = make_config(tmp_path / layout, "6.8.3")
    assert qt_below(tmp_path) == Qt(cmake_folder, "6.8.3")


def test_qt_below_the_folder_of_the_packages(tmp_path: Path) -> None:
    cmake_folder = make_config(tmp_path / "lib/cmake/Qt6", "6.8.3")
    qt = qt_below(tmp_path / "lib/cmake")
    assert qt == Qt(cmake_folder, "6.8.3")
    assert qt.folder == tmp_path


def test_qt_below_the_folder_of_its_config(tmp_path: Path) -> None:
    cmake_folder = make_config(tmp_path / "lib/cmake/Qt6", "6.8.3")
    assert qt_below(cmake_folder) == Qt(cmake_folder, "6.8.3")


def test_a_qt_in_a_message() -> None:
    assert str(Qt(Path("/a b/lib/cmake/Qt6"), "6.8.3")) == "Qt 6.8.3 in /a b"
    # It stays one line.
    assert str(Qt(Path("/a\nb/lib/cmake/Qt6"), "6.8.3")) == r"Qt 6.8.3 in '/a\nb'"


@pytest.mark.parametrize("machine", ["x86_64", "aarch64"])
def test_qt_below_for_this_computer(
    machine: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for arch in ("aarch64-linux-gnu", "i386-linux-gnu", "x86_64-linux-gnu"):
        make_config(tmp_path / "lib" / arch / "cmake/Qt6", "6.8.3")
    monkeypatch.setattr(platform, "machine", lambda: machine)
    assert qt_below(tmp_path) == Qt(
        tmp_path / f"lib/{machine}-linux-gnu/cmake/Qt6", "6.8.3"
    )


def test_qt_below_when_none_is_for_this_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for arch in ("i386-linux-gnu", "aarch64-linux-gnu"):
        make_config(tmp_path / "lib" / arch / "cmake/Qt6", "6.8.3")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    qt = qt_below(tmp_path)
    assert qt is not None
    assert qt.cmake_folder == tmp_path / "lib/aarch64-linux-gnu/cmake/Qt6"


def test_no_qt_below(tmp_path: Path) -> None:
    make_config(tmp_path / "lib/cmake/Qt5", "5.15.13", "Qt5")
    (tmp_path / "lib/cmake/Qt6").mkdir()
    assert qt_below(tmp_path) is None
    assert qt_below(tmp_path / "nowhere") is None


def test_the_version_of_the_first_file_counts(tmp_path: Path) -> None:
    cmake_folder = make_config(tmp_path / "Qt6", "6.0.0")
    (cmake_folder / "Qt6ConfigVersionImpl.cmake").write_text(
        'set(PACKAGE_VERSION "6.10.1")\n'
        'set(PACKAGE_VERSION "${PACKAGE_VERSION} (64bit)")\n',
        encoding="utf-8",
    )
    assert qt_at(cmake_folder) == Qt(cmake_folder, "6.10.1")


@pytest.mark.parametrize(
    ("cmake_folder", "folder"),
    [
        ("/usr/lib/x86_64-linux-gnu/cmake/Qt6", "/usr"),
        ("/usr/lib64/cmake/Qt6", "/usr"),
        ("/opt/qt/6.8.3/gcc_64/lib/cmake/Qt6", "/opt/qt/6.8.3/gcc_64"),
        ("/opt/qt/cmake/Qt6", "/opt/qt"),
        ("/opt/qt/Qt6", "/opt/qt"),
    ],
)
def test_the_folder_of_a_qt(cmake_folder: str, folder: str) -> None:
    assert Qt(Path(cmake_folder), "6.8.3").folder == Path(folder)


def test_a_qt_that_is_gone(tmp_path: Path) -> None:
    cmake_folder = tmp_path / "lib/cmake/Qt6"
    gone = qt_at(cmake_folder)
    assert gone == Qt(cmake_folder, "")
    assert not gone.is_same(gone)
    there = Qt(cmake_folder, "6.8.3")
    assert not gone.is_same(there)
    assert not there.is_same(gone)


@pytest.mark.parametrize(
    "name", ["lib/cmake/Qt5", "Qt6_DIR-NOTFOUND", "lib/cmake/Qt6Core"]
)
def test_no_qt_at_a_folder_of_something_else(name: str, tmp_path: Path) -> None:
    assert qt_at(tmp_path / name) is None


def test_same_qt_through_a_link(tmp_path: Path) -> None:
    qt = a_qt(tmp_path / "qt", "6.8.3")
    (tmp_path / "link").symlink_to(tmp_path / "qt")
    linked = qt_below(tmp_path / "link")
    assert linked is not None
    assert linked.folder == tmp_path / "link"
    assert linked.is_same(qt)


@pytest.mark.parametrize(
    ("folder", "version", "same"),
    [
        ("/qt", "6.8.4", True),
        ("/qt", "6.10.0", False),
        ("/other", "6.8.3", False),
    ],
)
def test_same_qt(folder: str, version: str, same: bool) -> None:
    qt = Qt(Path("/qt/lib/cmake/Qt6"), "6.8.3")
    assert qt.is_same(Qt(Path(folder) / "lib/cmake/Qt6", version)) is same


@pytest.mark.parametrize(
    ("machine", "folders"),
    [
        ("x86_64", ["6.10.1/gcc_64", "6.9.0/gcc_64", "6.8.3/gcc_64"]),
        ("aarch64", ["6.9.0/gcc_arm64"]),
    ],
)
def test_installed_qts(
    machine: str,
    folders: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_qt(tmp_path / "Qt/6.8.3/gcc_64", "6.8.3")
    fake_qt(tmp_path / "Qt/6.10.1/gcc_64", "6.10.1")
    # By the names of the folders this one would be the first.
    fake_qt(tmp_path / "Qt/6.9.0/gcc_64", "6.9.0")
    fake_qt(tmp_path / "Qt/6.9.0/gcc_arm64", "6.9.0")
    (tmp_path / "Qt/6.11.0/gcc_64").mkdir(parents=True)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    assert [qt.folder for qt in installed_qts(tmp_path)] == [
        tmp_path / "Qt" / folder for folder in folders
    ]


def test_no_installed_qts(tmp_path: Path) -> None:
    assert installed_qts(tmp_path) == []


@pytest.mark.parametrize(
    ("name", "below", "direct"),
    [
        ("Qt6_DIR", "lib/cmake/Qt6", True),
        ("QT_DIR", "lib/cmake/Qt6", True),
        ("Qt6_ROOT", "", True),
        ("QT_ROOT", "", True),
        ("CMAKE_PREFIX_PATH", "", False),
    ],
)
def test_named_by(name: str, below: str, direct: bool, tmp_path: Path) -> None:
    qt = a_qt(tmp_path, "6.8.3")
    values = {name: str(tmp_path / below), "CMAKE_BUILD_TYPE": "Debug"}
    assert named_by(values, "-D", environment=False) == [Named(qt, "-D", direct=direct)]


# A list of CMake is separated by `;`, a variable of the environment by `:`.
LISTS = [(";", False), (":", True)]


@pytest.mark.parametrize(("separator", "environment"), LISTS)
def test_named_by_a_prefix_path(
    separator: str, environment: bool, tmp_path: Path
) -> None:
    first = a_qt(tmp_path / "first", "6.8.3")
    second = a_qt(tmp_path / "second", "6.10.1")
    a_qt(tmp_path / "skipped", "6.9.0")
    folders = ["first", "library", "skipped", "second"]
    value = separator.join(["", *(str(tmp_path / name) for name in folders)])
    assert named_by(
        {"CMAKE_PREFIX_PATH": value},
        "the preset mine",
        environment=environment,
        skip=[tmp_path / "skipped"],
    ) == [
        Named(first, "the preset mine", direct=False),
        Named(second, "the preset mine", direct=False),
    ]


@pytest.mark.parametrize("name", ["CMAKE_PREFIX_PATH", "Qt6_ROOT", "QT_ROOT"])
@pytest.mark.parametrize(("other", "environment"), [(":", False), (";", True)])
def test_the_separator_of_the_other_kind_is_a_part_of_a_name(
    name: str, other: str, environment: bool, tmp_path: Path
) -> None:
    qt = a_qt(tmp_path / f"a{other}b", "6.8.3")
    values = {name: str(tmp_path / f"a{other}b")}
    named = named_by(values, "-D", environment=environment)
    assert [each.qt for each in named] == [qt]


@pytest.mark.parametrize("name", ["Qt6_ROOT", "QT_ROOT"])
@pytest.mark.parametrize(("separator", "environment"), LISTS)
def test_the_first_folder_of_a_root_with_a_qt_counts(
    name: str, separator: str, environment: bool, tmp_path: Path
) -> None:
    first = a_qt(tmp_path / "first", "6.8.3")
    a_qt(tmp_path / "second", "6.10.1")
    folders = ["library", "first", "second"]
    value = separator.join(["", *(str(tmp_path / name) for name in folders)])
    assert named_by({name: value}, "-D", environment=environment) == [
        Named(first, "-D", direct=True)
    ]


@pytest.mark.parametrize("name", ["Qt6_ROOT", "CMAKE_PREFIX_PATH"])
def test_named_by_the_folder_of_the_config(name: str, tmp_path: Path) -> None:
    qt = a_qt(tmp_path, "6.8.3")
    named = named_by({name: str(qt.cmake_folder)}, "-D", environment=False)
    assert [each.qt for each in named] == [qt]


def test_direct_names_stand_first(tmp_path: Path) -> None:
    first = a_qt(tmp_path / "first", "6.8.3")
    second = a_qt(tmp_path / "second", "6.10.1")
    values = {
        "CMAKE_PREFIX_PATH": str(tmp_path / "second"),
        "Qt6_DIR": str(first.cmake_folder),
    }
    assert named_by(values, "-D", environment=False) == [
        Named(first, "-D", direct=True),
        Named(second, "-D", direct=False),
    ]


@pytest.mark.parametrize(
    "name", ["Qt6_DIR", "QT_DIR", "Qt6_ROOT", "QT_ROOT", "CMAKE_PREFIX_PATH"]
)
def test_a_folder_without_a_qt_names_nothing(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_qt(tmp_path, "6.8.3")
    # An empty value is not the current folder, which holds a Qt here.
    monkeypatch.chdir(tmp_path / "lib/cmake/Qt6")
    assert named_by({name: ""}, "-D", environment=False) == []
    monkeypatch.chdir(tmp_path)
    assert named_by({name: ""}, "-D", environment=False) == []
    values = {name: str(tmp_path / "lib/cmake/Qt5")}
    assert named_by(values, "-D", environment=False) == []
    # A folder of a Qt that is gone holds none either.
    (tmp_path / "gone/lib/cmake/Qt6").mkdir(parents=True)
    values = {name: str(tmp_path / "gone/lib/cmake/Qt6")}
    assert named_by(values, "-D", environment=False) == []


def closed_qt(folder: Path) -> Path:
    """Write a Qt that nobody may look into, and return its folder."""
    fake_qt(folder, "6.8.3")
    folder.chmod(0)
    return folder


def cannot_read(path: Path) -> str:
    return f"cannot read {path}: Permission denied; allow reading it"


@pytest.fixture
def closed(tmp_path: Path) -> Iterator[Path]:
    folder = closed_qt(tmp_path / "closed")
    yield folder
    folder.chmod(0o700)


@not_as_root
def test_qt_below_a_folder_that_cannot_be_read(closed: Path) -> None:
    with pytest.raises(ToolError) as raised:
        qt_below(closed)
    assert raised.value.status == Status.WRONG
    assert str(raised.value) == cannot_read(closed / "Qt6Config.cmake")


@not_as_root
def test_installed_qts_skip_what_cannot_be_read(tmp_path: Path) -> None:
    qt = a_qt(tmp_path / "Qt/6.8.3/gcc_64", "6.8.3")
    closed = closed_qt(tmp_path / "Qt/6.10.1/gcc_64")
    try:
        assert installed_qts(tmp_path) == [qt]
    finally:
        closed.chmod(0o700)


# Below a folder that nobody may pass, `glob()` of Python 3.12 raises too.
@not_as_root
def test_qt_below_a_folder_that_cannot_be_reached(tmp_path: Path) -> None:
    (tmp_path / "closed/qt").mkdir(parents=True)
    (tmp_path / "closed").chmod(0o600)
    try:
        with pytest.raises(ToolError) as raised:
            qt_below(tmp_path / "closed/qt")
    finally:
        (tmp_path / "closed").chmod(0o700)
    assert raised.value.status == Status.WRONG
    assert str(raised.value) == cannot_read(tmp_path / "closed/qt")


@not_as_root
@pytest.mark.parametrize("name", ["Qt/6.10.1", "Qt/6.10.1/gcc_64/lib"])
def test_installed_qts_skip_a_folder_that_cannot_be_passed(
    name: str, tmp_path: Path
) -> None:
    qt = a_qt(tmp_path / "Qt/6.8.3/gcc_64", "6.8.3")
    a_qt(tmp_path / "Qt/6.10.1/gcc_64", "6.10.1")
    (tmp_path / name).chmod(0o600)
    try:
        assert installed_qts(tmp_path) == [qt]
    finally:
        (tmp_path / name).chmod(0o700)


@not_as_root
def test_a_prefix_path_skips_what_cannot_be_read(tmp_path: Path, closed: Path) -> None:
    qt = a_qt(tmp_path / "qt", "6.8.3")
    values = {"CMAKE_PREFIX_PATH": f"{closed};{tmp_path / 'qt'}"}
    assert named_by(values, "-D", environment=False) == [Named(qt, "-D", direct=False)]


@not_as_root
@pytest.mark.parametrize(
    ("name", "below", "config"),
    [
        ("Qt6_DIR", "lib/cmake/Qt6", "lib/cmake/Qt6/Qt6Config.cmake"),
        ("QT_DIR", "lib/cmake/Qt6", "lib/cmake/Qt6/Qt6Config.cmake"),
        ("Qt6_ROOT", "", "Qt6Config.cmake"),
        ("QT_ROOT", "", "Qt6Config.cmake"),
    ],
)
def test_a_direct_name_that_cannot_be_read(
    name: str, below: str, config: str, closed: Path
) -> None:
    # For a root, the folder itself is looked into first.
    with pytest.raises(ToolError) as raised:
        named_by({name: str(closed / below)}, "-D", environment=False)
    assert raised.value.status == Status.WRONG
    assert str(raised.value) == cannot_read(closed / config)


@not_as_root
def test_a_version_file_that_cannot_be_read(tmp_path: Path) -> None:
    qt = a_qt(tmp_path, "6.8.3")
    file = qt.cmake_folder / "Qt6ConfigVersionImpl.cmake"
    file.chmod(0)
    with pytest.raises(ToolError) as raised:
        qt_at(qt.cmake_folder)
    assert str(raised.value) == cannot_read(file)


@not_as_root
def test_a_module_that_cannot_be_read(tmp_path: Path) -> None:
    qt = a_qt(tmp_path, "6.8.3")
    config_folder = qt.cmake_folder.parent / "Qt6Core"
    (config_folder / "Qt6CoreConfigVersionImpl.cmake").chmod(0)
    with pytest.raises(ToolError):
        qts_of_cache({"Qt6Core_DIR": str(config_folder)})


def test_a_loop_of_links(tmp_path: Path) -> None:
    (tmp_path / "loop").symlink_to(tmp_path / "loop")
    gone = tmp_path / "loop/Qt6"
    assert qts_of_cache({"Qt6_DIR": str(gone)}) == [Qt(gone, "")]


def test_direct_names_that_agree(tmp_path: Path) -> None:
    qt = a_qt(tmp_path / "qt", "6.8.3")
    other = a_qt(tmp_path / "other", "6.10.1")
    (tmp_path / "link").symlink_to(tmp_path / "qt")
    linked = Qt(tmp_path / "link/lib/cmake/Qt6", "6.8.3")
    named = [
        Named(other, "the preset mine", direct=False),
        Named(qt, "--qt-path", direct=True),
        Named(linked, "-D", direct=True),
    ]
    # A direct name wins over a prefix path.
    assert expected_qts(named) == named[1:]


def test_direct_names_that_differ(tmp_path: Path) -> None:
    named = [
        Named(Qt(Path("/a/lib/cmake/Qt6"), "6.10.1"), "--qt-path", direct=True),
        Named(Qt(Path("/b/lib/cmake/Qt6"), "6.8.3"), "the preset mine", direct=True),
    ]
    with pytest.raises(ToolError) as raised:
        expected_qts(named)
    assert raised.value.status == Status.WRONG
    assert str(raised.value) == (
        "--qt-path names Qt 6.10.1 in /a, "
        "the preset mine names Qt 6.8.3 in /b; name only one"
    )


def test_several_prefix_paths_stay() -> None:
    named = [
        Named(Qt(Path("/a/lib/cmake/Qt6"), "6.8.3"), "-D", direct=False),
        Named(Qt(Path("/b/lib/cmake/Qt6"), "6.10.1"), "-D", direct=False),
    ]
    assert expected_qts(named) == named
    assert expected_qts([]) == []


@pytest.mark.parametrize(
    ("package", "version", "module"),
    [
        ("Qt6Core", "6.8.3", True),
        ("Qt6Core", "6.8.0", True),
        ("Qt6Keychain", "0.14.2", False),
        ("Qt6Widgets", "6.10.1", False),
        ("Qt6HostInfo", "6.8.3", False),
        ("Qt6CoreTools", "6.8.3", False),
        # Three libraries although their names end so, and tools of two of them.
        ("Qt6Tools", "6.8.3", True),
        ("Qt6UiTools", "6.8.3", True),
        ("Qt6ShaderTools", "6.8.3", True),
        ("Qt6ToolsTools", "6.8.3", False),
        ("Qt6ShaderToolsTools", "6.8.3", False),
    ],
)
def test_is_module(package: str, version: str, module: bool, tmp_path: Path) -> None:
    make_config(tmp_path / "Qt6", "6.8.3")
    make_config(tmp_path / package, version, package)
    assert is_module(tmp_path / package / f"{package}Config.cmake") is module


def test_the_libraries_among_the_packages_of_tools(tmp_path: Path) -> None:
    """The packages of Qt 6.10.1 with such a name; `test_real_qt.py` looks at a real one."""
    libraries = {"Qt6Tools", "Qt6UiTools", "Qt6ShaderTools"}
    of_tools = {
        *("Qt6CoreTools", "Qt6DBusTools", "Qt6GrpcTools", "Qt6GuiTools"),
        *("Qt6LinguistTools", "Qt6LottieTools", "Qt6ProtobufTools", "Qt6QmlTools"),
        *("Qt6Quick3DTools", "Qt6QuickTools", "Qt6RemoteObjectsTools"),
        *("Qt6ScxmlTools", "Qt6ShaderToolsTools", "Qt6ToolsTools"),
        *("Qt6WaylandScannerTools", "Qt6WebEngineCoreTools", "Qt6WidgetsTools"),
    }
    for package in ("Qt6", *libraries, *of_tools):
        make_config(tmp_path / package, "6.10.1", package)
    modules = {
        package.name
        for package in tmp_path.glob("Qt6?*")
        if is_module(package / f"{package.name}Config.cmake")
    }
    assert modules == libraries


def test_no_module_without_a_qt_beside_it(tmp_path: Path) -> None:
    make_config(tmp_path / "Qt6Core", "6.8.3", "Qt6Core")
    assert not is_module(tmp_path / "Qt6Core/Qt6CoreConfig.cmake")
    assert not is_module(tmp_path / "Qt6Gone/Qt6GoneConfig.cmake")


def two_qts(tmp_path: Path) -> tuple[Qt, Qt]:
    """Write two Qts, and a library beside the first one that is no module of it."""
    first = a_qt(tmp_path / "a", "6.8.3", "Core", "CoreTools", "HostInfo")
    second = a_qt(tmp_path / "b", "6.10.1", "Core", "Widgets", "CoreTools", "HostInfo")
    keychain = tmp_path / "a/lib/cmake/Qt6Keychain"
    make_config(keychain, "0.14.2", "Qt6Keychain")
    return first, second


def config(qt: Qt, package: str) -> Path:
    return qt.cmake_folder.parent / package / f"{package}Config.cmake"


def test_qts_of_files(tmp_path: Path) -> None:
    first, second = two_qts(tmp_path)
    files = [
        tmp_path / "CMakeLists.txt",
        config(second, "Qt6Widgets"),
        config(first, "Qt6"),
        config(first, "Qt6Core"),
        config(first, "Qt6Keychain"),
        config(second, "Qt6HostInfo"),
        config(second, "Qt6CoreTools"),
    ]
    # The Qt of Qt6Config.cmake first, then those of the modules.
    assert qts_of_files(iter(files)) == [first, second]
    assert qts_of_files(files[3:]) == [first]
    assert qts_of_files([files[0], *files[4:]]) == []


def test_qts_of_cache(tmp_path: Path) -> None:
    first, second = two_qts(tmp_path)
    make_config(tmp_path / "five/lib/cmake/Qt5", "5.15.13", "Qt5")
    cache = {
        "Qt6Widgets_DIR": str(config(second, "Qt6Widgets").parent),
        "Qt6Core_DIR": str(config(first, "Qt6Core").parent),
        "Qt6_DIR": str(first.cmake_folder),
        "QT_DIR": str(tmp_path / "five/lib/cmake/Qt5"),
        "Qt6Keychain_DIR": str(config(first, "Qt6Keychain").parent),
        "Qt6CoreTools_DIR": str(config(second, "Qt6CoreTools").parent),
        "Qt6HostInfo_DIR": str(config(second, "Qt6HostInfo").parent),
        "Qt6Charts_DIR": "Qt6Charts_DIR-NOTFOUND",
    }
    assert qts_of_cache(cache) == [first, second]


def test_a_relative_path_in_a_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CMake leaves it as it was given, and counts it from the project."""
    first, second = two_qts(tmp_path)
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    module = config(second, "Qt6Widgets").parent
    cache = {
        "CMAKE_HOME_DIRECTORY": str(tmp_path / "project"),
        "Qt6_DIR": f"../{first.cmake_folder.relative_to(tmp_path)}",
        "Qt6Widgets_DIR": f"~/../{module.relative_to(tmp_path)}",
    }
    (tmp_path / "project").mkdir()
    found = [Qt(real_path(qt.cmake_folder), qt.version) for qt in qts_of_cache(cache)]
    assert found == [first, second]


def test_names_of_other_qts(tmp_path: Path) -> None:
    modules = ("Core", "CoreTools", "HostInfo")
    old = fake_qt(tmp_path / "old", "6.8.3", modules)
    new = fake_qt(tmp_path / "new", "6.10.1", modules)
    fake_qt(new, "0.14.3", ("Keychain",))  # beside the Qt, but no part of it
    fake_qt(new, "6.10.1", modules)
    gone = tmp_path / "gone/lib/cmake"
    cache = {
        "QT_DIR": f"{new}/lib/cmake/Qt6",
        "Qt6_DIR": f"{old}/lib/cmake/Qt6",
        "Qt6Core_DIR": f"{old}/lib/cmake/Qt6Core",
        "Qt6CoreTools_DIR": f"{new}/lib/cmake/Qt6CoreTools",
        "Qt6HostInfo_DIR": f"{new}/lib/cmake/Qt6HostInfo",
        "Qt6Keychain_DIR": f"{new}/lib/cmake/Qt6Keychain",
        "Qt6Gui_DIR": "Qt6Gui_DIR-NOTFOUND",
        "CMAKE_PREFIX_PATH": str(new),
        "OTHER_DIR": f"{new}/lib/cmake/Qt6",
    }
    a, b = qt_at(old / "lib/cmake/Qt6"), qt_at(new / "lib/cmake/Qt6")
    assert a
    assert b
    of_new = ["QT_DIR", "Qt6CoreTools_DIR", "Qt6HostInfo_DIR"]
    assert names_of_other_qts(cache, [a]) == of_new
    assert names_of_other_qts(cache, [b]) == ["Qt6_DIR", "Qt6Core_DIR"]
    assert names_of_other_qts(cache, [a, b]) == []
    cache = {"Qt6_DIR": f"{gone}/Qt6", "QT_DIR": "QT_DIR-NOTFOUND"}
    assert names_of_other_qts(cache, [a]) == ["Qt6_DIR"]


@pytest.mark.parametrize("name", ["Qt6_ROOT", "QT_ROOT"])
def test_the_root_of_another_qt(name: str, tmp_path: Path) -> None:
    """CMake takes the first folder with a Qt; what leads to none does not disturb."""
    old = fake_qt(tmp_path / "old", "6.8.3")
    new = fake_qt(tmp_path / "new", "6.10.1")
    (tmp_path / "demo").mkdir()
    a, b = qt_at(old / "lib/cmake/Qt6"), qt_at(new / "lib/cmake/Qt6")
    assert a
    assert b
    for value, of_a, of_b in (
        (str(new), [name], []),
        (f"/none;{old};{new}", [], [name]),
        ("../new", [name], []),  # from the project
        ("/none", [], []),
        ("", [], []),
    ):
        cache = {"CMAKE_HOME_DIRECTORY": str(tmp_path / "demo"), name: value}
        assert names_of_other_qts(cache, [a]) == of_a
        assert names_of_other_qts(cache, [b]) == of_b


def test_a_cache_without_qt(tmp_path: Path) -> None:
    cache = {
        "Qt6_DIR": "Qt6_DIR-NOTFOUND",
        "QT_DIR": "QT_DIR-NOTFOUND",
        "Qt6Core_DIR": "",
        "CMAKE_HOME_DIRECTORY": str(tmp_path),
    }
    assert qts_of_cache(cache) == []
    assert qts_of_cache({}) == []


def test_a_qt_of_the_cache_that_is_gone(tmp_path: Path) -> None:
    gone = tmp_path / "removed/lib/cmake/Qt6"
    cache = {
        "Qt6_DIR": str(gone),
        "QT_DIR": str(gone),
        "Qt6Core_DIR": str(gone.parent / "Qt6Core"),
    }
    assert qts_of_cache(cache) == [Qt(gone, "")]


def results(
    programs: dict[str, Program], tmp_path: Path, body: str, *options: str
) -> tuple[int, list[str]]:
    """Configure one of the small projects and return status and what it found."""
    run = configure(programs, write_project(tmp_path / "project", body), *options)
    lines = run.stderr.splitlines()
    return run.returncode, [
        line.removeprefix("RESULT ") for line in lines if line.startswith("RESULT ")
    ]


@pytest.mark.parametrize("way", ["system path", "PATH"])
def test_isolated(
    way: str,
    programs: dict[str, Program],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    body = 'find_package(Qt6 QUIET)\nmessage(NOTICE "RESULT ${Qt6_DIR}")\n'
    if way == "PATH":
        monkeypatch.setenv("PATH", f"{qt / 'bin'}:{os.environ['PATH']}")
    else:
        body = f'list(PREPEND CMAKE_SYSTEM_PREFIX_PATH "{qt}")\n' + body
    assert results(programs, tmp_path, body) == (0, [f"{qt}/lib/cmake/Qt6"])
    shutil.rmtree(tmp_path / "project")
    assert results(programs, tmp_path, ISOLATED + body) == (0, ["Qt6_DIR-NOTFOUND"])


def with_fake_qt(
    programs: dict[str, Program], tmp_path: Path, body: str
) -> tuple[int, list[str]]:
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    return results(programs, tmp_path, ISOLATED + body, f"-DCMAKE_PREFIX_PATH={qt}")


@pytest.mark.parametrize(
    ("body", "status", "found"),
    [
        (
            COMPONENT,
            0,
            [
                "version=6.8.3",
                "found=1 core=1",
                "qt={qt}/lib/cmake/Qt6",
                "core_dir={qt}/lib/cmake/Qt6Core",
            ],
        ),
        (
            QT_NAMES,
            0,
            [
                "version=6.8.3 major=6",
                "qt={qt}/lib/cmake/Qt6",
                "core_dir={qt}/lib/cmake/Qt6Core",
            ],
        ),
        (QT_NAMES_MISSING, 0, ["found=1"]),
        (TOO_OLD, 0, ["found=0"]),
        (TOO_OLD_REQUIRED, 1, []),
        (MISSING, 0, ["found=0 qt={qt}/lib/cmake/Qt6", "core="]),
        (MISSING_REQUIRED, 1, []),
        (MISSING_OPTIONAL, 0, ["found=1 missing=0"]),
    ],
)
def test_the_stand_in(
    body: str,
    status: int,
    found: list[str],
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    expected = [line.format(qt=tmp_path / "qt") for line in found]
    assert with_fake_qt(programs, tmp_path, body) == (status, expected)


def test_the_stand_in_names_a_missing_module(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    project = write_project(tmp_path / "project", ISOLATED + MISSING_REQUIRED)
    failed = configure(programs, project, f"-DCMAKE_PREFIX_PATH={qt}")
    assert 'Failed to find required Qt component "NoSuch".' in failed.stderr
    optional = write_project(tmp_path / "optional", ISOLATED + MISSING_OPTIONAL)
    passed = configure(programs, optional, f"-DCMAKE_PREFIX_PATH={qt}")
    assert 'Failed to find optional Qt component "NoSuch".' in passed.stderr

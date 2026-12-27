"""Write the keywords of the CMake commands of Qt into a data file of the package.

`format` gives them to gersemi. CMake configures an empty project that includes the files of
each Qt and calls each command. In this project `cmake_parse_arguments()` prints the keywords
that it gets, and ends the run. No compiler is needed, and the Qt is only read.
"""

import argparse
import json
import re
import subprocess
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Final, NamedTuple

# The page "CMake Command Reference" of the documentation of Qt 6.8 and 6.10, and
# qt_add_shaders() from that of Qt Shader Tools. Not here is what counts only for Android and
# iOS, and qt_deploy_...(), which only a script calls that runs when a program is installed.
COMMANDS: Final = (
    "qt_add_big_resources",
    "qt_add_binary_resources",
    "qt_add_dbus_adaptor",
    "qt_add_dbus_interface",
    "qt_add_dbus_interfaces",
    "qt_add_executable",
    "qt_add_grpc",
    "qt_add_library",
    "qt_add_lightprobe_images",
    "qt_add_lrelease",
    "qt_add_lupdate",
    "qt_add_materials",
    "qt_add_plugin",
    "qt_add_protobuf",
    "qt_add_qml_module",
    "qt_add_qml_plugin",
    "qt_add_repc_merged",
    "qt_add_repc_replicas",
    "qt_add_repc_sources",
    "qt_add_resources",
    "qt_add_shaders",
    "qt_add_statecharts",
    "qt_add_translation",
    "qt_add_translations",
    "qt_add_ui",
    "qt_add_webengine_dictionary",
    "qt_add_win_app_sdk",
    "qt_allow_non_utf8_sources",
    "qt_collect_translation_source_targets",
    "qt_create_translation",
    "qt_disable_unicode_defines",
    "qt_extract_metatypes",
    "qt_finalize_project",
    "qt_finalize_target",
    "qt_generate_dbus_interface",
    "qt_generate_deploy_app_script",
    "qt_generate_deploy_qml_app_script",
    "qt_generate_deploy_script",
    "qt_generate_foreign_qml_types",
    "qt_generate_moc",
    "qt_generate_wayland_protocol_client_sources",
    "qt_generate_wayland_protocol_server_sources",
    "qt_import_plugins",
    "qt_import_qml_plugins",
    "qt_policy",
    "qt_query_qml_module",
    "qt_reps_from_headers",
    "qt_set_finalizer_mode",
    "qt_standard_project_setup",
    "qt_target_compile_qml_to_cpp",
    "qt_target_qml_sources",
    "qt_wrap_cpp",
    "qt_wrap_ui",
)
DATA: Final = (
    Path(__file__).resolve().parents[1] / "src/devflow4qt/data/qt_commands.json"
)
CMAKE_TIMEOUT_S: Final = 120
EXAMPLE: Final = """\
example, with the Qt of the system and one of the official installer:
  uv run --locked scripts/qt_commands.py /usr ~/Qt/6.8.3/gcc_64
"""

# The project. The files of Qt can have messages of their own, so a result has a mark. In a
# macro the name of the current function is that of the function that has called it.
MARK: Final = "keywords for "
MISSING: Final = "this Qt has no such command"
PROJECT: Final = f"""\
cmake_minimum_required(VERSION 3.21)
project(keywords LANGUAGES NONE)
# What the files of Qt expect from its packages, which would need a compiler.
set(QT_CMAKE_EXPORT_NAMESPACE Qt6)
set(QT_NO_CREATE_VERSIONLESS_FUNCTIONS ON)
add_library(Qt6::Core INTERFACE IMPORTED)
file(GLOB files
    "${{PACKAGES}}/Qt6/QtPublic*Helpers.cmake" "${{PACKAGES}}/Qt6*/Qt6*Macros.cmake")
foreach(file IN LISTS files)
    include("${{file}}")
endforeach()

# What some commands look at before their keywords: a QML module, and the compiler.
add_library(target INTERFACE)
set_target_properties(target PROPERTIES
    QT_QML_MODULE_URI Demo QT_QML_MODULE_OUTPUT_DIRECTORY Demo)
set(MSVC ON)

macro(cmake_parse_arguments)
    if("${{ARGV0}}" STREQUAL "PARSE_ARGV")
        message("{MARK}${{CMAKE_CURRENT_FUNCTION}}|${{ARGV3}}|${{ARGV4}}|${{ARGV5}}")
    else()
        message("{MARK}${{CMAKE_CURRENT_FUNCTION}}|${{ARGV1}}|${{ARGV2}}|${{ARGV3}}")
    endif()
    message(FATAL_ERROR "This is all that the script needs.")
endmacro()

if(COMMAND "${{NAME}}")
    cmake_language(CALL "${{NAME}}" target second)
else()
    message("{MISSING}")
endif()
"""

# The commands that take only arguments without a keyword, in one of the versions at least.
# When they look for keywords all the same, these count.
PLAIN: Final = frozenset(
    {
        "qt_add_dbus_adaptor",
        "qt_add_dbus_interface",
        "qt_add_dbus_interfaces",
        "qt_allow_non_utf8_sources",
        "qt_disable_unicode_defines",
        "qt_finalize_project",
        "qt_finalize_target",
        "qt_generate_foreign_qml_types",
        "qt_generate_moc",
        "qt_import_qml_plugins",
        "qt_policy",
        "qt_reps_from_headers",
        "qt_standard_project_setup",  # until Qt 6.4
        "qt_target_compile_qml_to_cpp",  # it does nothing any more
    }
)
# The functions of Qt to which a command gives what it gets, or the part of it that it does
# not know. They look for keywords too.
READERS: Final[Mapping[str, str]] = {
    "qt_add_library": "_qt_internal_add_library",
    "qt_add_repc_merged": "_qt_internal_add_repc_files",
    "qt_add_repc_replicas": "_qt_internal_add_repc_files",
    "qt_add_repc_sources": "_qt_internal_add_repc_files",
    "qt_add_resources": "_qt_internal_process_resource",
    "qt_add_shaders": "_qt_internal_add_shaders_impl",
    "qt_wrap_cpp": "_qt_internal_wrap_cpp",
}


class Keywords(NamedTuple):
    """What a command takes, besides arguments without a keyword."""

    flags: Collection[str] = ()
    one_value: Collection[str] = ()
    several_values: Collection[str] = ()


class Qt(NamedTuple):
    """The commands of an installed Qt by their names without a version."""

    version: str
    commands: Mapping[str, Keywords]


# What no function of Qt looks for with cmake_parse_arguments().
OTHERS: Final[Mapping[str, Keywords]] = {
    # They go to add_executable() of CMake.
    "qt_add_executable": Keywords(flags=("WIN32", "MACOSX_BUNDLE")),
    # The command compares its third argument with this word.
    "qt_generate_moc": Keywords(one_value=("TARGET",)),
}


def read_qt(folder: Path, cmake: str) -> Qt:
    """Return the commands of a Qt.

    Args:
        folder: The folder of the Qt, such as `/usr`.
        cmake: The program CMake.

    Raises:
        SystemExit: There is no Qt 6, or a command does not show its keywords.
    """
    # Debian and Ubuntu have one more folder, with the name of the architecture.
    places = [*folder.glob("lib*/cmake/Qt6"), *folder.glob("lib*/*/cmake/Qt6")]
    if not places:
        raise SystemExit(f"{folder} has no Qt 6")
    text = (places[0] / "Qt6ConfigVersionImpl.cmake").read_text(encoding="utf-8")
    version = re.search(r'set\(PACKAGE_VERSION "([^"]+)"\)', text)
    if version is None:
        raise SystemExit(f"{places[0]} does not tell its version")
    commands = {}
    for command in COMMANDS:
        name = command.replace("qt_", "qt6_", 1)
        answer = call(name, places[0].parent, cmake)
        if MISSING in answer:
            continue
        found = [keywords_in(answer, name)]
        if command in READERS:
            reader = READERS[command]
            found.append(keywords_in(call(reader, places[0].parent, cmake), reader))
        known = [keywords for keywords in found if keywords is not None]
        if not known and command not in PLAIN:
            raise SystemExit(
                f"{name} of {folder} does not show its keywords:\n{answer}"
            )
        commands[command] = union(known)
    return Qt(version[1], commands)


def call(name: str, packages: Path, cmake: str) -> str:
    """Let CMake call a command, and return all that it says.

    Args:
        name: The name of the command in the files of Qt.
        packages: The folder with the packages of the Qt.
        cmake: The program CMake.
    """
    with TemporaryDirectory(prefix="qt_commands-") as project:
        Path(project, "CMakeLists.txt").write_text(PROJECT, encoding="utf-8")
        return subprocess.run(
            [
                *(cmake, "-S", project, "-B", f"{project}/build", "-Wno-dev"),
                *(f"-DPACKAGES={packages}", f"-DNAME={name}"),
            ],
            check=False,  # it always fails when it has the keywords
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            timeout=CMAKE_TIMEOUT_S,
        ).stdout


def keywords_in(answer: str, name: str) -> Keywords | None:
    """Return the first keywords that a run of CMake has printed.

    Args:
        answer: What CMake has said.
        name: The function that was called.

    Returns:
        The keywords without the internal ones of Qt, which begin with an underscore; None
        when the function has not looked for any, or another one has.
    """
    lines = [line for line in answer.splitlines() if line.startswith(MARK)]
    if not lines:
        return None
    reader, *kinds = lines[0].removeprefix(MARK).split("|")
    if reader not in (name, ""):  # a macro has no name here
        return None
    words = (kind.split(";") for kind in kinds)
    return Keywords(
        *(tuple(w for w in kind if w and not w.startswith("_")) for kind in words)
    )


def union(found: Sequence[Keywords]) -> Keywords:
    """Return the keywords that any of these has, in the order of the alphabet."""
    kinds = zip(Keywords(), *found, strict=True)
    return Keywords(*(sorted(set().union(*kind)) for kind in kinds))


def merge(qts: Sequence[Qt]) -> dict[str, object]:
    """Return the content of the data file: all keywords that any of the Qts has.

    Raises:
        SystemExit: The Qts do not agree what a keyword is.
    """
    commands = {}
    for command in COMMANDS:
        found = [qt.commands[command] for qt in qts if command in qt.commands]
        if not found:
            continue
        merged = union([*found, OTHERS.get(command, Keywords())])
        every = sorted(keyword for kind in merged for keyword in kind)
        twice = sorted({keyword for keyword in every if every.count(keyword) > 1})
        if twice:
            raise SystemExit(f"{command}: {', '.join(twice)} is of more than one kind")
        commands[command] = merged._asdict()
    return {"versions": [qt.version for qt in qts], "commands": commands}


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 when the file is written; every error ends the script before."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=EXAMPLE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "folders",
        nargs="+",
        type=Path,
        metavar="QT",
        help="the folder of a Qt 6, the oldest one first; the keywords of all count",
    )
    parser.add_argument(
        "--cmake", default="cmake", help="the program CMake (default: that in PATH)"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DATA,
        help="the file to write (default: qt_commands.json in the data of the package)",
    )
    arguments = parser.parse_args(argv)
    qts = [read_qt(folder, arguments.cmake) for folder in arguments.folders]
    missing = [name for name in COMMANDS if not any(name in qt.commands for qt in qts)]
    if missing:
        raise SystemExit(
            f"no Qt has {', '.join(missing)}; name one that has the package with it, "
            "such as LinguistTools for the translations"
        )
    arguments.output.write_text(
        f"{json.dumps(merge(qts), indent=2)}\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""What CMake leaves in a build folder."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, NamedTuple

from devflow4qt.output import Status, ToolError, shown, unreadable

CACHE: Final = "CMakeCache.txt"
HOME_VARIABLE: Final = "CMAKE_HOME_DIRECTORY"  # the folder of the project of a cache
# KEY:TYPE=VALUE; a key with a colon, or one that begins like a comment, is quoted.
_CACHE_ENTRY: Final = re.compile(
    r'(?:"(?P<quoted>[^"]*)"|(?P<key>[^=:]*)):[^=]*=(?P<value>.*)'
)

# CMake writes it at the end, when it has generated the build.
GENERATED: Final = Path("CMakeFiles/TargetDirectories.txt")

_LOG: Final = Path("CMakeFiles/CMakeConfigureLog.yaml")
_EVENT_START: Final = "  -"
# The indents of a key of an event, of a key below it, and of an item below that.
_KEY_DEPTH: Final = 4
_SUBKEY_DEPTH: Final = 6
_ITEM_DEPTH: Final = 8
# A key of an event, or one below it, or an item of a list below that.
_LOG_LINE: Final = re.compile(
    r"(?P<indent> {4}| {6}| {8})(?:(?P<key>\w+):(?: (?P<value>.*))?|- (?P<item>.*))"
)
_EVENT_FIELDS: Final = (
    "kind",
    "name",
    "variable",
    "found",
    "required",
    "version",
    "exact",
    "names",
)
# Where a field stands in an event, when it is not a key of the event itself.
_FIELD_PATHS: Final = {
    ("found", "path"): "found",
    ("settings", "required"): "required",
    ("version_request", "version"): "version",
    # It follows and has also the upper end of a range, such as `6.5...<6.8`.
    ("version_request", "version_complete"): "version",
    ("version_request", "exact"): "exact",
}
_NAMES_PATH: Final = ("settings", "names")

_API: Final = Path(".cmake/api/v1")
_CLIENT: Final = "client-devflow4qt"
_CODE_MODEL: Final = "codemodel-v2"
_CMAKE_FILES: Final = "cmakeFiles-v1"
_TOOLCHAINS: Final = "toolchains-v1"  # from CMake 3.20 on
# The languages whose compiler is one of C or C++, as CMake names them.
C_LANGUAGES: Final = ("C", "CXX")
_EXECUTABLE: Final = "EXECUTABLE"  # the type of a target that is a program


def read_cache(folder: Path) -> dict[str, str]:
    """Return the values of the cache of a build folder.

    Args:
        folder: The build folder.

    Returns:
        The value of each variable; empty without `CMakeCache.txt`. Bytes that are no
        UTF-8 are kept as `Path` keeps them.

    Raises:
        ToolError: The cache cannot be read.
    """
    try:
        data = (folder / CACHE).read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except OSError as error:
        raise unreadable(error) from error
    cache: dict[str, str] = {}
    for line in data.decode(errors="surrogateescape").split("\n"):
        if line.startswith(("#", "//")):
            continue
        if entry := _CACHE_ENTRY.fullmatch(line.rstrip("\r\t ")):
            value = entry["value"]
            # CMake puts quotes around a value with a space at an end.
            if len(value) > 1 and value[0] == value[-1] == "'":
                value = value[1:-1]
            cache[entry["quoted"] or entry["key"]] = value
    return cache


def is_not_found(value: str) -> bool:
    """Whether a value of the cache says that CMake has found nothing."""
    return value.rpartition("-")[2] == "NOTFOUND"


class ConfigureLog:
    """What a run of CMake adds to its `CMakeConfigureLog.yaml`."""

    def __init__(self, folder: Path) -> None:
        """Remember the log of a build folder as it is before the run.

        Raises:
            ToolError: The log is there and cannot be read.
        """
        self._path = folder / _LOG
        self._before = self._state()

    def events(self) -> list[dict[str, str]]:
        """Return the events that were added since this object was made.

        Returns:
            For each event its `kind`, `name`, `variable`, `found`, `required`,
            `version`, `exact` and `names`; empty when the event has no such key.
            `found` is `false`, `null` or the path that was found, `version` the
            version or range that was asked for, `exact` whether only this version
            will do, and `names` a list of CMake, such as `Qt6;Qt5`. An event that
            was cut off within a text is not there.

        Raises:
            ToolError: The log cannot be read.
        """
        state = self._state()
        if state == self._before:
            return []
        (old, _), (new, _) = self._before, state
        # `cmake --fresh` writes the log anew, maybe with the same text; then all of
        # it is new, as it is when the log has become smaller.
        if len(new) > len(old):
            new = new.removeprefix(old)
        return _events(new.decode(errors="surrogateescape"))

    def _state(self) -> tuple[bytes, int]:
        try:
            return self._path.read_bytes(), self._path.stat().st_mtime_ns
        except FileNotFoundError:
            return b"", 0
        except OSError as error:
            raise _unusable("read", error) from error


def _unusable(action: str, error: OSError) -> ToolError:
    """Return the end of a command that could not use a file of a build folder."""
    return ToolError(
        f"cannot {action} {shown(error.filename)}: {error.strerror}; "
        "remove what is in its way, or allow reading and writing there",
        Status.WRONG,
    )


def _events(text: str) -> list[dict[str, str]]:
    # The log is YAML, but CMake writes it always in the same form, one key in a line.
    # Only the known fields are decoded: the lines of a text block can look like keys.
    events: list[dict[str, str]] = []
    outer = inner = ""
    for line in text.split("\n"):
        if line == _EVENT_START:
            events.append(dict.fromkeys(_EVENT_FIELDS, ""))
            outer = inner = ""
        elif events and (parts := _LOG_LINE.fullmatch(line)):
            depth, key, item = len(parts["indent"]), parts["key"], parts["item"]
            field = None
            if key and depth == _KEY_DEPTH:
                outer, inner = key, ""
                field = key if key in _EVENT_FIELDS else None
            elif key and depth == _SUBKEY_DEPTH:
                inner = key
                field = _FIELD_PATHS.get((outer, inner))
            elif item and depth == _ITEM_DEPTH and (outer, inner) == _NAMES_PATH:
                field = "names"
            if field is None:
                continue
            try:
                value = _scalar(item or parts["value"] or "")
            except ValueError:  # the log ends within a text, so within this event
                return events[:-1]
            if item:
                value = ";".join(filter(None, [events[-1]["names"], value]))
            events[-1][field] = value
    return events


def _scalar(text: str) -> str:
    return str(json.loads(text, strict=False)) if text.startswith('"') else text


def request_model(folder: Path) -> None:
    """Ask CMake to say in its next run what it has built.

    Args:
        folder: The build folder.

    Raises:
        ToolError: The query cannot be written.
    """
    query = folder / _API / "query" / _CLIENT
    try:
        query.mkdir(parents=True, exist_ok=True)
        for kind in (_CODE_MODEL, _CMAKE_FILES, _TOOLCHAINS):
            (query / kind).touch()
    except OSError as error:
        raise _unusable("write", error) from error


class Executable(NamedTuple):
    """A program of the project.

    Attributes:
        name: That of its target.
        path: The path of its file, absolute.
        is_installed: Whether it has a rule for the installation.
    """

    name: str
    path: Path
    is_installed: bool


class Compiler(NamedTuple):
    """A compiler of C or C++ of a build.

    Attributes:
        language: `C` or `CXX`.
        name: What CMake calls it, such as `GNU` or `Clang`.
        version: Its version; empty when CMake does not know it.
    """

    language: str
    name: str
    version: str


@dataclass(frozen=True)
class Model:
    """What CMake has generated.

    Attributes:
        build_type: The build type that counts; empty without one.
        generator: The name of the generator.
        several: Whether the folder has several configurations.
        flags: The flags and definitions of the compiler for a target and a language:
            one text for each of its compile groups, equal ones once.
        files: Every CMake file that the run has read.
        programs: The programs that have a file, in the order of the reply.
        compilers: The compilers of C and C++ that CMake can name; None when it says
            nothing about the compilers.
    """

    build_type: str
    generator: str
    several: bool
    flags: Mapping[tuple[str, str], tuple[str, ...]]
    files: tuple[Path, ...]
    programs: tuple[Executable, ...] = ()
    compilers: tuple[Compiler, ...] | None = None


def read_model(folder: Path) -> Model:
    """Read what CMake has answered to `request_model`.

    Args:
        folder: The build folder that CMake has configured.

    Returns:
        What CMake has generated.

    Raises:
        ToolError: There is no complete reply.
    """
    reply = folder / _API / "reply"
    try:
        # The newest index has the largest name.
        index = _read_json(max(reply.glob("index-*.json")))
        answers = index["reply"][_CLIENT]
        code = _read_json(reply / answers[_CODE_MODEL]["jsonFile"])
        inputs = _read_json(reply / answers[_CMAKE_FILES]["jsonFile"])
        configuration = code["configurations"][0]
        source = Path(inputs["paths"]["source"])
        generator = index["cmake"]["generator"]
        targets = [
            _read_json(reply / entry["jsonFile"]) for entry in configuration["targets"]
        ]
        return Model(
            build_type=configuration["name"],
            generator=generator["name"],
            several=generator["multiConfig"],
            flags=_flags(targets),
            files=tuple(source / entry["path"] for entry in inputs["inputs"]),
            programs=_programs(folder, targets),
            compilers=_compilers(reply, answers.get(_TOOLCHAINS, {})),
        )
    except (OSError, ValueError, KeyError, RecursionError) as error:
        raise ToolError(
            f"no reply of the file API of CMake in {shown(folder)}; "
            "run the command again"
        ) from error


def _flags(targets: list[Any]) -> dict[tuple[str, str], tuple[str, ...]]:
    # A dict as a set that keeps its order.
    flags: dict[tuple[str, str], dict[str, None]] = {}
    for target in targets:
        for group in target.get("compileGroups", []):
            # In the order of the command line, where a flag can undo a definition.
            parts = [f"-D{define['define']}" for define in group.get("defines", [])]
            fragments = group.get("compileCommandFragments", [])
            parts += [fragment["fragment"] for fragment in fragments]
            texts = flags.setdefault((target["name"], group["language"]), {})
            texts[" ".join(parts)] = None
    return {key: tuple(texts) for key, texts in flags.items()}


def _programs(folder: Path, targets: list[Any]) -> tuple[Executable, ...]:
    # A reply need not name a file, and without one there is nothing to start.
    return tuple(
        Executable(
            target["name"],
            folder / target["artifacts"][0]["path"],  # absolute outside of the folder
            is_installed="install" in target,
        )
        for target in targets
        if target["type"] == _EXECUTABLE and target.get("artifacts")
    )


def _compilers(reply: Path, answer: Any) -> tuple[Compiler, ...] | None:  # noqa: ANN401
    # A CMake that does not know the question answers with an error, or not at all.
    if "jsonFile" not in answer:
        return None
    return tuple(
        Compiler(
            entry["language"],
            entry["compiler"]["id"],
            entry["compiler"].get("version", ""),
        )
        for entry in _read_json(reply / answer["jsonFile"])["toolchains"]
        if entry["language"] in C_LANGUAGES and "id" in entry["compiler"]
    )


def _read_json(path: Path) -> Any:  # noqa: ANN401 - whatever the file holds
    return json.loads(path.read_bytes().decode(errors="surrogateescape"))


def is_generated(folder: Path) -> bool:
    """Whether a run of CMake has generated the build of this folder to its end.

    Raises:
        ToolError: The folder cannot be read.
    """
    try:
        return (folder / GENERATED).is_file()
    except OSError as error:
        raise unreadable(error) from error

"""What CMake leaves in a build folder."""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest

from devflow4qt.cmake import (
    Compiler,
    ConfigureLog,
    Executable,
    Model,
    is_generated,
    is_not_found,
    read_cache,
    read_model,
    request_model,
)
from devflow4qt.output import Status, ToolError
from devflow4qt.programs import Program
from tests.support import (
    ISOLATED,
    configure,
    fake_qt,
    not_as_root,
    write_project,
)

DATA = Path(__file__).parent / "data"
SAMPLE_LOG = (DATA / "configure-log.yaml").read_text(encoding="utf-8")


def event(kind: str, **fields: str) -> dict[str, str]:
    names = (
        "kind",
        "name",
        "variable",
        "found",
        "required",
        "version",
        "exact",
        "names",
    )
    return dict.fromkeys(names, "") | {"kind": kind} | fields


# The events of the sample.
SAMPLE_EVENTS = [
    event("find-v1", variable="CMAKE_CXX_COMPILER", found="false"),
    event("message-v1"),
    event(
        "find_package-v1",
        name="QT",
        found="/opt/qt/lib/cmake/Qt6/Qt6Config.cmake",
        required="optional",
        exact="false",
        names="Qt6;Qt5",
    ),
    event(
        "find_package-v1",
        name="Qt6",
        found="null",
        required="required_explicit",
        version="6.9",
        exact="false",
        names="Qt6",
    ),
]


def write_cache(folder: Path, content: bytes) -> dict[str, str]:
    (folder / "CMakeCache.txt").write_bytes(content)
    return read_cache(folder)


def test_read_cache(tmp_path: Path) -> None:
    assert write_cache(tmp_path, (DATA / "cache.txt").read_bytes()) == {
        "CMAKE_AR": "/usr/bin/ar",
        "CMAKE_BUILD_TYPE": "",
        "CMAKE_PREFIX_PATH": "/opt/qt;/opt/library",
        "Qt6_DIR": "/opt/qt/lib/cmake/Qt6",
        "Qt6Charts_DIR": "Qt6Charts_DIR-NOTFOUND",
        "CMAKE_HOME_DIRECTORY": "/project",
        "CMAKE_AR-ADVANCED": "1",
    }


def test_read_values_of_a_cache_that_are_not_plain(tmp_path: Path) -> None:
    content = (
        b'"a:b":STRING=quoted\n'
        b'"//c":STRING=no comment\n'
        b"EQUALS:STRING=a=b=c\n"
        b"EMPTY:STRING=\n"
        b"\n"
        b"no entry\n"
        b"SPACES:STRING=' padded '\n"
        b"QUOTE:STRING='\n"
        b"BREAK:STRING=one\x0ctwo\r\n"
        b"LATIN:PATH=/\xfc\n"
    )
    assert write_cache(tmp_path, content) == {
        "a:b": "quoted",
        "//c": "no comment",
        "EQUALS": "a=b=c",
        "EMPTY": "",
        "SPACES": " padded ",
        "QUOTE": "'",
        "BREAK": "one\x0ctwo",
        "LATIN": "/\udcfc",  # the bytes of the path, as `Path` holds them
    }


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("''", ""),
        ("'a'", "a"),
        ("'a", "'a"),
        ("a'", "a'"),
        ("$a'", "$a'"),
        ('"a"', '"a"'),
    ],
)
def test_only_quotes_at_both_ends_are_those_of_cmake(
    written: str, value: str, tmp_path: Path
) -> None:
    assert write_cache(tmp_path, f"A:STRING={written}\n".encode()) == {"A": value}


@pytest.mark.parametrize(
    ("value", "not_found"),
    [
        ("NOTFOUND", True),
        ("Qt6_DIR-NOTFOUND", True),
        ("/opt/NOTFOUND", False),
        ("/opt/my-qt", False),
        ("", False),
    ],
)
def test_what_says_that_nothing_was_found(value: str, not_found: bool) -> None:
    assert is_not_found(value) is not_found


def test_no_cache(tmp_path: Path) -> None:
    assert read_cache(tmp_path) == {}
    assert read_cache(tmp_path / "nowhere") == {}


@not_as_root
def test_a_cache_that_cannot_be_read(tmp_path: Path) -> None:
    cache = tmp_path / "CMakeCache.txt"
    cache.write_text("A:STRING=1\n", encoding="utf-8")
    cache.chmod(0)
    with pytest.raises(ToolError) as error:
        read_cache(tmp_path)
    assert error.value.status == Status.WRONG
    assert str(error.value) == (
        f"cannot read {cache}: Permission denied; allow reading it"
    )
    (tmp_path / "file").touch()
    assert read_cache(tmp_path / "file") == {}


def log_of(folder: Path) -> Path:
    path = folder / "CMakeFiles/CMakeConfigureLog.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as log:
        log.write(text)


def test_log_without_a_new_event(tmp_path: Path) -> None:
    assert ConfigureLog(tmp_path).events() == []
    log_of(tmp_path).write_text(SAMPLE_LOG, encoding="utf-8")
    assert ConfigureLog(tmp_path).events() == []


def test_log_that_was_not_there(tmp_path: Path) -> None:
    log = ConfigureLog(tmp_path)
    log_of(tmp_path).write_text(SAMPLE_LOG, encoding="utf-8")
    assert log.events() == SAMPLE_EVENTS


def test_log_gives_only_what_was_added(tmp_path: Path) -> None:
    log_of(tmp_path).write_text(SAMPLE_LOG, encoding="utf-8")
    log = ConfigureLog(tmp_path)
    append(log_of(tmp_path), '\n---\nevents:\n  -\n    kind: "message-v1"\n...\n')
    assert log.events() == [event("message-v1")]


def test_log_that_ends_within_an_event(tmp_path: Path) -> None:
    log = ConfigureLog(tmp_path)
    log_of(tmp_path).write_text(
        '\n---\nevents:\n  -\n    kind: "find-v1"\n    variable: "A\\"B"\n'
        "    found: false",
        encoding="utf-8",
    )
    assert log.events() == [event("find-v1", variable='A"B', found="false")]


def test_log_that_became_smaller(tmp_path: Path) -> None:
    log_of(tmp_path).write_text(SAMPLE_LOG * 2, encoding="utf-8")
    log = ConfigureLog(tmp_path)
    log_of(tmp_path).write_text(SAMPLE_LOG, encoding="utf-8")
    assert log.events() == SAMPLE_EVENTS


def test_log_that_was_replaced_by_the_same_text(tmp_path: Path) -> None:
    # `cmake --fresh` removes the log, and the same failure writes the same bytes.
    log_of(tmp_path).write_text(SAMPLE_LOG, encoding="utf-8")
    log = ConfigureLog(tmp_path)
    fresh = tmp_path / "fresh"
    fresh.write_text(SAMPLE_LOG, encoding="utf-8")
    os.utime(fresh, ns=(0, log_of(tmp_path).stat().st_mtime_ns + 1))
    fresh.replace(log_of(tmp_path))
    assert log.events() == SAMPLE_EVENTS


def test_log_with_the_text_of_a_message(tmp_path: Path) -> None:
    log = ConfigureLog(tmp_path)
    log_of(tmp_path).write_text(
        '\n---\nevents:\n  -\n    kind: "message-v1"\n    message: |\n'
        '      note: "foo" is deprecated\n'
        '      "bar" baz\n'
        '        - "one" of them\n'
        '  -\n    kind: "find_package-v1"\n    name: "Qt6"\n...\n',
        encoding="utf-8",
    )
    assert log.events() == [
        event("message-v1"),
        event("find_package-v1", name="Qt6"),
    ]


@pytest.mark.parametrize("whole", [0, 1, 2])
@pytest.mark.parametrize(
    "end",
    [
        '    kind: "find_package-v1"\n    name: "Qt',
        '    kind: "find_package-v1"\n    version_request:\n      version: "6',
        '    kind: "find_package-v1"\n    settings:\n      names:\n        - "Qt',
    ],
)
def test_log_that_was_cut_off_within_a_text(
    end: str, whole: int, tmp_path: Path
) -> None:
    log = ConfigureLog(tmp_path)
    before = '  -\n    kind: "message-v1"\n' * whole
    log_of(tmp_path).write_text(f"\n---\nevents:\n{before}  -\n{end}", encoding="utf-8")
    assert log.events() == [event("message-v1")] * whole


def test_log_that_was_read_in_the_middle_of_an_event(tmp_path: Path) -> None:
    """What is added to an event of before is no event of this run."""
    log_of(tmp_path).write_text(
        '\n---\nevents:\n  -\n    kind: "find_package-v1"\n', encoding="utf-8"
    )
    log = ConfigureLog(tmp_path)
    append(log_of(tmp_path), '    name: "Qt6"\n  -\n    kind: "message-v1"\n')
    assert log.events() == [event("message-v1")]


def test_a_deeper_key_is_not_a_field(tmp_path: Path) -> None:
    log = ConfigureLog(tmp_path)
    log_of(tmp_path).write_text(
        '\n---\nevents:\n  -\n    kind: "find_package-v1"\n'
        '    version_request:\n      version: "6.5"\n'
        '        version: "7"\n        exact: true\n'
        '    settings:\n      names:\n        - "Qt6"\n'
        '        required: "no name"\n',
        encoding="utf-8",
    )
    assert log.events() == [event("find_package-v1", version="6.5", names="Qt6")]


def a_file_for_the_folder(folder: Path) -> Path:
    (folder / "CMakeFiles").write_text("", encoding="utf-8")
    return folder / "CMakeFiles/CMakeConfigureLog.yaml"


def a_folder_for_the_log(folder: Path) -> Path:
    log_of(folder).mkdir()
    return log_of(folder)


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        (a_file_for_the_folder, "Not a directory"),
        (a_folder_for_the_log, "Is a directory"),
    ],
)
@pytest.mark.parametrize("when", ["before the run", "after the run"])
def test_something_in_the_way_of_the_log(
    damage: Callable[[Path], Path], reason: str, when: str, tmp_path: Path
) -> None:
    log = ConfigureLog(tmp_path) if when == "after the run" else None
    path = damage(tmp_path)
    read = log.events if log else partial(ConfigureLog, tmp_path)
    with pytest.raises(ToolError) as raised:
        read()
    assert raised.value.status == Status.WRONG
    assert str(raised.value) == (
        f"cannot read {path}: {reason}; "
        "remove what is in its way, or allow reading and writing there"
    )


def test_log_of_cmake(programs: dict[str, Program], tmp_path: Path) -> None:
    # The suffix is a list beside the names, which does not belong to them.
    body = ISOLATED + "find_package(Qt6 6.9 REQUIRED PATH_SUFFIXES kit)\n"
    project = write_project(tmp_path, body)
    missing = event(
        "find_package-v1",
        name="Qt6",
        found="null",
        required="required_explicit",
        version="6.9",
        exact="false",
        names="Qt6",
    )
    log = ConfigureLog(project / "build")
    assert configure(programs, project).returncode == 1
    assert [e for e in log.events() if e["name"] == "Qt6"] == [missing]
    log = ConfigureLog(project / "build")
    assert configure(programs, project, "--fresh").returncode == 1
    assert [e for e in log.events() if e["name"] == "Qt6"] == [missing]


def test_request_model(tmp_path: Path) -> None:
    request_model(tmp_path)
    request_model(tmp_path)
    query = tmp_path / ".cmake/api/v1/query/client-devflow4qt"
    assert sorted(path.name for path in query.iterdir()) == [
        "cmakeFiles-v1",
        "codemodel-v2",
        "toolchains-v1",
    ]


@pytest.mark.parametrize(
    ("file", "named", "reason"),
    [
        (".cmake", ".cmake/api/v1/query/client-devflow4qt", "Not a directory"),
        (
            ".cmake/api/v1/query/client-devflow4qt",
            ".cmake/api/v1/query/client-devflow4qt",
            "File exists",
        ),
    ],
)
def test_something_in_the_way_of_the_query(
    file: str, named: str, reason: str, tmp_path: Path
) -> None:
    (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / file).write_text("", encoding="utf-8")
    with pytest.raises(ToolError) as raised:
        request_model(tmp_path)
    assert raised.value.status == Status.WRONG
    assert str(raised.value) == (
        f"cannot write {tmp_path / named}: {reason}; "
        "remove what is in its way, or allow reading and writing there"
    )


@not_as_root
@pytest.mark.parametrize(
    ("closed", "named"),
    [
        (".", ".cmake"),
        (
            ".cmake/api/v1/query/client-devflow4qt",
            ".cmake/api/v1/query/client-devflow4qt/codemodel-v2",
        ),
    ],
)
def test_no_right_to_write_the_query(closed: str, named: str, tmp_path: Path) -> None:
    (tmp_path / closed).mkdir(parents=True, exist_ok=True)
    (tmp_path / closed).chmod(0o500)
    try:
        with pytest.raises(ToolError) as raised:
            request_model(tmp_path)
    finally:
        (tmp_path / closed).chmod(0o700)
    assert raised.value.status == Status.WRONG
    assert str(raised.value) == (
        f"cannot write {tmp_path / named}: Permission denied; "
        "remove what is in its way, or allow reading and writing there"
    )


def sample_reply(folder: Path) -> Path:
    reply = folder / ".cmake/api/v1/reply"
    shutil.copytree(DATA / "reply", reply)
    return reply


def test_model(tmp_path: Path) -> None:
    sample_reply(tmp_path)
    assert read_model(tmp_path) == Model(
        build_type="",
        generator="Unix Makefiles",
        several=False,
        flags={
            ("app", "CXX"): ('-DAPP_NAME="demo" -fsanitize=address',),
            ("core", "C"): ("-Wall",),
            ("core", "CXX"): ("-fsanitize=address -Wall",),
        },
        files=(
            Path("/project/CMakeLists.txt"),
            Path("/cmake/share/cmake-4.4/Modules/CMakeSystemSpecificInitialize.cmake"),
            Path("/project/build/dev/CMakeFiles/4.4.5/CMakeSystem.cmake"),
        ),
        # From the folder that is read, and only of the kind of a program.
        programs=(Executable("app", tmp_path / "bin/demo app", is_installed=True),),
    )


@pytest.mark.parametrize(
    ("artifacts", "path"),
    [
        pytest.param(None, None, id="no artifacts"),
        pytest.param([], None, id="an empty list"),
        pytest.param(["app", "app.map"], "app", id="the first of several"),
        pytest.param(["/elsewhere/app"], "/elsewhere/app", id="outside of the folder"),
    ],
)
def test_the_file_of_a_program(
    artifacts: list[str] | None, path: str | None, tmp_path: Path
) -> None:
    reply = sample_reply(tmp_path)
    target: dict[str, object] = {"name": "app", "type": "EXECUTABLE"}
    if artifacts is not None:
        target["artifacts"] = [{"path": artifact} for artifact in artifacts]
    next(reply.glob("target-app-*.json")).write_text(
        json.dumps(target), encoding="utf-8"
    )
    expected = []
    if path is not None:
        expected.append(Executable("app", tmp_path / path, is_installed=False))
    assert read_model(tmp_path).programs == tuple(expected)


def test_the_flags_of_each_compile_group(tmp_path: Path) -> None:
    reply = sample_reply(tmp_path)
    path = next(reply.glob("target-app-*.json"))
    target = json.loads(path.read_text(encoding="utf-8"))
    checked = {
        "language": "CXX",
        "compileCommandFragments": [{"fragment": "-fsanitize=address"}],
        "defines": [{"define": "A"}],
    }
    unchecked = {"language": "CXX"}
    target["compileGroups"] = [checked, unchecked, checked]
    path.write_text(json.dumps(target), encoding="utf-8")
    assert read_model(tmp_path).flags["app", "CXX"] == ("-DA -fsanitize=address", "")


def test_the_newest_reply_counts(tmp_path: Path) -> None:
    reply = sample_reply(tmp_path)
    index = json.loads(next(reply.glob("index-*.json")).read_text(encoding="utf-8"))
    index["cmake"]["generator"]["name"] = "Ninja"
    newer = reply / "index-9999-01-01T00-00-00-0000.json"
    newer.write_text(json.dumps(index), encoding="utf-8")
    assert read_model(tmp_path).generator == "Ninja"


def toolchains(folder: Path, answer: object) -> None:
    """Add an answer about the compilers to the sample reply of a folder."""
    reply = sample_reply(folder)
    path = next(reply.glob("index-*.json"))
    index = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(answer, list):
        data = {"kind": "toolchains", "toolchains": answer}
        (reply / "toolchains.json").write_text(json.dumps(data), encoding="utf-8")
        answer = {"jsonFile": "toolchains.json"}
    index["reply"]["client-devflow4qt"]["toolchains-v1"] = answer
    path.write_text(json.dumps(index), encoding="utf-8")


def test_the_compilers(tmp_path: Path) -> None:
    """Only those of C and C++ that CMake can name."""
    toolchains(
        tmp_path,
        [
            {"language": "ASM", "compiler": {"id": "GNU", "version": "13.3.0"}},
            {"language": "C", "compiler": {"id": "Clang", "version": "18.1.3"}},
            {"language": "CXX", "compiler": {"id": "Other"}},
            {"language": "CXX", "compiler": {"implicit": {}}},
        ],
    )
    assert read_model(tmp_path).compilers == (
        Compiler("C", "Clang", "18.1.3"),
        Compiler("CXX", "Other", ""),
    )


@pytest.mark.parametrize(
    "answer",
    [None, {"error": "unknown request kind 'toolchains'"}],
    ids=["no answer", "an error"],
)
def test_cmake_says_nothing_about_compilers(answer: object, tmp_path: Path) -> None:
    if answer is None:
        sample_reply(tmp_path)
    else:
        toolchains(tmp_path, answer)
    assert read_model(tmp_path).compilers is None


@pytest.mark.parametrize("languages", ["C CXX", "NONE"])
def test_the_compilers_of_cmake(
    languages: str, programs: dict[str, Program], tmp_path: Path
) -> None:
    said = (
        'file(WRITE "${CMAKE_BINARY_DIR}/compilers"\n'
        '    "C;${CMAKE_C_COMPILER_ID};${CMAKE_C_COMPILER_VERSION}\\n"\n'
        '    "CXX;${CMAKE_CXX_COMPILER_ID};${CMAKE_CXX_COMPILER_VERSION}\\n")\n'
    )
    project = write_project(tmp_path / "project", said, languages=languages)
    build = project / "build"
    request_model(build)
    run = configure(programs, project)
    assert run.returncode == 0, run.stderr
    lines = (build / "compilers").read_text(encoding="utf-8").splitlines()
    expected = tuple(
        Compiler(*line.split(";")) for line in lines if languages != "NONE"
    )
    assert read_model(build).compilers == expected


@pytest.mark.parametrize(
    "damage",
    [
        "no folder",
        "no index",
        "no answer",
        "no file",
        "no JSON",
        "too deep",
        "an error",
    ],
)
def test_no_reply(damage: str, tmp_path: Path) -> None:
    if damage != "no folder":
        reply = sample_reply(tmp_path)
        index = next(reply.glob("index-*.json"))
        if damage == "no index":
            index.unlink()
        elif damage == "no answer":
            index.write_text('{"reply": {}}', encoding="utf-8")
        elif damage == "no file":
            next(reply.glob("codemodel-*.json")).unlink()
        elif damage == "no JSON":
            index.write_text("{", encoding="utf-8")
        elif damage == "too deep":
            index.write_text("[" * 200_000, encoding="utf-8")
        else:
            text = index.read_text(encoding="utf-8")
            data = json.loads(text)
            data["reply"]["client-devflow4qt"]["codemodel-v2"] = {"error": "unknown"}
            index.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ToolError) as raised:
        read_model(tmp_path)
    assert raised.value.status == Status.FAILED
    assert str(raised.value) == (
        f"no reply of the file API of CMake in {tmp_path}; run the command again"
    )


def test_a_message_about_a_reply_stays_one_line(tmp_path: Path) -> None:
    folder = tmp_path / "a\nb"
    with pytest.raises(ToolError) as raised:
        read_model(folder)
    assert str(raised.value) == (
        f"no reply of the file API of CMake in {str(folder)!r}; run the command again"
    )


@pytest.mark.parametrize(
    ("generator", "several"), [("Unix Makefiles", False), ("Ninja Multi-Config", True)]
)
def test_model_of_cmake(
    generator: str, several: bool, programs: dict[str, Program], tmp_path: Path
) -> None:
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    body = ISOLATED + "find_package(Qt6 REQUIRED COMPONENTS Core)\n"
    project = write_project(tmp_path / "project", body)
    build = project / "build"
    request_model(build)
    run = configure(programs, project, "-G", generator, f"-DCMAKE_PREFIX_PATH={qt}")
    assert run.returncode == 0, run.stderr
    model = read_model(build)
    assert (model.generator, model.several, model.flags) == (generator, several, {})
    assert project / "CMakeLists.txt" in model.files
    assert qt / "lib/cmake/Qt6/Qt6Config.cmake" in model.files
    assert qt / "lib/cmake/Qt6Core/Qt6CoreConfig.cmake" in model.files
    assert is_generated(build)


def test_programs_of_cmake(programs: dict[str, Program], tmp_path: Path) -> None:
    body = """\
add_library(core STATIC main.c)
add_executable(rare EXCLUDE_FROM_ALL main.c)
add_executable(gui main.c)
set_target_properties(gui PROPERTIES
    OUTPUT_NAME "My Player" RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/own")
add_executable(app main.c)
add_executable(outside main.c)
set_target_properties(outside PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/bin")
add_executable(demo::alias ALIAS app)
add_executable(imported IMPORTED GLOBAL)
set_target_properties(imported PROPERTIES IMPORTED_LOCATION "${CMAKE_COMMAND}")
add_custom_target(docs)
install(TARGETS app)
"""
    project = write_project(
        tmp_path / "demo",
        ISOLATED + body,
        languages="C",
        files={"main.c": "int main(void) { return 0; }\n"},
    )
    build = project / "build"
    request_model(build)
    run = configure(programs, project, "-G", "Ninja")
    assert run.returncode == 0, run.stderr
    found = read_model(build).programs
    assert found == (
        Executable("app", build / "app", is_installed=True),
        Executable("gui", build / "own/My Player", is_installed=False),
        Executable("outside", project / "bin/outside", is_installed=False),
        Executable("rare", build / "rare", is_installed=False),
    )
    making: list[str | Path] = [programs["cmake"].path, "--build", build]
    making += ["--target", "all", "rare"]
    ninja = programs["ninja"].path.parent
    env = {**os.environ, "PATH": f"{ninja}{os.pathsep}{os.environ['PATH']}"}
    subprocess.run(making, env=env, capture_output=True, check=True)
    assert all(program.path.is_file() for program in found)


@not_as_root
def test_whether_generated_cannot_be_seen(tmp_path: Path) -> None:
    (tmp_path / "CMakeFiles").mkdir()
    (tmp_path / "CMakeFiles").chmod(0)
    try:
        with pytest.raises(ToolError) as raised:
            is_generated(tmp_path)
    finally:
        (tmp_path / "CMakeFiles").chmod(0o700)
    assert raised.value.status == Status.WRONG
    assert str(raised.value) == (
        f"cannot read {tmp_path / 'CMakeFiles/TargetDirectories.txt'}: "
        "Permission denied; allow reading it"
    )


def test_is_generated(tmp_path: Path) -> None:
    (tmp_path / "CMakeFiles").mkdir()
    (tmp_path / "CMakeCache.txt").touch()
    assert not is_generated(tmp_path)
    (tmp_path / "CMakeFiles/TargetDirectories.txt").touch()
    assert is_generated(tmp_path)

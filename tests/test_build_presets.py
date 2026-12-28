"""The command `build` with the presets of a project, started as a user starts it."""

import shlex
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import read_cache
from devflow4qt.programs import Program
from devflow4qt.record import Record, read_record
from tests.support import (
    BROKEN,
    ISOLATED,
    PREFIXES,
    STEP,
    Result,
    cmake_lines,
    fake_qt,
    notices,
    paste,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

TOKEN: Final = "token-of-the-caller"
# A build step that writes a variable into the file `kind` in the build folder.
STEP_WITH_KIND: Final = """\
add_custom_target(step ALL COMMAND sh -c "printenv KIND > kind || true" VERBATIM)
"""
RUN_PATH: Final = "-DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON"
CANNOT_READ: Final = (
    "devflow4qt: CMake cannot read the presets of the project; "
    "correct what it reports above"
)


def configure_line(programs: Mapping[str, Program], options: str) -> str:
    """Return the line that configures with a preset, for a caller without variables."""
    return (
        "env CMAKE_GENERATOR=Ninja "
        f"CMAKE_PROGRAM_PATH={programs['ninja'].path.parent} "
        f"{programs['cmake'].path} {options}"
    )


def of_the_tool(programs: Mapping[str, Program]) -> str:
    """Return the line that configures the build `dev` of the tool in a new folder."""
    return (
        f"{programs['cmake'].path} -B build/dev -G Ninja "
        f"-DCMAKE_MAKE_PROGRAM={programs['ninja'].path} "
        f"-DCMAKE_BUILD_TYPE=Debug {RUN_PATH}"
    )


@pytest.mark.scenario("build", "Preset of the project")
def test_a_preset_of_the_project(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "work/demo", STEP)
    write_presets(
        project,
        {
            "name": "base",
            "hidden": True,
            "binaryDir": "${sourceParentDir}/out/$env{KIND}/${presetName}",
        },
        file="cmake/base.json",
    )
    write_presets(
        project,
        {
            "name": "mine",
            "inherits": "base",
            "environment": {"KIND": "it's ü"},
            "cacheVariables": {"CMAKE_BUILD_TYPE": "MinSizeRel", "DEMO": "a b"},
        },
        file="CMakeUserPresets.json",
        include=["cmake/base.json"],
    )
    folder = tmp_path / "work/out/it's ü/mine"
    for options in (f" {RUN_PATH}", ""):
        result = tool("build", "--preset", "mine", "--verbose", cwd=project)
        assert (result.status, result.last) == (
            0,
            f"devflow4qt: built {folder} (MinSizeRel) without Qt 6",
        )
        place = shlex.quote(str(folder))
        assert cmake_lines(result.err) == [
            configure_line(programs, f"--preset mine -B {place}{options}"),
            f"""env KIND='it'"'"'s ü' {programs["cmake"].path} --build {place}""",
        ]
    assert (folder / "built").exists()
    assert read_cache(folder)["DEMO"] == "a b"
    assert not (project / "build").exists()
    assert read_record(folder) == Record(project, accepted=True)


@pytest.mark.scenario("build", "Variable of a preset")
def test_a_variable_of_a_preset(tool: Tool, tmp_path: Path) -> None:
    body = """\
add_custom_target(step ALL COMMAND sh -c "echo kind: $KIND" VERBATIM)
"""
    project = write_project(tmp_path / "demo", body)
    write_presets(project, {"name": "dev", "environment": {"KIND": "of the preset"}})
    result = tool("build", cwd=project, env={"KIND": "of the caller"})
    assert result.status == 0
    assert "kind: of the preset" in result.out.splitlines()


@pytest.mark.parametrize("option", ["--verbose", "--jobs=2"])
@pytest.mark.scenario("build", "Secret in a preset")
def test_a_secret_in_a_preset(option: str, tool: Tool, tmp_path: Path) -> None:
    body = """\
add_custom_target(step ALL COMMAND sh -c "printenv API_TOKEN > got" VERBATIM)
"""
    project = write_project(tmp_path / "demo", body)
    write_presets(
        project, {"name": "dev", "environment": {"API_TOKEN": "$penv{CI_TOKEN}"}}
    )
    env = {"CI_TOKEN": TOKEN}
    result = tool("build", option, cwd=project, env=env)
    assert result.status == 0
    got = project / "build/dev/got"
    assert got.read_text(encoding="utf-8") == f"{TOKEN}\n"
    assert TOKEN not in result.out + result.err
    line = cmake_lines(result.err)[-1]
    assert line.startswith('env API_TOKEN="$CI_TOKEN" ')
    got.unlink()
    paste([line], project, env)
    assert got.read_text(encoding="utf-8") == f"{TOKEN}\n"


def test_a_secret_in_a_failure(tool: Tool, tmp_path: Path) -> None:
    """None of the ways to fail with a preset shows a value of its environment."""
    environment = {"API_TOKEN": "$penv{CI_TOKEN}"}
    project = write_project(tmp_path / "demo", BROKEN)

    def fail(name: str) -> Result:
        result = tool("build", f"--preset={name}", "--verbose", cwd=project, env=env)
        assert result.status != 0
        assert TOKEN not in result.out + result.err
        return result

    env = {"CI_TOKEN": TOKEN, "CI": "true"}
    condition = {"type": "equals", "lhs": "$penv{CI}", "rhs": "true"}
    write_presets(
        project,
        {"name": "broken", "environment": environment},
        {"name": "-x", "environment": environment},
        {"name": "a/b", "environment": environment},
        {"name": "source", "environment": environment, "binaryDir": "${sourceDir}"},
        {"name": "ci", "environment": environment, "condition": condition},
        {
            "name": "several",
            "environment": environment,
            "generator": "Ninja Multi-Config",
        },
    )
    for name in ("broken", "-x", "a/b", "source", "ci", "none"):
        fail(name)
    write_project(project, STEP)
    assert '"$CI_TOKEN"' in fail("several").last
    write_project(project, "add_custom_target(step ALL COMMAND false)\n")
    for name in ("broken", "ci"):
        assert "FAILED" in fail(name).out
    write_presets(
        project, {"name": "dev", "environment": {**environment, "A": "$env{A}"}}
    )
    fail("dev")


@pytest.mark.scenario("build", "Uncertain variable of a preset")
def test_a_value_that_cannot_be_shown(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP_WITH_KIND)
    write_presets(
        project,
        {
            "name": "mine",
            "condition": {"type": "equals", "lhs": "$penv{CI}", "rhs": "true"},
            "environment": {"KIND": "$penv{CI}!", "OTHER": "abc", "EMPTY": ""},
        },
    )
    result = tool(
        "build", "--preset", "mine", "--verbose", cwd=project, env={"CI": "true"}
    )
    assert result.status == 0
    assert notices(result.err) == [
        "the printed commands of CMake, CTest and clang-tidy that follow the one for "
        "configuring leave out KIND, OTHER of the preset 'mine', because it is not certain which "
        "variables of the caller are in the values; set them yourself when you paste one"
    ]
    assert cmake_lines(result.err)[1].startswith("env EMPTY= /")
    assert (project / "build/mine/kind").read_text(encoding="utf-8") == "true!\n"


def test_an_internal_variable_of_a_preset(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """It counts as any other one: for the settings of the tool, and as a name of a Qt."""
    old, new = (fake_qt(tmp_path / f"qt/{n}", n) for n in ("6.8.3", "6.10.1"))
    search = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n"
    project = write_project(tmp_path / "demo", search + STEP)
    values = {"CMAKE_INSTALL_RPATH_USE_LINK_PATH": "OFF", PREFIXES: str(old)}
    internal = {
        name: {"type": "INTERNAL", "value": value} for name, value in values.items()
    }
    write_presets(project, {"name": "dev", "cacheVariables": internal})
    refused = tool("build", cwd=project, env={"Qt6_ROOT": str(new)})
    assert refused.status == 1
    assert "because the variable Qt6_ROOT of the caller leads to it" in refused.last
    result = tool("build", "--verbose", cwd=project)
    assert result.last.endswith(f" with Qt 6.8.3 in {old}")
    line = configure_line(programs, "--fresh --preset dev -B build/dev")
    assert cmake_lines(result.err)[0] == line
    assert read_cache(project / "build/dev").items() >= values.items()


@pytest.mark.parametrize("where", ["environment", "cacheVariables"])
@pytest.mark.parametrize("names", [("FILE",), ("FILE", "PYTHON", "NAME_0", "VALUE_0")])
@pytest.mark.scenario("build", "Question about a preset")
def test_a_preset_with_the_names_of_the_question(
    *, where: str, names: tuple[str, ...], tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    file = tmp_path / "notes.txt"
    file.write_text("of the user", encoding="utf-8")
    variables = {f"DEVFLOW4QT_ASK_{name}": str(file) for name in names}
    write_presets(project, {"name": "mine", where: variables})
    for options in (["--dry-run"], []):
        result = tool("build", "--preset", "mine", *options, cwd=project)
        assert file.read_text(encoding="utf-8") == "of the user"
        assert result.status == 0
    assert result.last == "devflow4qt: built build/mine (no build type) without Qt 6"


@pytest.mark.scenario("build", "Preset with a name of the tool")
def test_a_preset_with_a_name_of_the_tool(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP, languages="CXX")
    write_presets(
        project, {"name": "dev", "cacheVariables": {"CMAKE_BUILD_TYPE": "Release"}}
    )
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/dev (Release) without Qt 6",
    )
    assert cmake_lines(result.err) == [
        configure_line(programs, f"--preset dev -B build/dev {RUN_PATH}"),
        f"{programs['cmake'].path} --build build/dev",
    ]
    cache = read_cache(project / "build/dev")
    assert (cache["CMAKE_GENERATOR"], cache["CMAKE_MAKE_PROGRAM"]) == (
        "Ninja",
        str(programs["ninja"].path),
    )


def test_a_preset_without_a_build_type(tool: Tool, tmp_path: Path) -> None:
    """The preset counts as it is, not together with the build of the tool."""
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, {"name": "release"})
    result = tool("build", "--preset", "release", cwd=project)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/release (no build type) without Qt 6",
    )


@pytest.mark.scenario("build", "Preset for another system")
def test_a_preset_for_another_system(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(
        project, {"name": "dev", "condition": False, "binaryDir": "${sourceDir}/out"}
    )
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/dev (Debug) without Qt 6",
    )
    assert cmake_lines(result.err)[0] == of_the_tool(programs)
    assert notices(result.err) == []
    assert not (project / "out").exists()


@pytest.mark.scenario("build", "Presets without dev")
def test_presets_without_dev(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(
        project,
        {"name": "one", "displayName": "The first"},
        {"name": "hidden", "hidden": True},
        {"name": "number two", "displayName": "\u001b[31mred"},
    )
    result = tool("build", "--verbose", cwd=project)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built build/dev (Debug) without Qt 6",
    )
    assert cmake_lines(result.err)[0] == of_the_tool(programs)
    assert notices(result.err) == [
        "no preset of the project is named dev, so this is the build dev that the tool "
        "defines, a Debug build; "
        """choose a preset with --preset: "one" - The first, '"number two" - \\x1b[31mred'"""
    ]
    release = tool("build", "--preset", "release", cwd=project)
    assert (release.status, notices(release.err)) == (0, [])


@pytest.mark.scenario("build", "Changed preset")
def test_a_changed_preset(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    for build_type in ("Debug", "Release"):
        write_presets(
            project,
            {
                "name": "mine",
                "binaryDir": "${sourceDir}/out",
                "cacheVariables": {"CMAKE_BUILD_TYPE": build_type},
            },
        )
        result = tool("build", "--preset", "mine", cwd=project)
        assert (result.status, result.last) == (
            0,
            f"devflow4qt: built out ({build_type}) without Qt 6",
        )
    assert not (project / "build").exists()


@pytest.mark.parametrize("name", ["none", "hidden", "off", ""])
@pytest.mark.scenario("build", "Unknown name")
def test_an_unknown_name(name: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(
        project,
        {"name": "one", "displayName": "The first"},
        {"name": "hidden", "hidden": True},
        {"name": "off", "condition": False},
        {"name": "two"},
    )
    result = tool("build", "--preset", name, cwd=project)
    assert (result.status, result.err) == (
        2,
        f"devflow4qt: there is no build {name!r}; choose one of dev, release, asan, "
        'or a preset of the project: "one" - The first, "two"\n',
    )
    assert not (project / "build").exists()


@pytest.mark.parametrize("name", ["dev", "release", "mine"])
@pytest.mark.scenario("build", "Presets that CMake refuses")
def test_presets_that_cmake_refuses(name: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, {"name": "mine", "inherits": "no such"})
    result = tool("build", "--preset", name, cwd=project)
    assert (result.status, result.last) == (2, CANNOT_READ)
    assert 'Could not find inherited preset "no such"' in result.err
    assert not (project / "build").exists()


@pytest.mark.scenario("build", "Several configurations")
def test_several_configurations(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP_WITH_KIND)
    write_presets(
        project,
        {
            "name": "several",
            "generator": "Ninja Multi-Config",
            "environment": {"KIND": "x y"},
        },
    )
    plain = (
        f"env KIND='x y' {programs['cmake'].path} --build build/several --config Debug"
    )
    for fresh in ("", "--fresh "):
        result = tool("build", "--preset", "several", "--verbose", cwd=project)
        assert (result.status, result.last) == (
            2,
            "devflow4qt: build/several has several configurations, which this command "
            "does not build; choose another preset, or build one of them with CMake: "
            f"{plain}",
        )
        assert cmake_lines(result.err) == [
            configure_line(
                programs, f"{fresh}--preset several -B build/several {RUN_PATH}"
            )
        ]
    kind = project / "build/several/kind"
    assert not kind.exists()
    paste([plain], project)
    assert kind.read_text(encoding="utf-8") == "x y\n"
    write_presets(project, {"name": "several"})  # the folder is still new
    result = tool("build", "--preset", "several", cwd=project)
    assert result.status == 0


def test_a_folder_of_plain_cmake_with_several_configurations(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    options = "-B build/dev -G 'Ninja Multi-Config' -DX=1"
    paste([configure_line(programs, options)], project)
    for _ in range(2):
        result = tool("build", "--verbose", cwd=project)
        assert result.status == 2
        assert "build/dev has several configurations" in result.last
        assert cmake_lines(result.err) == [f"{programs['cmake'].path} -B build/dev"]
    assert read_cache(project / "build/dev")["X"] == "1"


def test_the_same_folder_in_every_run(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    body = f"find_program(OF_THE_CALLER my-program)\n{STEP}"
    project = write_project(
        tmp_path / "demo", body, files={"../opt/my-program": "#!/bin/sh\n"}
    )
    opt = tmp_path / "opt"
    (opt / "my-program").chmod(0o755)
    generator = "$penv{CMAKE_GENERATOR}"
    write_presets(
        project,
        {
            "name": "mine",
            "binaryDir": f"${{sourceDir}}/out/{generator}",
            "condition": {"type": "equals", "lhs": generator, "rhs": "Ninja"},
        },
    )
    env = {"CMAKE_PROGRAM_PATH": str(opt)}
    for options in (f" {RUN_PATH}", ""):
        result = tool("build", "--preset", "mine", "--verbose", cwd=project, env=env)
        assert (result.status, result.last) == (
            0,
            "devflow4qt: built out/Ninja (no build type) without Qt 6",
        )
        assert cmake_lines(result.err)[0] == (
            "env CMAKE_GENERATOR=Ninja "
            f'CMAKE_PROGRAM_PATH={programs["ninja"].path.parent}:"$CMAKE_PROGRAM_PATH" '
            f"{programs['cmake'].path} --preset mine -B out/Ninja{options}"
        )
    cache = read_cache(project / "out/Ninja")
    assert (cache["CMAKE_MAKE_PROGRAM"], cache["OF_THE_CALLER"]) == (
        str(programs["ninja"].path),
        str(opt / "my-program"),
    )


@pytest.mark.parametrize(
    ("preset", "caller", "expected"),
    [
        ({}, "", "Ninja"),
        ({}, "Unix Makefiles", "Unix Makefiles"),
        ({"generator": "Unix Makefiles"}, "", "Unix Makefiles"),
        ({"generator": "Ninja"}, "Unix Makefiles", "Ninja"),
    ],
)
def test_the_generator_of_a_preset(
    preset: dict[str, object],
    caller: str,
    expected: str,
    tool: Tool,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, {"name": "mine", **preset})
    env = {"CMAKE_GENERATOR": caller}
    result = tool("build", "--preset", "mine", cwd=project, env=env)
    assert result.status == 0
    assert read_cache(project / "build/mine")["CMAKE_GENERATOR"] == expected
    line = cmake_lines(result.err)[0]
    assert line.startswith("env CMAKE_GENERATOR=Ninja ") is not bool(caller)


@pytest.mark.parametrize(
    ("value", "options", "expected"),
    [("OFF", [], "OFF"), ("", [], "ON"), ("OFF", [RUN_PATH], "ON")],
)
def test_a_value_of_a_preset_counts_like_an_option(
    value: str, options: list[str], expected: str, tool: Tool, tmp_path: Path
) -> None:
    name = "CMAKE_INSTALL_RPATH_USE_LINK_PATH"
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, {"name": "mine", "cacheVariables": {name: value}})
    result = tool("build", "--preset", "mine", *options, cwd=project)
    assert result.status == 0
    assert (RUN_PATH in cmake_lines(result.err)[0]) is (expected == "ON")
    assert read_cache(project / "build/mine")[name] == expected


def test_a_retry_with_a_preset(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    values = {"A": "1", "B": "1", "E": ""}
    write_presets(project, {"name": "mine", "cacheVariables": values})
    options = ["-DA=2", "-DB=2", "-DC=2", "-DE=2", "-DD:STRING=2 x"]
    assert tool("build", "--preset", "mine", *options, cwd=project).status == 1
    dry = tool("build", "--preset", "mine", "-DB=3", "--dry-run", cwd=project)
    # A run that fails again changes nothing of it.
    for body, status in ((BROKEN, 1), (STEP, 0)):
        write_project(project, body)
        result = tool("build", "--preset", "mine", "-DB=3", "--verbose", cwd=project)
        assert result.status == status
        line = f"--fresh --preset mine -B build/mine {RUN_PATH}"
        assert cmake_lines(result.err)[0] == configure_line(
            programs, f"{line} -DC=2 '-DD:STRING=2 x' -DB=3"
        )
        assert notices(result.err) == [
            "the run before did not finish configuring, so its -DC=2 and "
            "'-DD:STRING=2 x' count again",
            "-DB counts for this run only, because the preset 'mine' sets it in every "
            "run",
        ]
        assert notices(dry.err)[:2] == notices(result.err)
    cache = read_cache(project / "build/mine")
    assert [cache[name] for name in "ABCDE"] == ["1", "3", "2", "2 x", ""]
    again = tool("build", "--preset", "mine", cwd=project)
    assert (again.status, notices(again.err)) == (0, [])
    cache = read_cache(project / "build/mine")
    assert [cache[name] for name in "ABCDE"] == ["1", "1", "2", "2 x", ""]


@pytest.mark.scenario("build", "Options of a failed run")
def test_the_options_of_a_failed_run(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", BROKEN)
    write_presets(project, {"name": "mine", "cacheVariables": {"A": "1"}})
    options = ["--preset", "mine"]
    assert tool("build", *options, "-DA=2", "-DB=2", cwd=project).status == 1
    write_project(project, STEP)
    result = tool("build", *options, cwd=project)
    assert result.status == 0
    cache = read_cache(project / "build/mine")
    assert (cache["A"], cache["B"]) == ("1", "2")
    assert notices(result.err) == [
        "the run before did not finish configuring, so its -DB=2 counts again"
    ]


@pytest.mark.scenario("build", "Variable that a preset sets too")
def test_variables_that_a_preset_sets_too(tool: Tool, tmp_path: Path) -> None:
    """Those with the value of the preset and those that it does not set stay as given."""
    project = write_project(tmp_path / "demo", STEP)
    variables = {"A": "1", "B": {"type": "STRING", "value": "1"}, "C": "1", "D": None}
    write_presets(project, {"name": "mine", "cacheVariables": variables})
    begin = ("build", "--preset", "mine")
    because = "count for this run only, because the preset 'mine' sets"
    both = f"-DB and -DA {because} them in every run"
    one = "-DB counts for this run only, because the preset 'mine' sets it in every run"
    given = ("-DB:STRING=2", "-DA=3", "-DA=2", "-DC=1", "-DD=2", "-DE=2")
    for options, said, values in (
        ((*given, "--dry-run"), [both], None),
        (given, [both], "22122"),
        ((), [], "11122"),
        (("-DB=2",), [one], "12122"),
    ):
        result = tool(*begin, *options, cwd=project)
        assert result.status == 0
        assert [
            text for text in notices(result.err) if "only a real" not in text
        ] == said
        cache = read_cache(project / "build/mine")
        assert "".join(cache.get(name, "") for name in "ABCDE") == (values or "")


def test_a_ninja_that_is_gone_in_the_folder_of_a_preset(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, {"name": "mine"})
    assert tool("build", "--preset", "mine", cwd=project).status == 0
    ninja = str(programs["ninja"].path)
    cache = project / "build/mine/CMakeCache.txt"
    text = cache.read_text(encoding="utf-8").replace(ninja, "/gone/ninja")
    cache.write_text(text, encoding="utf-8")
    result = tool("build", "--preset", "mine", "--verbose", cwd=project)
    assert result.status == 0
    assert cmake_lines(result.err)[0] == configure_line(
        programs, f"--preset mine -B build/mine -DCMAKE_MAKE_PROGRAM={ninja}"
    )


def test_another_ninja_of_a_preset(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """The one of the cache is gone, but that of the preset is there, so it stays."""
    project = write_project(tmp_path / "demo", STEP)
    ninja = programs["ninja"].path
    for version in ("1", "2"):
        folder = tmp_path / version
        folder.mkdir()
        (folder / "ninja").symlink_to(ninja)
        variables = {"CMAKE_MAKE_PROGRAM": str(folder / "ninja")}
        write_presets(project, {"name": "mine", "cacheVariables": variables})
        result = tool("build", "--preset", "mine", "--verbose", cwd=project)
        assert result.status == 0
        assert "-DCMAKE_MAKE_PROGRAM" not in cmake_lines(result.err)[0]
        cache = read_cache(project / "build/mine")
        assert cache["CMAKE_MAKE_PROGRAM"] == str(folder / "ninja")
        (folder / "ninja").unlink()


@pytest.mark.parametrize("folder", ["${sourceDir}", "${sourceParentDir}"])
def test_a_preset_that_builds_around_the_sources(
    folder: str, tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "work/demo", STEP)
    write_presets(project, {"name": "mine", "binaryDir": folder})
    before = sorted((tmp_path / "work").rglob("*"))
    result = tool("build", "--preset", "mine", cwd=project)
    place = project if folder == "${sourceDir}" else project.parent
    assert (result.status, result.last) == (
        2,
        f"devflow4qt: the build folder {place} is or holds the folder of the project; "
        "choose another build folder, such as one below build/",
    )
    assert sorted((tmp_path / "work").rglob("*")) == before


def test_from_another_folder(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "it's a ü", STEP)
    write_presets(
        project,
        {
            "name": "mine",
            "binaryDir": "${sourceDir}/a b/$env{WHERE}",
            "environment": {"WHERE": "${sourceDirName}"},
        },
    )
    result = tool("build", "--project", "it's a ü", "--preset", "mine", cwd=tmp_path)
    assert (result.status, result.last) == (
        0,
        "devflow4qt: built a b/it's a ü (no build type) without Qt 6",
    )
    built = project / "a b/it's a ü/built"
    assert built.exists()
    built.unlink()
    paste(cmake_lines(result.err), project)
    assert built.exists()


def test_the_help_names_the_presets(tool: Tool, tmp_path: Path) -> None:
    text = " ".join(tool("build", "--help", cwd=tmp_path).out.split())
    assert (
        "--preset NAME the build to make: a preset for configuring of the project, or "
        "else dev (a Debug build), release (a Release build) or asan (a Debug build "
        "that finds memory errors, leaks and undefined behavior) (default: dev)" in text
    )

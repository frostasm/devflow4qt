"""The variables that the tests get besides those of the build."""

# The module `ctest` is imported as a whole: pytest would take its `Test` for tests.
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from devflow4qt import ctest
from devflow4qt.cmake import Model
from devflow4qt.output import Output
from devflow4qt.presets import Preset, ask_preset
from devflow4qt.process import Command, Value, Variable
from devflow4qt.programs import Program
from devflow4qt.sanitizers import checks_undefined
from devflow4qt.testing_variables import (
    platform_variables,
    sanitizer_options,
    switched_off_by,
    tell_who_goes_on,
)
from tests.support import configure, write_presets, write_project

OFFSCREEN: Final = {"QT_QPA_PLATFORM": ("offscreen",)}
WINDOWING: Final = ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")
# What the run of the tests has when nobody else sets an option.
RUN: Final = "halt_on_error=1"


@pytest.fixture
def no_windows(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """A caller without a display and without a platform of Qt."""
    for name in WINDOWING:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def preset_with(environment: dict[str, str]) -> Preset:
    return Preset("p", Path(), {}, environment, {}, ())


# --- QT_QPA_PLATFORM


@pytest.mark.parametrize(
    ("caller", "preset"),
    [
        pytest.param({}, None, id="nothing"),
        pytest.param({}, {}, id="a preset that sets nothing"),
        pytest.param(dict.fromkeys(WINDOWING, ""), None, id="all empty"),
        pytest.param({"DISPLAY": ":0"}, {"DISPLAY": ""}, id="emptied by the preset"),
        pytest.param({}, {"OTHER": "x"}, id="another variable of the preset"),
    ],
)
def test_without_a_display_the_platform_is_offscreen(
    caller: dict[str, str],
    preset: dict[str, str] | None,
    no_windows: pytest.MonkeyPatch,
) -> None:
    for name, value in caller.items():
        no_windows.setenv(name, value)
    chosen = None if preset is None else preset_with(preset)
    assert platform_variables(chosen) == OFFSCREEN


@pytest.mark.parametrize("name", WINDOWING)
@pytest.mark.parametrize("source", ["caller", "preset"])
def test_a_display_or_a_platform_stays(
    source: str, name: str, no_windows: pytest.MonkeyPatch
) -> None:
    chosen = None
    if source == "caller":
        no_windows.setenv(name, "x")
    else:
        chosen = preset_with({name: "x"})
    assert platform_variables(chosen) == {}


@pytest.mark.usefixtures("home")
def test_a_real_preset_can_empty_the_display(
    programs: dict[str, Program], tmp_path: Path, no_windows: pytest.MonkeyPatch
) -> None:
    no_windows.setenv("DISPLAY", ":0")
    project = write_project(tmp_path)
    write_presets(project, {"name": "p", "environment": {"DISPLAY": ""}})
    preset = ask_preset(programs["cmake"].path, project, "p", {}, Output())
    assert platform_variables(preset) == OFFSCREEN


# --- UBSAN_OPTIONS


def building(changes: dict[str, Value | None]) -> Command:
    """Return a command that builds with these changes of the variables."""
    return Command(("true",), Path(), changes)


@pytest.mark.parametrize("caller", [None, ""], ids=["not there", "empty"])
def test_without_options_of_others_there_is_only_the_own_one(
    caller: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    if caller is None:
        monkeypatch.delenv("UBSAN_OPTIONS", raising=False)
    else:
        monkeypatch.setenv("UBSAN_OPTIONS", caller)
    assert sanitizer_options(building({})) == {"UBSAN_OPTIONS": (RUN,)}


def test_the_options_of_the_caller_are_only_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UBSAN_OPTIONS", "print_stacktrace=1")
    options = sanitizer_options(building({}))
    assert options == {"UBSAN_OPTIONS": (f"{RUN}:", Variable("UBSAN_OPTIONS"))}
    command = building(dict(options))
    assert command.text() == f'env UBSAN_OPTIONS={RUN}:"$UBSAN_OPTIONS" true'
    environment = command.environment(os.environ)
    assert environment["UBSAN_OPTIONS"] == f"{RUN}:print_stacktrace=1"


@pytest.mark.parametrize(
    "value",
    [
        ("print_stacktrace=1",),
        ("silence_unsigned_overflow=1:", Variable("UBSAN_OPTIONS")),
    ],
    ids=["a text", "with that of the caller"],
)
def test_the_options_of_the_build_stand_for_those_of_the_caller(
    value: Value, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UBSAN_OPTIONS", "halt_on_error=0")
    options = sanitizer_options(building({"UBSAN_OPTIONS": value}))
    assert options == {"UBSAN_OPTIONS": (f"{RUN}:", *value)}


@pytest.mark.parametrize(
    "value",
    [None, (), ("",), (Variable("NOT_THERE"),)],
    ids=["removed", "no parts", "empty", "a variable that is not there"],
)
def test_a_build_without_a_value_leaves_no_colon(
    value: Value | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UBSAN_OPTIONS", "halt_on_error=0")
    monkeypatch.delenv("NOT_THERE", raising=False)
    options = sanitizer_options(building({"UBSAN_OPTIONS": value}))
    assert options == {"UBSAN_OPTIONS": (RUN,)}


# --- Tests that switch halt_on_error off


class Case(NamedTuple):
    """What a test sets itself, what it gets then, and whether it goes on."""

    environment: Sequence[str]
    modification: Sequence[str]
    value: str | None  # what a test of the real CTest gets; None without the variable
    is_off: bool


def changed(*operations: str) -> list[str]:
    return [f"UBSAN_OPTIONS={operation}" for operation in operations]


def sets(*values: str) -> list[str]:
    return [f"UBSAN_OPTIONS={value}" for value in values]


CASES: Final = {
    "untouched": Case([], [], RUN, False),
    "env_other_options": Case(
        sets("print_stacktrace=0"), [], "print_stacktrace=0", True
    ),
    "env_on": Case(sets("halt_on_error=1"), [], "halt_on_error=1", False),
    "env_empty": Case(sets(""), [], "", True),
    "env_without_sign": Case(["UBSAN_OPTIONS"], [], None, True),
    "env_other_variable": Case(["OTHER=halt_on_error=0"], [], RUN, False),
    "env_twice": Case(
        sets("halt_on_error=0", "halt_on_error=1"), [], "halt_on_error=1", False
    ),
    "set": Case([], changed("set:print_stacktrace=1"), "print_stacktrace=1", True),
    "unset": Case([], changed("unset:"), None, True),
    "string_append": Case([], changed("string_append:0"), "halt_on_error=10", True),
    "string_prepend": Case([], changed("string_prepend:no_"), f"no_{RUN}", True),
    "path_list_append": Case([], changed("path_list_append:x=1"), f"{RUN}:x=1", False),
    "path_list_prepend": Case(
        [],
        changed("path_list_prepend:halt_on_error=0"),
        f"halt_on_error=0:{RUN}",
        False,
    ),
    # `;` divides no options of a sanitizer.
    "cmake_list_append": Case([], changed("cmake_list_append:x=1"), f"{RUN};x=1", True),
    "cmake_list_prepend": Case(
        [], changed("cmake_list_prepend:x=1"), f"x=1;{RUN}", True
    ),
    "list_onto_empty": Case(
        sets(""), changed("cmake_list_append:halt_on_error=1"), RUN, False
    ),
    "env_then_modification": Case(
        sets("halt_on_error=0"),
        changed("path_list_append:halt_on_error=1"),
        f"halt_on_error=0:{RUN}",
        False,
    ),
    "reset_to_env": Case(
        sets("halt_on_error=0"),
        changed("set:halt_on_error=1", "reset:"),
        "halt_on_error=0",
        True,
    ),
    "reset_to_run": Case([], changed("unset:", "reset:"), RUN, False),
    "set_then_append": Case(
        [],
        changed("set:halt_on_error=0", "string_append::halt_on_error=1"),
        f"halt_on_error=0:{RUN}",
        False,
    ),
    "append_then_set": Case(
        [], changed("string_append:0", "set:halt_on_error=1"), RUN, False
    ),
    # After `unset:`, CTest 4.4 appends to nothing, not to what the variable was before.
    "unset_then_append": Case(
        [], changed("unset:", "path_list_append:x=1"), "x=1", True
    ),
    "env_removed_then_append": Case(
        ["UBSAN_OPTIONS"], changed("path_list_append:x=1"), "x=1", True
    ),
    "other_variable": Case([], ["OTHER=set:halt_on_error=0"], RUN, False),
}
UNSET: Final = "<unset>"
PRINT: Final = 'printf %s "${UBSAN_OPTIONS-<unset>}" > "$1.txt"\n'


def printing_test(name: str, case: Case) -> str:
    """Return the CMake code of a test that writes down its `UBSAN_OPTIONS`."""
    code = f'add_test(NAME {name} COMMAND sh "${{CMAKE_SOURCE_DIR}}/print.sh" {name})\n'
    properties = {
        "ENVIRONMENT": case.environment,
        "ENVIRONMENT_MODIFICATION": case.modification,
    }
    for property_name, entries in properties.items():
        if entries:
            code += (
                f"set_tests_properties({name} PROPERTIES "
                f'{property_name} "{";".join(entries)}")\n'
            )
    return code


@pytest.mark.usefixtures("home")
def test_what_a_test_gets_from_ctest(
    programs: dict[str, Program], tmp_path: Path
) -> None:
    body = "enable_testing()\n" + "".join(
        printing_test(name, case) for name, case in CASES.items()
    )
    project = write_project(tmp_path, body, files={"print.sh": PRINT})
    assert configure(programs, project).returncode == 0
    build = project / "build"
    command = str(programs["cmake"].path.with_name("ctest"))
    run = subprocess.run(
        [command, "--test-dir", str(build)],
        env={"PATH": os.environ["PATH"], "UBSAN_OPTIONS": RUN},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stdout
    got = {name: (build / f"{name}.txt").read_text() for name in CASES}
    assert got == {
        name: UNSET if case.value is None else case.value
        for name, case in CASES.items()
    }
    asking = Command((command, "--show-only=json-v1", "--test-dir", str(build)), build)
    tests = ctest.list_tests(asking, build, Output(), None)
    off = [name for name, case in CASES.items() if case.is_off]
    assert switched_off_by(tests, RUN) == off


def with_options(value: str, name: str = "t") -> ctest.Test:
    """Return a test that sets its `UBSAN_OPTIONS` to a value."""
    return ctest.Test(1, name, (), {"ENVIRONMENT": sets(value)})


@pytest.mark.parametrize(
    "options",
    [
        "halt_on_error=1",
        "halt_on_error=true",
        "halt_on_error=yes",
        "halt_on_error=0:halt_on_error=1",
        "a=1:halt_on_error=1",
        "halt_on_error=1,a=1",
        "halt_on_error=1 a=1",
        "a=1\thalt_on_error=1",
        "a=1\nhalt_on_error=1",
    ],
)
def test_halt_on_error_is_on(options: str) -> None:
    assert switched_off_by([with_options(options)], RUN) == []
    assert switched_off_by([with_options("")], options) == ["t"]


@pytest.mark.parametrize(
    "options",
    [
        "",
        "halt_on_error=0",
        "halt_on_error=false",
        "halt_on_error=no",
        "halt_on_error=",
        "halt_on_error",
        "halt_on_error=1:halt_on_error=0",
        "no_halt_on_error=1",
    ],
)
def test_halt_on_error_is_off(options: str) -> None:
    assert switched_off_by([with_options(options)], RUN) == ["t"]
    # A run that goes on after a finding has nothing that a test can switch off.
    assert switched_off_by([with_options("")], options) == []


def test_the_tests_that_switch_it_off_are_named_in_their_order() -> None:
    tests = [
        with_options("", "b"),
        with_options("halt_on_error=1", "kept"),
        with_options("", "a"),
    ]
    assert switched_off_by(tests, RUN) == ["b", "a"]


def test_an_operation_that_nobody_knows_changes_nothing() -> None:
    """A CTest that does not know it fails the test; a newer one can have more."""
    properties = {"ENVIRONMENT_MODIFICATION": changed("newer:halt_on_error=0")}
    assert switched_off_by([ctest.Test(1, "t", (), properties)], RUN) == []


def test_a_caller_that_goes_on_after_a_finding_gets_no_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UBSAN_OPTIONS", "halt_on_error=0")
    command = building(dict(sanitizer_options(building({}))))
    options = command.environment(os.environ)["UBSAN_OPTIONS"]
    assert switched_off_by([with_options("")], options) == []


@pytest.mark.parametrize(
    ("second", "named"),
    [
        pytest.param({}, None, id="one of them keeps it"),
        pytest.param({"ENVIRONMENT": sets("")}, "'io'", id="both take it away"),
    ],
)
def test_a_name_of_two_tests_counts_only_when_both_switch_it_off(
    second: dict[str, object], named: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    """The report does not tell them apart, and only the second one may have run."""
    first = {"ENVIRONMENT": sets("halt_on_error=0")}
    tests = [ctest.Test(1, "io", (), first), ctest.Test(2, "io", (), second)]
    passed = [ctest.Entry("io", ctest.Outcome.PASSED, "", "")]
    tell_who_goes_on(tests, passed, RUN, Output())
    notice = (
        f"devflow4qt: notice: UBSAN_OPTIONS is changed by the test {named}, so "
        "undefined behavior there is only a message in LastTest.log and no failure; "
        "halt_on_error=1 in this variable makes it one\n"
    )
    assert capsys.readouterr().err == (notice if named else "")


@pytest.mark.parametrize(
    "names",
    [
        pytest.param(("io", "io"), id="two of one name"),
        pytest.param(("a\tb", "c"), id="a name that the report changes"),
    ],
)
def test_the_notice_counts_the_tests_that_have_passed(
    names: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    switched_off = {"ENVIRONMENT": sets("")}
    tests = [
        ctest.Test(number, name, (), switched_off)
        for number, name in enumerate(names, start=1)
    ]
    passed = [
        ctest.Entry(ctest.same_name(name), ctest.Outcome.PASSED, "", "")
        for name in names
    ]
    tell_who_goes_on(tests, passed, RUN, Output())
    assert capsys.readouterr().err == (
        "devflow4qt: notice: UBSAN_OPTIONS is changed by the test "
        f"{names[0]!r} and 1 more, so undefined behavior there is only a message in "
        "LastTest.log and no failure; halt_on_error=1 in this variable makes it one\n"
    )


# --- The targets with the sanitizer


def model(*groups: tuple[str, str, str]) -> Model:
    """Return what CMake says about these compile groups: target, language and flags."""
    flags: dict[tuple[str, str], tuple[str, ...]] = {}
    for target, language, text in groups:
        flags[target, language] = (*flags.get((target, language), ()), text)
    return Model("Debug", "Ninja", several=False, flags=flags, files=())


def compiled_with(flags: str) -> Model:
    return model(("demo", "CXX", flags))


@pytest.mark.parametrize(
    "flags",
    [
        "-fsanitize=undefined",
        "-g -fsanitize=address,undefined -O2",
        "-fsanitize=signed-integer-overflow",
        "-fsanitize=address -fsanitize=bounds",
        "-fno-sanitize=all -fsanitize=undefined",
        "-fno-sanitize=undefined -fsanitize=undefined",
        "-fsanitize=undefined,address -fno-sanitize=address",
    ],
)
def test_a_target_checks_undefined_behavior(flags: str) -> None:
    assert checks_undefined(compiled_with(flags))


@pytest.mark.parametrize(
    "flags",
    [
        "",
        "-g -O2",
        "-fsanitize-recover=undefined",
        "-fsanitize=undefined -fno-sanitize=all",
        "-fsanitize=undefined -fno-sanitize=undefined",
        "-fsanitize=address,undefined -fno-sanitize=leak,undefined",
    ],
)
def test_a_target_without_the_check(flags: str) -> None:
    assert not checks_undefined(compiled_with(flags))


@pytest.mark.parametrize(
    "name",
    [
        *("address", "hwaddress", "kernel-address", "kernel-hwaddress"),
        *("pointer-compare", "pointer-subtract", "leak", "thread", "memory"),
        *("kernel-memory", "dataflow", "fuzzer", "fuzzer-no-link", "safe-stack"),
        *("shadow-call-stack", "scudo", "realtime", "type", "numerical", "kcfi"),
        *("cfi", "cfi-vcall", "memtag", "memtag-stack"),
    ],
)
def test_a_sanitizer_that_does_not_take_these_options(name: str) -> None:
    assert not checks_undefined(compiled_with(f"-fsanitize={name}"))


def test_one_group_of_one_target_is_enough() -> None:
    plain = ("first", "CXX", "-O2")
    checked = ("second", "C", "-fsanitize=undefined")
    assert checks_undefined(model(plain, ("second", "C", "-O2"), checked))
    assert not checks_undefined(model(plain))
    assert not checks_undefined(model())

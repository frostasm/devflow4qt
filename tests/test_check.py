"""The full check remembers that it has passed, so the hook of a push can skip it."""

import importlib.util
import json
import platform
import re
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

from tests.processes import requests_heard
from tests.support import git, not_as_root

SCRIPT = Path(__file__).parents[1] / "scripts/check.py"
OPTION = "--unless-passed"
SKIPPED = re.compile(
    r"The full check passed for the same files at \d\d:\d\d; "
    r"without --unless-passed it runs again\.\n"
)


@dataclass
class Steps:
    """Stands in for the programs that the steps of the check start."""

    status: int = 0
    during: Callable[[], object] = lambda: None
    ran: list[list[str]] = field(default_factory=list)

    def __call__(self, args: list[str], root: Path) -> int:
        self.ran.append(args)
        self.during()
        return self.status


@dataclass
class Check:
    """The script, as if it stood in the checkout of a test, with steps of the test."""

    module: ModuleType
    steps: Steps
    patch: pytest.MonkeyPatch
    capsys: pytest.CaptureFixture[str]

    def use(self, checkout: Path) -> None:
        self.patch.setattr(self.module, "__file__", str(checkout / "scripts/check.py"))

    def run(self, *options: str) -> tuple[int, str, str]:
        status = self.module.main(options)
        return status, *self.capsys.readouterr()

    def passes(self) -> None:
        status, out, err = self.run()
        assert (status, err) == (0, ""), out + err
        assert out.endswith("All checks passed.\n")

    def skips(self) -> bool:
        """Run as the hook does, and tell whether no step ran."""
        status, out, _ = self.run(OPTION)
        assert status == 0, out
        skipped = SKIPPED.fullmatch(out) is not None
        assert skipped or out.endswith("All checks passed.\n")
        return skipped


@pytest.fixture(autouse=True)
def _variables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep out the settings of the caller for Git, and the switches of tests."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for name in ("DEVFLOW4QT_TEST_QT", "DEVFLOW4QT_NEEDS_QT"):
        monkeypatch.delenv(name, raising=False)


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit(root: Path) -> None:
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "--allow-empty", "--message=chore: x")


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "--quiet", "--initial-branch=main")
    write(root, ".gitignore", "*.log\n")
    write(root, "src/a.py", "a = 1\n")
    write(root, "src/twin.py", "a = 1\n")
    write(root, "run.sh", "true\n")
    (root / "link").symlink_to("src/a.py")
    commit(root)
    return root


@pytest.fixture
def check(
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Check:
    spec = importlib.util.spec_from_file_location("check_of_a_test", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    steps = Steps()
    monkeypatch.setattr(module, "_run_command", steps)
    result = Check(module, steps, monkeypatch, capsys)
    result.use(repository)
    return result


def record(repository: Path) -> Path:
    return repository / ".git/full-check.json"


def passes_on_record(repository: Path) -> list[dict[str, str]]:
    content: list[dict[str, str]] = json.loads(record(repository).read_bytes())
    return content


def set_age(repository: Path, age: timedelta) -> None:
    passes = passes_on_record(repository)
    passes[-1]["passed"] = (datetime.now().astimezone() - age).isoformat()
    record(repository).write_text(json.dumps(passes), encoding="utf-8")


def test_a_passed_check_is_not_repeated(check: Check, repository: Path) -> None:
    assert not check.skips()
    status, out, err = check.run(OPTION)
    assert (status, err) == (0, "")
    assert SKIPPED.fullmatch(out)
    [passed] = passes_on_record(repository)
    assert set(passed) == {"fingerprint", "passed"}
    assert re.fullmatch(r"[0-9a-f]{64}", passed["fingerprint"])
    assert datetime.fromisoformat(passed["passed"]).tzinfo
    assert list(repository.glob(".git/full-check*")) == [record(repository)]


def test_without_the_option_everything_runs_again(check: Check) -> None:
    check.passes()
    once = list(check.steps.ran)
    assert once
    check.passes()
    assert check.steps.ran == once * 2


def test_the_option_is_not_abbreviated(check: Check) -> None:
    with pytest.raises(SystemExit) as end:
        check.run("--unless")
    assert end.value.code == 2


def test_an_earlier_state_still_counts(check: Check, repository: Path) -> None:
    check.passes()
    write(repository, "src/a.py", "a = 2\n")
    check.passes()
    write(repository, "src/a.py", "a = 1\n")
    assert check.skips()


def test_commits_and_worktrees_do_not_count(
    check: Check, repository: Path, tmp_path: Path
) -> None:
    write(repository, "new.py", "b = 2\n")
    check.passes()
    git(repository, "add", "new.py")
    assert check.skips()
    git(repository, "switch", "--quiet", "--create", "other")
    commit(repository)
    commit(repository)
    assert check.skips()
    worktree = tmp_path / "worktree"
    git(repository, "worktree", "add", "--quiet", "--detach", str(worktree))
    check.use(worktree)
    assert check.skips()


def change_content(root: Path, patch: pytest.MonkeyPatch) -> None:
    write(root, "src/a.py", "a = 2\n")


def change_name(root: Path, patch: pytest.MonkeyPatch) -> None:
    (root / "src/a.py").rename(root / "src/b.py")


def change_executable_bit(root: Path, patch: pytest.MonkeyPatch) -> None:
    (root / "run.sh").chmod(0o755)


def change_link_target(root: Path, patch: pytest.MonkeyPatch) -> None:
    (root / "link").unlink()
    (root / "link").symlink_to("src/twin.py")


def change_link_to_file(root: Path, patch: pytest.MonkeyPatch) -> None:
    (root / "link").unlink()
    write(root, "link", "a = 1\n")


def add_file(root: Path, patch: pytest.MonkeyPatch) -> None:
    write(root, "src/new.py", "")


def remove_file(root: Path, patch: pytest.MonkeyPatch) -> None:
    (root / "run.sh").unlink()


def set_variable(root: Path, patch: pytest.MonkeyPatch) -> None:
    patch.setenv("DEVFLOW4QT_NEEDS_QT", "1")


def change_python(root: Path, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(sys, "version", f"{sys.version} of another build")


def change_platform(root: Path, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(platform, "platform", lambda: "another")


@pytest.mark.parametrize(
    "change",
    [
        change_content,
        change_name,
        change_executable_bit,
        change_link_target,
        change_link_to_file,
        add_file,
        remove_file,
        set_variable,
        change_python,
        change_platform,
    ],
)
def test_a_difference_runs_everything(
    check: Check,
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[Path, pytest.MonkeyPatch], None],
) -> None:
    check.passes()
    change(repository, monkeypatch)
    assert not check.skips()


def test_an_ignored_file_changes_nothing(check: Check, repository: Path) -> None:
    check.passes()
    write(repository, "debug.log", "x\n")
    assert check.skips()


def test_a_removed_file_is_not_there_for_the_index_too(
    check: Check, repository: Path
) -> None:
    (repository / "run.sh").unlink()
    check.passes()
    git(repository, "rm", "--quiet", "run.sh")
    assert check.skips()


def test_a_name_that_is_not_utf8(check: Check, repository: Path) -> None:
    write(repository, "a\udcff", "x\n")
    check.passes()
    assert check.skips()
    write(repository, "a\udcff", "y\n")
    assert not check.skips()


def test_a_file_changed_during_the_check(check: Check, repository: Path) -> None:
    check.steps.during = lambda: write(repository, "src/a.py", "a = 2\n")
    status, out, err = check.run()
    assert status == 0
    assert out.endswith("All checks passed.\n")
    assert err == "The result is not remembered: files changed during the check.\n"
    assert not record(repository).exists()


def change_and_change_back(root: Path) -> None:
    write(root, "src/a.py", "a = 2\n")
    write(root, "src/a.py", "a = 1\n")


def replace_by_the_same(root: Path) -> None:
    write(root, "src/new", "a = 1\n")
    (root / "src/new").replace(root / "src/a.py")


@pytest.mark.parametrize("change", [change_and_change_back, replace_by_the_same])
def test_a_change_that_is_undone_during_the_check(
    check: Check, repository: Path, change: Callable[[Path], None]
) -> None:
    check.steps.during = lambda: change(repository)
    status, _, err = check.run()
    assert status == 0
    assert err == "The result is not remembered: files changed during the check.\n"
    assert not record(repository).exists()


def test_a_failed_check_takes_the_earlier_pass_away(
    check: Check, repository: Path
) -> None:
    check.passes()
    write(repository, "src/a.py", "a = 2\n")
    check.passes()
    of_the_others = passes_on_record(repository)[1:]
    write(repository, "src/a.py", "a = 1\n")
    check.steps.status = 1
    status, out, err = check.run()
    assert (status, err) == (1, "")
    assert "Failed steps: sync\n" in out
    assert passes_on_record(repository) == of_the_others
    assert check.run(OPTION)[0] == 1


def test_a_failed_check_of_new_files_leaves_the_record(
    check: Check, repository: Path
) -> None:
    check.passes()
    before = record(repository).read_bytes()
    write(repository, "src/a.py", "a = 2\n")
    check.steps.status = 1
    assert check.run(OPTION)[0] == 1
    assert record(repository).read_bytes() == before


@not_as_root
def test_a_record_that_cannot_be_written(check: Check, repository: Path) -> None:
    (repository / ".git").chmod(0o500)
    try:
        status, _, err = check.run()
    finally:
        (repository / ".git").chmod(0o755)
    assert status == 0
    assert err == (
        "The result is not remembered: full-check.json in the common folder of Git: "
        "Permission denied.\n"
    )


@not_as_root
def test_a_pass_that_cannot_be_taken_away(check: Check, repository: Path) -> None:
    check.passes()
    check.steps.status = 1
    (repository / ".git").chmod(0o500)
    try:
        status, _, err = check.run()
    finally:
        (repository / ".git").chmod(0o755)
    assert status == 1
    assert err == (
        "An earlier pass cannot be taken off the record: full-check.json in the "
        "common folder of Git: Permission denied.\n"
    )


def interrupt() -> None:
    raise KeyboardInterrupt


def test_an_interrupted_check_saves_and_removes_nothing(
    check: Check, repository: Path
) -> None:
    check.passes()
    before = record(repository).read_bytes()
    check.steps.during = interrupt
    with pytest.raises(KeyboardInterrupt):
        check.run()
    assert record(repository).read_bytes() == before


@pytest.mark.parametrize("status", [0, 1])
def test_the_handlers_are_those_from_before(check: Check, status: int) -> None:
    requests = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    during: list[object] = []
    check.steps.during = lambda: during.extend(map(signal.getsignal, requests))
    check.steps.status = status
    with requests_heard():
        before = [signal.getsignal(number) for number in requests]
        assert check.run()[0] == status
        assert [signal.getsignal(number) for number in requests] == before
    # While a step runs, SIGTERM and SIGHUP are heard.
    assert during[1] != before[1]
    assert during[2] != before[2]


def request_to_stop() -> None:
    """Call the handler of SIGTERM as the signal would, but send no signal."""
    handler = signal.getsignal(signal.SIGTERM)
    assert callable(handler)
    handler(signal.SIGTERM, None)


@pytest.mark.parametrize(
    ("during", "status"),
    [(lambda: None, 0), (request_to_stop, 143)],
    ids=["passed", "stopped"],
)
def test_the_handlers_of_the_caller_are_put_back(
    check: Check, during: Callable[[], object], status: int
) -> None:
    def own(number: int, frame: object) -> None:
        pytest.fail("the check has not taken the signal")

    before = {n: signal.signal(n, own) for n in (signal.SIGTERM, signal.SIGHUP)}
    try:
        check.steps.during = during
        assert check.run()[0] == status
        assert [signal.getsignal(number) for number in before] == [own, own]
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def test_each_check_hears_its_first_request(check: Check) -> None:
    check.steps.during = request_to_stop
    with requests_heard():
        assert [check.run()[0], check.run()[0]] == [143, 143]


@pytest.mark.parametrize(
    "own", [signal.SIG_IGN, lambda number, frame: None], ids=["ignored", "handled"]
)
def test_the_sigchld_of_the_caller_is_put_back(
    check: Check, own: signal.Handlers
) -> None:
    during: list[object] = []
    check.steps.during = lambda: during.append(signal.getsignal(signal.SIGCHLD))
    before = signal.signal(signal.SIGCHLD, own)
    try:
        check.passes()
        assert signal.getsignal(signal.SIGCHLD) == own
    finally:
        signal.signal(signal.SIGCHLD, before)
    assert set(during) == {signal.SIG_DFL}


def test_the_sigchld_of_the_caller_is_put_back_after_a_stop(check: Check) -> None:
    check.steps.during = request_to_stop
    before = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    try:
        with requests_heard():
            assert check.run()[0] == 143
        assert signal.getsignal(signal.SIGCHLD) == signal.SIG_IGN
    finally:
        signal.signal(signal.SIGCHLD, before)


@pytest.mark.parametrize(
    ("age", "skipped"),
    [
        (timedelta(hours=11, minutes=59), True),
        (timedelta(hours=12, minutes=1), False),
    ],
)
def test_a_pass_counts_for_12_hours(
    check: Check,
    repository: Path,
    age: timedelta,
    skipped: bool,
) -> None:
    check.passes()
    set_age(repository, age)
    assert check.skips() == skipped


def assert_runs_and_leaves_the_record(
    check: Check, reason: str = " cannot be used; remove it"
) -> None:
    status, out, err = check.run(OPTION)
    assert status == 0
    assert out.endswith("All checks passed.\n")
    assert err == (
        "The result is not remembered: full-check.json in the common folder of Git"
        f"{reason}.\n"
    )


def test_a_time_in_the_future(check: Check, repository: Path) -> None:
    check.passes()
    set_age(repository, -timedelta(minutes=5))
    before = record(repository).read_bytes()
    assert_runs_and_leaves_the_record(check)
    assert record(repository).read_bytes() == before


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"[{",
        b"\xff",
        b"[" * 100_000,
        b"{}",
        b"[1]",
        b'[{"passed": "2026-01-01T00:00:00+00:00"}]',
        b'[{"fingerprint": 1, "passed": "2026-01-01T00:00:00+00:00"}]',
        b'[{"fingerprint": "a", "passed": 1}]',
        b'[{"fingerprint": "a", "passed": "yesterday"}]',
        b'[{"fingerprint": "a", "passed": "2026-01-01T00:00:00"}]',
    ],
)
def test_a_broken_record(check: Check, repository: Path, content: bytes) -> None:
    record(repository).write_bytes(content)
    assert_runs_and_leaves_the_record(check)
    assert record(repository).read_bytes() == content


def test_an_unreadable_record(check: Check, repository: Path) -> None:
    record(repository).mkdir()
    assert_runs_and_leaves_the_record(check, ": Is a directory")


def test_only_the_last_20_passes_stay(check: Check, repository: Path) -> None:
    old = [
        {"fingerprint": str(number), "passed": "2026-01-01T00:00:00+00:00"}
        for number in range(25)
    ]
    record(repository).write_text(json.dumps(old), encoding="utf-8")
    check.passes()
    passes = passes_on_record(repository)
    assert passes[:-1] == old[-19:]
    assert len(passes[-1]["fingerprint"]) == 64


def assert_runs_without_a_fingerprint(check: Check) -> None:
    status, out, err = check.run(OPTION)
    assert status == 0
    assert out.endswith("All checks passed.\n")
    assert err == (
        "The result is not remembered: the checked files have no fingerprint "
        "(Git has to list them, each has to be a readable file, and no link may "
        "lead out of the checkout).\n"
    )


def test_without_git(
    check: Check, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check.passes()
    monkeypatch.setenv("PATH", str(tmp_path))
    assert_runs_without_a_fingerprint(check)


def test_outside_of_a_repository(check: Check, tmp_path: Path) -> None:
    folder = tmp_path / "no-repository"
    (folder / "scripts").mkdir(parents=True)
    # Git refuses this and looks no further, also when pytest's folder is in a repository.
    write(folder, ".git", "gitdir: nowhere\n")
    check.use(folder)
    assert_runs_without_a_fingerprint(check)


def test_a_git_that_takes_too_long(
    check: Check, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check.passes()
    slow = tmp_path / "slow/git"
    write(slow.parent, slow.name, "#!/bin/sh\nexec /bin/sleep 30\n")
    slow.chmod(0o755)
    monkeypatch.setenv("PATH", str(slow.parent))
    monkeypatch.setattr(check.module, "GIT_TIMEOUT_S", 0.1)
    assert_runs_without_a_fingerprint(check)


def test_a_git_that_fails_without_a_word(
    check: Check, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when the caller ignores SIGCHLD, so that the system keeps no status."""
    failing = tmp_path / "failing/git"
    write(failing.parent, failing.name, "#!/bin/sh\nexit 1\n")
    failing.chmod(0o755)
    monkeypatch.setenv("PATH", str(failing.parent))
    monkeypatch.chdir(tmp_path)
    before = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    try:
        assert_runs_without_a_fingerprint(check)
    finally:
        signal.signal(signal.SIGCHLD, before)


def make_unreadable_file(root: Path) -> Path:
    write(root, "boojum", "x\n")
    return root / "boojum"


def make_unreadable_folder(root: Path) -> Path:
    write(root, "boojum/a", "x\n")
    return root / "boojum"


@not_as_root
@pytest.mark.parametrize("make", [make_unreadable_file, make_unreadable_folder])
def test_something_unreadable(
    check: Check, repository: Path, make: Callable[[Path], Path]
) -> None:
    check.passes()
    path = make(repository)
    path.chmod(0)
    try:
        # The message says nothing of the file.
        assert_runs_without_a_fingerprint(check)
    finally:
        path.chmod(0o755)


def test_a_repository_inside(check: Check, repository: Path) -> None:
    """Git lists it as one name, so its files would not count."""
    inner = repository / "inner"
    inner.mkdir()
    git(inner, "init", "--quiet")
    write(inner, "test_a.py", "")
    assert_runs_without_a_fingerprint(check)


@pytest.mark.parametrize(
    "target", ["../outside.py", "{tmp}/outside.py", "../no-such-file", ".."]
)
def test_a_link_that_leads_out(
    check: Check, repository: Path, tmp_path: Path, target: str
) -> None:
    write(tmp_path, "outside.py", "a = 1\n")
    (repository / "out").symlink_to(target.format(tmp=tmp_path))
    assert_runs_without_a_fingerprint(check)


def test_links_that_stay_inside(check: Check, repository: Path) -> None:
    (repository / "folder").symlink_to("src")
    (repository / "whole").symlink_to(repository)
    (repository / "loop").symlink_to("loop")
    check.passes()
    assert check.skips()


def test_the_variables_of_a_hook(
    check: Check,
    repository: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "--quiet")
    check.passes()
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_COMMON_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git/index"))
    assert check.skips()
    write(repository, "src/a.py", "a = 2\n")
    assert not check.skips()
    assert len(passes_on_record(repository)) == 2
    assert not record(other).exists()

"""Run the project checks without changing source or its lock file."""

import argparse
import contextlib
import hashlib
import json
import os
import platform
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import FrameType
from typing import Final, NamedTuple

COMMAND_TIMEOUT_S: Final = 600
# As many as there are processors for the check, but a large computer keeps some for others.
MOST_TEST_PROCESSES: Final = "8"
# Ctrl-C reaches the check's process group but not the step's own session, so an interrupted
# check stops the step's group itself: these signals in turn, each given STOP_WAIT_S for every
# process of the group to end.
STOP_SIGNALS: Final = (signal.SIGINT, signal.SIGTERM, signal.SIGKILL)
STOP_WAIT_S: Final = 10
STOP_POLL_S: Final = 0.1
# Requests to stop that would end the check at once and leave the step running.
HEARD_SIGNALS: Final = (signal.SIGTERM, signal.SIGHUP)
# The passed checks, in the common folder of Git, which all worktrees share.
RECORD_NAME: Final = "full-check.json"
FINGERPRINT_KEY: Final = "fingerprint"
PASSED_KEY: Final = "passed"
KEPT_PASSES: Final = 20
PASS_COUNTS_FOR: Final = timedelta(hours=12)
# Variables with this beginning switch tests on.
VARIABLE_PREFIX: Final = "DEVFLOW4QT_"
UNLESS_PASSED: Final = "--unless-passed"
GIT_TIMEOUT_S: Final = 15


class Look(NamedTuple):
    """The checked files at one moment."""

    fingerprint: str
    # Inode, size and times of change of each file. They tell of a change that was undone
    # again, and are no part of the fingerprint.
    stamps: dict[str, tuple[int, ...]]


@contextlib.contextmanager
def _requests_heard() -> Generator[None]:
    """Note each request to stop that is not ignored, and raise for the first only.

    The KeyboardInterrupt has the list of the signal numbers, which grows with each
    further request, so no later one can break into what the first one has started.
    """
    asked: list[int] = []

    def note(number: int, frame: FrameType | None) -> None:
        # Asked before the number is noted: a further request can come between any two
        # lines, and then one of both has to raise.
        is_first = not asked
        asked.append(number)
        if is_first:
            raise KeyboardInterrupt(asked)

    requests = (signal.SIGINT, *HEARD_SIGNALS)
    before = {number: signal.getsignal(number) for number in requests}
    heard = [number for number in before if before[number] is not signal.SIG_IGN]
    try:
        for number in heard:
            signal.signal(number, note)
        yield
    finally:
        asked.append(0)  # from here on nothing raises, so every handler is put back
        for number in heard:
            signal.signal(number, before[number])


def _group_alive(process: subprocess.Popen[bytes]) -> bool:
    process.poll()  # reaps the step once it ends, so only live processes keep its group
    try:
        os.killpg(process.pid, 0)
    except ProcessLookupError:
        return False
    return True


def _stop(process: subprocess.Popen[bytes], asked: Sequence[int] = ()) -> None:
    for stop_signal in STOP_SIGNALS:
        deadline = time.monotonic() + STOP_WAIT_S
        # A request to stop during this round, such as Ctrl-C, moves on to the next one.
        heard = len(asked)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, stop_signal)
        while _group_alive(process):
            if len(asked) > heard or time.monotonic() >= deadline:
                break
            time.sleep(STOP_POLL_S)
        else:
            return


def _run_command(args: list[str], root: Path) -> int:
    env = os.environ.copy()
    # Full checks always run the configured suite, regardless of shell test filters.
    env.pop("PYTEST_ADDOPTS", None)
    # Packages of the shell, such as those of ROS, would add plugins to pytest.
    env.pop("PYTHONPATH", None)
    # No `with`: it would wait without a limit for a step that survives SIGKILL.
    process = subprocess.Popen(args, cwd=root, env=env, start_new_session=True)
    try:
        try:
            return process.wait(timeout=COMMAND_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=STOP_WAIT_S)
            raise
    except KeyboardInterrupt as stop:
        _stop(process, *stop.args)
        raise


def run_checks(root: Path) -> int:
    """Run every independent step and summarize failures."""
    python = sys.executable
    steps = [
        ("sync", [os.environ.get("UV", "uv"), "sync", "--locked"]),
        ("lint", [python, "-m", "ruff", "check", "--no-fix", "."]),
        ("format", [python, "-m", "ruff", "format", "--check", "."]),
        # typos is a native executable installed next to the interpreter.
        ("typos", [str(Path(python).parent / "typos")]),
        ("scenarios", [python, "scripts/check_scenarios.py"]),
        ("ty", [python, "-m", "ty", "check"]),
        ("mypy", [python, "-m", "mypy", "--strict"]),
        (
            "tests",
            [
                *(python, "-m", "pytest", "-n", "auto"),
                *("--maxprocesses", MOST_TEST_PROCESSES),
                *("--cov", "--cov-report=", "--cov-fail-under=0"),
            ],
        ),
        ("coverage", [python, "-m", "coverage", "report"]),
    ]
    failed: list[str] = []
    for label, command in steps:
        if label == "coverage" and "tests" in failed:
            continue
        print(f"==> {label}: {shlex.join(command)}", flush=True)
        try:
            result = _run_command(command, root)
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"{label}: {str(error)[:500]}", flush=True)
            result = 1
        if result:
            failed.append(label)
            if label == "sync":
                break
    if failed:
        print(f"Failed steps: {', '.join(failed)}", flush=True)
        return 1
    print("All checks passed.", flush=True)
    return 0


@contextlib.contextmanager
def _exit_statuses_kept() -> Generator[None]:
    """Let Python get the exit status of every step and of Git."""
    # While SIGCHLD is ignored, as a caller can leave it, the status of a child is lost
    # and Python takes 0 for it: a failed step would pass.
    before = signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    try:
        yield
    finally:
        signal.signal(signal.SIGCHLD, before)


def _git(root: Path, *arguments: str) -> bytes:
    """Ask Git about the checkout in `root`.

    Raises:
        OSError: Git is not there, fails or takes too long, or it complains and may have
            left something out.
    """
    # Git tells its hooks a repository and an index in variables.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        result = subprocess.run(
            ["git", *arguments],
            cwd=root,
            env=env,
            capture_output=True,
            check=True,
            timeout=GIT_TIMEOUT_S,
        )
    except subprocess.SubprocessError as error:
        raise OSError("Git has failed") from error
    if result.stderr:
        raise OSError("Git has complained")
    return result.stdout


def _describe(path: Path, root: Path) -> tuple[list[str], tuple[int, ...]] | None:
    """Return the kind and content of a file and its stamp, or None when it is not there.

    Raises:
        OSError: It cannot be read, it is something else, such as a folder, or it is a
            link that leads out of `root`.
    """
    try:
        found = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    stamp = (found.st_ino, found.st_size, found.st_mtime_ns, found.st_ctime_ns)
    if stat.S_ISLNK(found.st_mode):
        # Unlike Path.resolve of Python 3.12, this does not fail for a loop.
        if not Path(os.path.realpath(path)).is_relative_to(root):
            raise OSError("a link leads out of the checkout")
        # A Path would tidy up the target.
        return ["link", os.readlink(path)], stamp  # noqa: PTH115
    # Git names a repository inside as one folder, and a pipe would never end.
    if not stat.S_ISREG(found.st_mode):
        raise OSError("not a file")
    kind = "executable" if found.st_mode & stat.S_IXUSR else "file"
    with path.open("rb") as file:
        return [kind, hashlib.file_digest(file, "sha256").hexdigest()], stamp


def look(root: Path) -> Look:
    """Look at what decides the result of the check of the checkout in `root`.

    The fingerprint is a SHA-256 over the files that Git tracks or would add, Python,
    the platform and the variables that switch tests on. `uv.lock`, one of the files,
    names the tools.
    """
    listed = _git(
        root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"
    ).split(b"\0")
    names = [os.fsdecode(name) for name in listed if name]
    found = {name: seen for name in names if (seen := _describe(root / name, root))}
    state = {
        "python": sys.version,
        "platform": platform.platform(),
        "variables": {
            name: value
            for name, value in os.environ.items()
            if name.startswith(VARIABLE_PREFIX)
        },
        "files": {name: content for name, (content, _) in found.items()},
    }
    # JSON keeps names and contents apart, and the order of the keys is fixed.
    digest = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return Look(digest, {name: stamp for name, (_, stamp) in found.items()})


def _record_path(root: Path) -> Path:
    arguments = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(os.fsdecode(_git(root, *arguments).removesuffix(b"\n"))) / RECORD_NAME


def _read_passes(record: Path) -> list[tuple[str, datetime]]:
    """Return the fingerprint and the time of every passed check, the newest last.

    Raises:
        OSError: The record cannot be read.
        ValueError: It is broken, of another form or from the future.
    """
    try:
        content = record.read_bytes()
    except FileNotFoundError:
        return []
    try:
        match json.loads(content):
            case [*entries]:
                passes = [
                    (entry[FINGERPRINT_KEY], datetime.fromisoformat(entry[PASSED_KEY]))
                    for entry in entries
                ]
            case _:
                raise ValueError("another form")
    except (KeyError, TypeError, RecursionError) as error:
        raise ValueError("another form") from error
    now = datetime.now(UTC)
    for checked, passed in passes:
        # A time without a zone cannot be compared.
        if not isinstance(checked, str) or passed.tzinfo is None or passed > now:
            raise ValueError("another form, or from the future")
    return passes


def _last_pass(root: Path, checked: str) -> datetime | None:
    """Return when these files have passed, if that still counts."""
    try:
        passes = _read_passes(_record_path(root))
    except (OSError, ValueError):
        return None
    oldest = datetime.now(UTC) - PASS_COUNTS_FOR
    times = [passed for other, passed in passes if other == checked]
    return max((passed for passed in times if passed >= oldest), default=None)


def _write_passes(record: Path, passes: list[tuple[str, datetime]]) -> None:
    """Replace the record at once."""
    content = [
        {FINGERPRINT_KEY: checked, PASSED_KEY: passed.isoformat(timespec="seconds")}
        for checked, passed in passes
    ]
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=record.parent,
        prefix=f"{record.name}.",
        delete=False,
    ) as file:
        temporary = Path(file.name)
    try:
        temporary.write_text(json.dumps(content, indent=1) + "\n", encoding="utf-8")
        temporary.replace(record)
    finally:
        temporary.unlink(missing_ok=True)


def _record_problem(error: OSError | ValueError) -> str:
    """Say why the record cannot be changed, without the name of a private file."""
    record = f"{RECORD_NAME} in the common folder of Git"
    if isinstance(error, ValueError):
        return f"{record} cannot be used; remove it"
    # `strerror` names no file; errors of this script have none.
    return f"{record}: {error.strerror or error}"


def _try_look(root: Path) -> Look | None:
    try:
        return look(root)
    except OSError:
        return None


def _remember(root: Path, before: Look | None) -> None:
    """Save that the check has passed, or say why that is left out."""
    after = _try_look(root)
    if before is None or after is None:
        problem = (
            "the checked files have no fingerprint (Git has to list them, each has to "
            "be a readable file, and no link may lead out of the checkout)"
        )
    elif before != after:
        problem = "files changed during the check"
    else:
        try:
            record = _record_path(root)
            passed = (after.fingerprint, datetime.now().astimezone())
            _write_passes(record, [*_read_passes(record), passed][-KEPT_PASSES:])
        except (OSError, ValueError) as error:
            problem = _record_problem(error)
        else:
            return
    print(f"The result is not remembered: {problem}.", file=sys.stderr, flush=True)


def _forget(root: Path, checked: str) -> None:
    """Take the passes of these files off the record, because they have failed now."""
    try:
        record = _record_path(root)
        passes = _read_passes(record)
        others = [entry for entry in passes if entry[0] != checked]
        if others != passes:
            _write_passes(record, others)
    except (OSError, ValueError) as error:
        print(
            f"An earlier pass cannot be taken off the record: {_record_problem(error)}.",
            file=sys.stderr,
            flush=True,
        )


@_exit_statuses_kept()
def main(argv: Sequence[str] | None = None) -> int:
    """Run checks; return 0 on success, 1 on failure, or 2 for invalid usage.

    After SIGTERM or SIGHUP, return 128 plus the number of the signal.
    """
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        UNLESS_PASSED,
        action="store_true",
        help=(
            "run nothing when the check has passed within the last 12 hours for the "
            "same files, Python, platform and DEVFLOW4QT_ variables; "
            "the hook for pushes uses this"
        ),
    )
    arguments = parser.parse_args(argv)
    root = Path(__file__).resolve().parent.parent
    before = _try_look(root)
    if (
        arguments.unless_passed
        and before
        and (passed := _last_pass(root, before.fingerprint))
    ):
        print(
            f"The full check passed for the same files at {passed.astimezone():%H:%M}; "
            f"without {UNLESS_PASSED} it runs again.",
            flush=True,
        )
        return 0
    try:
        with _requests_heard():
            status = run_checks(root)
    except KeyboardInterrupt as stop:
        match stop.args:
            case [[int(first), *_]] if first in HEARD_SIGNALS:
                return 128 + first
        stop.args = ()  # so the last line of Ctrl-C is what it always was
        raise
    if status == 0:
        _remember(root, before)
    elif before:
        _forget(root, before.fingerprint)
    return status


if __name__ == "__main__":
    raise SystemExit(main())

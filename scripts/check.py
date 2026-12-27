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
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

COMMAND_TIMEOUT_S: Final = 600
# As many as there are processors for the check, but a large computer keeps some for others.
MOST_TEST_PROCESSES: Final = "8"
# Ctrl-C reaches the check's process group but not the step's own session, so an interrupted
# check stops the step's group itself: these signals in turn, each given STOP_WAIT_S for every
# process of the group to end.
STOP_SIGNALS: Final = (signal.SIGINT, signal.SIGTERM, signal.SIGKILL)
STOP_WAIT_S: Final = 10
STOP_POLL_S: Final = 0.1
# The passed checks, in the common folder of Git, which all worktrees share.
RECORD_NAME: Final = "full-check.json"
FINGERPRINT_KEY: Final = "fingerprint"
PASSED_KEY: Final = "passed"
KEPT_PASSES: Final = 20
PASS_COUNTS_FOR: Final = timedelta(hours=12)
# Variables with this beginning switch tests on.
VARIABLE_PREFIX: Final = "DEVFLOW4QT_"
UNLESS_PASSED: Final = "--unless-passed"


def _group_alive(process: subprocess.Popen[bytes]) -> bool:
    process.poll()  # reaps the step once it ends, so only live processes keep its group
    try:
        os.killpg(process.pid, 0)
    except ProcessLookupError:
        return False
    return True


def _stop(process: subprocess.Popen[bytes]) -> None:
    for stop_signal in STOP_SIGNALS:
        deadline = time.monotonic() + STOP_WAIT_S
        # A repeated Ctrl-C moves on to the next signal.
        with contextlib.suppress(KeyboardInterrupt):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, stop_signal)
            while _group_alive(process):
                if time.monotonic() >= deadline:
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
    with subprocess.Popen(args, cwd=root, env=env, start_new_session=True) as process:
        try:
            return process.wait(timeout=COMMAND_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)
            raise
        except KeyboardInterrupt:
            _stop(process)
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


def _git(root: Path, *arguments: str) -> bytes:
    """Ask Git about the checkout in `root`.

    Raises:
        OSError: Git is not there, or it complains and may have left something out.
        subprocess.CalledProcessError: Git has failed, such as outside of a repository.
    """
    # Git tells its hooks a repository and an index in variables.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    result = subprocess.run(
        ["git", *arguments], cwd=root, env=env, capture_output=True, check=True
    )
    if result.stderr:
        raise OSError("git has complained")
    return result.stdout


def _describe(path: Path) -> list[str]:
    """Return the kind and the content of a file, or nothing when it is not there.

    Raises:
        OSError: It cannot be read, or it is something else, such as a folder.
    """
    try:
        mode = path.lstat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return []
    if stat.S_ISLNK(mode):
        # A Path would tidy up the target.
        return ["link", os.readlink(path)]  # noqa: PTH115
    # Git names a repository inside as one folder, and a pipe would never end.
    if not stat.S_ISREG(mode):
        raise OSError("not a file")
    kind = "executable" if mode & stat.S_IXUSR else "file"
    with path.open("rb") as file:
        return [kind, hashlib.file_digest(file, "sha256").hexdigest()]


def fingerprint(root: Path) -> str:
    """Return a SHA-256 over what decides the result of the check of this checkout.

    These are the files that Git tracks or would add, Python, the platform and the
    variables that switch tests on. `uv.lock`, one of the files, names the tools.
    """
    listed = _git(
        root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"
    ).split(b"\0")
    names = [os.fsdecode(name) for name in listed if name]
    state = {
        "python": sys.version,
        "platform": platform.platform(),
        "variables": {
            name: value
            for name, value in os.environ.items()
            if name.startswith(VARIABLE_PREFIX)
        },
        "files": {name: found for name in names if (found := _describe(root / name))},
    }
    # JSON keeps names and contents apart, and the order of the keys is fixed.
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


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
    except (OSError, ValueError, subprocess.CalledProcessError):
        return None
    oldest = datetime.now(UTC) - PASS_COUNTS_FOR
    times = [passed for other, passed in passes if other == checked]
    return max((passed for passed in times if passed >= oldest), default=None)


def _save_pass(record: Path, checked: str) -> None:
    """Add a passed check to the record, which is replaced at once."""
    passes = [*_read_passes(record), (checked, datetime.now().astimezone())]
    content = [
        {FINGERPRINT_KEY: other, PASSED_KEY: passed.isoformat(timespec="seconds")}
        for other, passed in passes[-KEPT_PASSES:]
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


def _try_fingerprint(root: Path) -> str | None:
    try:
        return fingerprint(root)
    except (OSError, subprocess.CalledProcessError):
        return None


def _remember(root: Path, before: str | None) -> None:
    """Save that the check has passed, or say why that is left out."""
    after = _try_fingerprint(root)
    if before is None or after is None:
        problem = (
            "the checked files have no fingerprint "
            "(Git has to list them, and each has to be readable)"
        )
    elif before != after:
        problem = "files changed during the check"
    else:
        try:
            _save_pass(_record_path(root), after)
        except (OSError, ValueError, subprocess.CalledProcessError):
            problem = (
                f"{RECORD_NAME} in the common folder of Git cannot be used; remove it"
            )
        else:
            return
    print(f"The result is not remembered: {problem}.", file=sys.stderr, flush=True)


def main(argv: Sequence[str] | None = None) -> int:
    """Run checks; return 0 on success, 1 on failure, or 2 for invalid usage."""
    parser = argparse.ArgumentParser(description=__doc__)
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
    before = _try_fingerprint(root)
    if arguments.unless_passed and before and (passed := _last_pass(root, before)):
        print(
            f"The full check passed for the same files at {passed.astimezone():%H:%M}; "
            f"without {UNLESS_PASSED} it runs again.",
            flush=True,
        )
        return 0
    status = run_checks(root)
    if status == 0:
        _remember(root, before)
    return status


if __name__ == "__main__":
    raise SystemExit(main())

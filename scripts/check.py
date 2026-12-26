"""Run the project checks without changing source or its lock file."""

import argparse
import contextlib
import os
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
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


def main(argv: Sequence[str] | None = None) -> int:
    """Run checks; return 0 on success, 1 on failure, or 2 for invalid usage."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    return run_checks(Path(__file__).resolve().parent.parent)


if __name__ == "__main__":
    raise SystemExit(main())

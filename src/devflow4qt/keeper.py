"""Hold a program and everything below it, as a small program of its own.

`process.run()` starts `python -I -S keeper.py PIPE GRACE PROGRAM ARG...` in a session of
its own. PIPE is the number of an open pipe whose other end only the tool holds, so it
closes when the tool closes it and also when the tool is killed. Nothing of the package
can be imported here.
"""

import os
import select
import signal
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from signal import Signals
from typing import Final

REQUESTS: Final = frozenset({Signals.SIGINT, Signals.SIGTERM, Signals.SIGHUP})
PROC: Final = Path("/proc")
NOT_STARTED: Final = 127  # as a shell says it
_ENDED: Final = "Z"  # the state of a process that waits for its parent
_NEXT_LOOK_S: Final = 0.1


def main(arguments: Sequence[str]) -> int:
    """Run a program to its end, or until the tool or a signal asks to stop.

    Args:
        arguments: The pipe, the grace in seconds, the program and its arguments.

    Returns:
        The status of the program as a shell says it, never 0 after a request to stop.
    """
    pipe, grace, program = int(arguments[0]), float(arguments[1]), arguments[2:]
    signals = _note_signals()
    try:
        child = subprocess.Popen(program)
    except OSError as error:
        sys.stderr.write(f"{program[0]}: {error.strerror}\n")
        return NOT_STARTED
    status = shell_status(-Signals.SIGTERM)  # unless the program ends itself
    try:
        if ends_itself(child, pipe, signals):
            status = shell_status(child.returncode)
    finally:
        # Also after a failure: when a closed pipe kills Ninja, CMake ends, but no job.
        # And after a fault of the keeper, or nobody would hold the program any more.
        if status != 0:
            end_session(os.getpid(), grace)
    return status


def _note_signals() -> int:
    """Return a pipe that gets the number of each signal that the keeper has to know."""
    signals, writer = os.pipe()
    os.set_blocking(writer, False)
    signal.set_wakeup_fd(writer)
    heeded = {n for n in REQUESTS if signal.getsignal(n) is not signal.SIG_IGN}
    for number in (Signals.SIGCHLD, *heeded):
        # Not SIG_IGN, which the program would inherit.
        signal.signal(number, lambda *_: None)
    # The caller can have blocked them, and a program inherits that too.
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {Signals.SIGCHLD, *REQUESTS})
    return signals


def ends_itself(child: subprocess.Popen[bytes], pipe: int, signals: int) -> bool:
    """Wait for the end of a program.

    Args:
        child: The program.
        pipe: Closes when the program has to stop.
        signals: Gives the numbers of signals, with SIGCHLD when the program has ended.

    Returns:
        False when it has to stop, by the pipe or by a signal, also when it has ended
        meanwhile.
    """
    events = select.poll()  # `select()` takes no number above 1023
    events.register(pipe, select.POLLIN)
    events.register(signals, select.POLLIN)
    while True:
        # First, since a request that is already there wins over the end.
        has_ended = child.poll() is not None
        ready = [number for number, _ in events.poll(0 if has_ended else None)]
        if pipe in ready:
            return False
        if signals in ready and not REQUESTS.isdisjoint(os.read(signals, 1024)):
            return False
        if has_ended:
            return True


def shell_status(returncode: int) -> int:
    """Turn a return code of `subprocess` into the status that a shell would say."""
    return returncode if returncode >= 0 else 128 - returncode


def end_session(session: int, grace: float) -> None:
    """Ask every process of a session to stop, and return when none is left.

    Args:
        session: The number of its leader, which is left alone.
        grace: The seconds after which processes are killed.
    """
    deadline = time.monotonic() + grace
    asked: set[int] = set()
    foreign: set[int] = set()

    def look() -> set[int]:
        return set(session_members(session)) - foreign

    # Twice, since a process can start another one and end while the list is read.
    while members := look() or look():
        overdue = time.monotonic() >= deadline
        # Only one request for each, since another one could disturb its cleaning up.
        # In the order of their start, or a program sees its child end and goes on.
        for member in sorted(members if overdue else members - asked):
            try:
                os.kill(member, Signals.SIGKILL if overdue else Signals.SIGTERM)
            except ProcessLookupError:
                pass  # it has just ended
            except PermissionError:
                foreign.add(member)  # of another user, as below `sudo`
        asked |= members
        time.sleep(_NEXT_LOOK_S)


def session_members(session: int) -> list[int]:
    """Return the running processes of a session without its leader."""
    processes = _read_proc() if (PROC / "self" / "stat").exists() else _ask_ps()
    return [
        process
        for process, its_session, state in processes
        if its_session == session != process and state != _ENDED
    ]


def _read_proc() -> Iterator[tuple[int, int, str]]:
    """Yield the number, the session and the state of every process."""
    for folder in PROC.iterdir():
        if folder.name.isdecimal():
            try:
                stat = (folder / "stat").read_text("utf-8", errors="replace")
            except OSError:
                continue  # it has just ended
            # The name before the last parenthesis can hold anything.
            state, _parent, _group, session = stat.rpartition(")")[2].split()[:4]
            yield int(folder.name), int(session), state


def _ask_ps() -> Iterator[tuple[int, int, str]]:
    """Yield the same as `_read_proc()` on a system without `/proc`."""
    processes = subprocess.run(
        ["ps", "-A", "-o", "pid=,stat="],
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    for line in processes.stdout.splitlines():
        process, state = line.split()
        try:
            session = os.getsid(int(process))
        except OSError:
            continue  # it has just ended, as `ps` itself
        yield int(process), session, state[0]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

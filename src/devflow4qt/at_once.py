"""Several questions to programs at the same time, in threads."""

import os
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Final

from devflow4qt.process import stop_questions

_MOST_AT_ONCE: Final = 8
_NEXT_LOOK: Final = 0.1  # seconds


def at_once[T, R](
    work: Callable[[T], R],
    items: Sequence[T],
    *,
    jobs: int | None = None,
    each: Callable[[T, R], None] | None = None,
    waiting: Callable[[int], None] | None = None,
) -> list[R]:
    """Call a function for each item, several at the same time.

    They run in threads.

    Args:
        work: Only asks programs, with `ask_bytes()` or with `ask()` without a lock, and
            returns a value. It prints nothing and starts nothing else, because writing
            and a keeper work only in the main thread.
        items: What it gets, one after the other.
        jobs: How many of them run at the same time at most; None for as many as the tool
            has processors, at most eight.
        each: Gets every item with its result, in the order of the items, as soon as all
            before it are there. It runs in the main thread and may print.
        waiting: Gets about every 0.1 seconds the number of items that are done, in
            whatever order. It runs in the main thread and may print.

    Returns:
        The results in the order of the items.

    Raises:
        Stopped: A signal has asked the tool to stop, and no program is left.
        Exception: What `work` has raised for the first item with an error, or what `each`
            or `waiting` has raised. Then the programs that are running are stopped, the
            items that still wait never begin, and nothing is running any more. An error of
            `work` counts only when all items before this one are done; until then others
            begin.
    """
    pool = ThreadPoolExecutor(
        min(processors(), _MOST_AT_ONCE) if jobs is None else jobs
    )
    try:
        futures = [pool.submit(work, item) for item in items]
        next_call = time.monotonic() + _NEXT_LOOK

        def look() -> None:
            nonlocal next_call
            if waiting and time.monotonic() >= next_call:
                next_call = time.monotonic() + _NEXT_LOOK
                waiting(sum(future.done() for future in futures))

        results = []
        for item, future in zip(items, futures, strict=True):
            results.append(_result_of(future, look))
            if each:
                each(item, results[-1])
        return results
    finally:
        # After a success nothing is left to stop. Otherwise nobody wants these answers.
        with stop_questions():
            pool.shutdown(cancel_futures=True)


def processors() -> int:
    """Return how many processors the tool may use, which can be fewer than there are."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1  # macOS


def _result_of[R](future: Future[R], look: Callable[[], None]) -> R:
    """Wait for a thread, and return or raise what it has come to.

    A signal that comes just before the wait, or to another thread, does not interrupt it,
    and is noted only afterwards. So there is a look from time to time.
    """
    while wait((future,), _NEXT_LOOK).not_done:
        look()
    look()  # also when the items end so quickly that no wait is left
    return future.result()

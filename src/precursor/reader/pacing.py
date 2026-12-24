"""Send many requests without exceeding free limits, and stop cleanly when a limit is reached."""

from __future__ import annotations

import threading
import time
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from precursor.reader.client import (
    MissingReplyError,
    ModelClient,
    ModelError,
    QuotaError,
    Reply,
    Request,
)


@dataclass
class Outcome:
    replies: dict[str, Reply] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    wasted: Counter[str] = field(default_factory=Counter)  # attempts without a reply, by reason
    stopped: str | None = None


class Pacer:
    """Spaces request starts evenly and lets everyone wait out a per-minute limit together."""

    def __init__(self, per_minute: float) -> None:
        self.gap = 60 / per_minute
        self.next_start = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            start = max(time.monotonic(), self.next_start)
            self.next_start = start + self.gap
        time.sleep(max(0.0, start - time.monotonic()))

    def hold(self, seconds: float) -> None:
        with self.lock:
            self.next_start = max(self.next_start, time.monotonic() + seconds)


def run_all(
    client: ModelClient,
    requests: Sequence[Request],
    *,
    per_minute: float,
    workers: int = 6,
    attempts: int = 4,
    max_failures_in_a_row: int = 6,
    on_reply: Callable[[Reply], None] = lambda _: None,
) -> Outcome:
    outcome, pacer = Outcome(), Pacer(per_minute)
    lock, stop = threading.Lock(), threading.Event()
    in_a_row = 0

    def keep(request: Request, reply: Reply) -> None:
        with lock:
            outcome.replies[request.id] = reply
            on_reply(reply)

    def send(request: Request) -> None:
        nonlocal in_a_row
        # Limits apply to asking. A reply we already hold costs nothing, so it never waits.
        if reply := client.stored(request):
            return keep(request, reply)
        for attempt in range(attempts):
            if stop.is_set():
                return
            pacer.wait()
            try:
                reply = client.complete(request)
            except MissingReplyError as error:  # a rebuild never asks, so trying again is no use
                with lock:
                    outcome.failures.append(str(error))
                return
            except QuotaError as error:
                with lock:
                    outcome.wasted[str(error)] += 1
                if error.daily:
                    outcome.stopped = f"daily limit: {error}"
                    stop.set()
                    return
                pacer.hold(error.retry_after + 1)
                last = str(error)
            except ModelError as error:
                with lock:
                    outcome.wasted[str(error)] += 1
                pacer.hold(2**attempt)
                last = str(error)
            else:
                with lock:
                    in_a_row = 0
                return keep(request, reply)
        with lock:
            in_a_row += 1
            outcome.failures.append(f"{request.id[:12]} {last}")
            if in_a_row >= max_failures_in_a_row:
                outcome.stopped = f"{in_a_row} failures in a row, last: {last}"
                stop.set()

    with ThreadPoolExecutor(workers) as pool:
        for future in [pool.submit(send, r) for r in requests]:
            future.result()
    return outcome

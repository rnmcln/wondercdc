"""Spacing of consecutive requests.

The package does not send requests.  Callers that do can use
:class:`MinimumInterval` to keep a fixed gap between them.  CDC's API page asks
automated clients to send queries one at a time and states that a query every
two minutes gives the system good recovery time; the default follows that
guidance.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

__all__ = ["MinimumInterval", "CDC_RECOMMENDED_INTERVAL"]

#: Seconds between automated queries suggested on CDC's WONDER API page.
CDC_RECOMMENDED_INTERVAL = 120.0


class MinimumInterval:
    """Block until at least ``seconds`` have passed since the previous call.

    >>> pace = MinimumInterval(0)
    >>> pace.wait()
    0.0
    """

    def __init__(self, seconds: float = CDC_RECOMMENDED_INTERVAL,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        if seconds < 0:
            raise ValueError("interval must be non-negative")
        self.seconds = float(seconds)
        self._clock = clock
        self._sleep = sleep
        self._last: Optional[float] = None

    def wait(self) -> float:
        """Sleep as needed and return the time slept, in seconds."""
        now = self._clock()
        slept = 0.0
        if self._last is not None:
            remaining = self.seconds - (now - self._last)
            if remaining > 0:
                self._sleep(remaining)
                slept = remaining
                now = self._clock()
        self._last = now
        return slept

"""Small in-process circuit breaker for optional upstream services.

After `failure_threshold` consecutive failures the breaker opens and calls are skipped for
`reset_timeout_sec`; the next call after that is a trial (half-open). One success closes it.
State is per process, which is enough to stop every request from waiting out a long timeout.
"""

import time
from collections.abc import Callable


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        reset_timeout_sec: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_timeout_sec = reset_timeout_sec
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        return self._opened_at is not None and self._clock() - self._opened_at < self.reset_timeout_sec

    def allow(self) -> bool:
        """False while open. After the cool-down one trial call is let through (half-open)."""
        if self._opened_at is None:
            return True
        if self._clock() - self._opened_at >= self.reset_timeout_sec:
            # Half-open: allow a trial, and re-arm the timer so concurrent callers do not all pile in.
            self._opened_at = self._clock()
            return True
        return False

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.failure_threshold:
            self._opened_at = self._clock()

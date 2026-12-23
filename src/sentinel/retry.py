"""Retry with validated exponential backoff, post-jitter cap, and total budget."""

from __future__ import annotations

import asyncio
import math
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sentinel.interfaces import FeedUnavailable, HealthChecker, HealthResult, Status

Sleep = Callable[[float], Awaitable[None]]
Clock = Callable[[], float]


def _validate_finite_number(
    value: object,
    *,
    name: str,
    minimum: float | None = None,
    strictly_greater_than: float | None = None,
    strictly_less_than: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite real number")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be finite")
    if minimum is not None and numeric < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    if strictly_greater_than is not None and numeric <= strictly_greater_than:
        raise ValueError(f"{name} must be > {strictly_greater_than}")
    if strictly_less_than is not None and numeric >= strictly_less_than:
        raise ValueError(f"{name} must be < {strictly_less_than}")
    return numeric


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: float = 0.1             # seconds before the first retry
    multiplier: float = 2.0             # 0.1s -> 0.2s -> 0.4s ...
    max_delay: float = 2.0              # ceiling so backoff (including jitter) can't grow forever
    jitter: float = 0.1                 # +/- 10% randomization, clamped to [0, max_delay]
    attempt_timeout: float = 1.0        # per-attempt deadline
    total_timeout: float | None = None  # optional end-to-end budget across attempts + sleeps

    def __post_init__(self) -> None:
        if isinstance(self.max_attempts, bool) or not isinstance(self.max_attempts, int) or self.max_attempts < 1:
            raise ValueError("max_attempts must be an integer >= 1")
        _validate_finite_number(self.base_delay, name="base_delay", minimum=0.0)
        _validate_finite_number(self.multiplier, name="multiplier", minimum=1.0)
        _validate_finite_number(self.max_delay, name="max_delay", minimum=0.0)
        _validate_finite_number(self.jitter, name="jitter", minimum=0.0, strictly_less_than=1.0)
        _validate_finite_number(self.attempt_timeout, name="attempt_timeout", strictly_greater_than=0.0)
        if self.total_timeout is not None:
            _validate_finite_number(self.total_timeout, name="total_timeout", strictly_greater_than=0.0)

    def delay_for(self, retry_number: int, rng: random.Random) -> float:
        """Seconds to wait before retry ``retry_number`` (1 = first retry).

        Avoids floating-point overflow for large retry numbers and caps the
        final post-jitter delay to ``[0.0, self.max_delay]``.
        """
        if isinstance(retry_number, bool) or not isinstance(retry_number, int) or retry_number < 1:
            raise ValueError("retry_number must be an integer >= 1")

        if self.base_delay == 0.0 or self.max_delay == 0.0:
            return 0.0

        if self.multiplier == 1.0 or retry_number == 1:
            delay = min(self.base_delay, self.max_delay)
        else:
            exponent = retry_number - 1
            try:
                raw = self.base_delay * (self.multiplier ** exponent)
            except OverflowError:
                delay = self.max_delay
            else:
                delay = self.max_delay if (not math.isfinite(raw) or raw > self.max_delay) else raw

        if self.jitter:
            delay *= rng.uniform(1.0 - self.jitter, 1.0 + self.jitter)

        return min(max(delay, 0.0), self.max_delay)


async def check_with_retry(
    checker: HealthChecker,
    policy: RetryPolicy = RetryPolicy(),
    *,
    sleep: Sleep = asyncio.sleep,
    rng: random.Random | None = None,
    clock: Clock = time.monotonic,
) -> HealthResult:
    """Run ``checker.check_health()``, retrying transient failures per ``policy``.

    Never raises for ``FeedUnavailable`` or timeouts: exhausting retries or the
    optional ``total_timeout`` budget produces a ``DOWN`` result so sibling
    checks keep running. ``asyncio.CancelledError`` and unexpected exceptions
    always propagate.
    """
    rng = rng or random.Random()
    last_error = ""
    attempts_made = 0
    deadline = (clock() + policy.total_timeout) if policy.total_timeout is not None else None

    for attempt in range(1, policy.max_attempts + 1):
        effective_timeout = policy.attempt_timeout
        if deadline is not None:
            remaining = deadline - clock()
            if remaining <= 0:
                if not last_error:
                    last_error = "total retry budget exhausted before attempt"
                break
            effective_timeout = min(policy.attempt_timeout, remaining)

        attempts_made = attempt
        try:
            async with asyncio.timeout(effective_timeout):
                detail = await checker.check_health()
        except TimeoutError:
            if deadline is not None and effective_timeout < policy.attempt_timeout:
                last_error = f"timed out after {effective_timeout:.3f}s (total retry budget exhausted)"
            else:
                last_error = f"timed out after {policy.attempt_timeout}s"
        except FeedUnavailable as exc:
            last_error = str(exc)
        else:
            return HealthResult(checker.name, Status.HEALTHY, attempts_made, detail)

        if attempt < policy.max_attempts:
            delay = policy.delay_for(attempt, rng)
            if deadline is not None:
                remaining = deadline - clock()
                if remaining <= 0 or delay >= remaining:
                    last_error = f"{last_error} (total retry budget exhausted)"
                    break
            await sleep(delay)

    return HealthResult(
        checker.name,
        Status.DOWN,
        attempts_made,
        last_error or "total retry budget exhausted",
    )

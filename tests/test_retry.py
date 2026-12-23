"""Tests for hardened RetryPolicy validation, post-jitter cap, and total retry budget."""

import asyncio
import math
import random

import pytest

from sentinel.interfaces import FeedUnavailable, Status
from sentinel.retry import RetryPolicy, check_with_retry
from sentinel.simulation import (
    FakeClock,
    ScriptedHealthChecker,
    ScriptedOutcome,
    persistent_outage_checker,
    timeout_checker,
    transient_outage_checker,
    unexpected_error_checker,
)


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"max_attempts": 0}, "max_attempts"),
        ({"max_attempts": -2}, "max_attempts"),
        ({"max_attempts": True}, "max_attempts"),
        ({"base_delay": -0.1}, "base_delay"),
        ({"base_delay": float("nan")}, "base_delay"),
        ({"base_delay": float("inf")}, "base_delay"),
        ({"multiplier": 0.5}, "multiplier"),
        ({"multiplier": float("nan")}, "multiplier"),
        ({"multiplier": float("inf")}, "multiplier"),
        ({"max_delay": -1.0}, "max_delay"),
        ({"max_delay": float("inf")}, "max_delay"),
        ({"jitter": -0.01}, "jitter"),
        ({"jitter": 1.0}, "jitter"),
        ({"jitter": float("nan")}, "jitter"),
        ({"attempt_timeout": 0.0}, "attempt_timeout"),
        ({"attempt_timeout": -1.0}, "attempt_timeout"),
        ({"attempt_timeout": float("inf")}, "attempt_timeout"),
        ({"total_timeout": 0.0}, "total_timeout"),
        ({"total_timeout": -0.5}, "total_timeout"),
        ({"total_timeout": float("nan")}, "total_timeout"),
    ],
)
def test_retry_policy_rejects_invalid_parameters(kwargs: dict, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        RetryPolicy(**kwargs)


def test_delay_for_caps_post_jitter_and_handles_large_exponents() -> None:
    policy = RetryPolicy(
        max_attempts=10,
        base_delay=1.5,
        multiplier=10.0,
        max_delay=2.0,
        jitter=0.5,
    )
    rng = random.Random(42)
    for retry_number in [1, 2, 3, 10, 1000, 100_000]:
        for _ in range(50):
            delay = policy.delay_for(retry_number, rng)
            assert math.isfinite(delay)
            assert 0.0 <= delay <= policy.max_delay

    assert RetryPolicy(base_delay=0.0, max_delay=2.0).delay_for(5, random.Random(1)) == 0.0
    assert RetryPolicy(base_delay=1.0, max_delay=0.0).delay_for(5, random.Random(1)) == 0.0

    with pytest.raises(ValueError, match="retry_number"):
        policy.delay_for(0, rng)


async def test_transient_recovery_with_fake_clock_and_no_final_sleep() -> None:
    clock = FakeClock()
    checker = transient_outage_checker(failures=2)
    policy = RetryPolicy(max_attempts=4, base_delay=0.2, multiplier=2.0, max_delay=1.0, jitter=0.0)

    result = await check_with_retry(
        checker,
        policy,
        sleep=clock.sleep,
        rng=random.Random(7),
        clock=clock.monotonic,
    )
    assert result.status is Status.HEALTHY
    assert result.attempts == 3
    assert checker.calls == 3
    assert clock.sleeps == [0.2, 0.4]


async def test_persistent_outage_never_sleeps_after_final_attempt() -> None:
    clock = FakeClock()
    checker = persistent_outage_checker()
    policy = RetryPolicy(max_attempts=3, base_delay=0.1, multiplier=2.0, jitter=0.0)

    result = await check_with_retry(
        checker,
        policy,
        sleep=clock.sleep,
        rng=random.Random(7),
        clock=clock.monotonic,
    )
    assert result.status is Status.DOWN
    assert result.attempts == 3
    assert len(clock.sleeps) == 2


async def test_total_retry_budget_stops_before_exhausting_budget_on_sleep() -> None:
    clock = FakeClock()

    class SlowFailChecker:
        name = "budget-feed"

        def __init__(self) -> None:
            self.calls = 0

        async def check_health(self) -> str:
            self.calls += 1
            clock.advance(0.4)
            raise FeedUnavailable(f"fail #{self.calls}")

    checker = SlowFailChecker()
    policy = RetryPolicy(
        max_attempts=5,
        base_delay=0.3,
        multiplier=2.0,
        max_delay=2.0,
        jitter=0.0,
        attempt_timeout=1.0,
        total_timeout=1.0,
    )

    result = await check_with_retry(
        checker,
        policy,
        sleep=clock.sleep,
        rng=random.Random(1),
        clock=clock.monotonic,
    )
    # Attempt 1 consumes 0.4s (rem 0.6s) -> sleep 0.3s (rem 0.3s)
    # Attempt 2 consumes 0.4s -> clock at 1.1s (rem -0.1s) -> stops immediately, no second sleep
    assert result.status is Status.DOWN
    assert result.attempts == 2
    assert checker.calls == 2
    assert clock.sleeps == [0.3]
    assert "total retry budget exhausted" in result.detail


async def test_total_retry_budget_skips_sleep_that_would_exceed_remaining_budget() -> None:
    clock = FakeClock()
    checker = persistent_outage_checker()
    policy = RetryPolicy(
        max_attempts=3,
        base_delay=0.5,
        multiplier=2.0,
        max_delay=2.0,
        jitter=0.0,
        attempt_timeout=1.0,
        total_timeout=0.4,
    )

    result = await check_with_retry(
        checker,
        policy,
        sleep=clock.sleep,
        rng=random.Random(1),
        clock=clock.monotonic,
    )
    assert result.status is Status.DOWN
    assert result.attempts == 1
    assert clock.sleeps == []
    assert "total retry budget exhausted" in result.detail


async def test_attempt_timeout_produces_down() -> None:
    checker = timeout_checker(delay=0.2)
    policy = RetryPolicy(max_attempts=2, base_delay=0.0, jitter=0.0, attempt_timeout=0.01)

    result = await check_with_retry(checker, policy, rng=random.Random(1))
    assert result.status is Status.DOWN
    assert result.attempts == 2
    assert "timed out" in result.detail


async def test_unexpected_exception_propagates_and_is_not_swallowed() -> None:
    checker = unexpected_error_checker(exc=ValueError("bad parse bug"))
    policy = RetryPolicy(max_attempts=3, base_delay=0.0, jitter=0.0)

    with pytest.raises(ValueError, match="bad parse bug"):
        await check_with_retry(checker, policy)


async def test_cancellation_propagates_during_check_and_during_sleep() -> None:
    started = asyncio.Event()

    class HangingChecker:
        name = "hang"

        async def check_health(self) -> str:
            started.set()
            await asyncio.sleep(10)
            return "never"

    task = asyncio.create_task(check_with_retry(HangingChecker(), RetryPolicy(attempt_timeout=5.0)))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    sleep_started = asyncio.Event()

    async def blocking_sleep(_: float) -> None:
        sleep_started.set()
        await asyncio.sleep(10)

    failing = ScriptedHealthChecker(
        "fail-then-sleep",
        [ScriptedOutcome(error=FeedUnavailable("down"))],
    )
    sleep_task = asyncio.create_task(
        check_with_retry(failing, RetryPolicy(max_attempts=3, base_delay=1.0), sleep=blocking_sleep)
    )
    await sleep_started.wait()
    sleep_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await sleep_task

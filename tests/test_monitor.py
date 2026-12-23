"""Tests for monitor.py TaskGroup concurrency, ordering, sibling isolation, and empty set."""

import asyncio
import random

import pytest

from sentinel.interfaces import FeedUnavailable, Status
from sentinel.monitor import HealthReport, run_health_checks
from sentinel.retry import RetryPolicy
from sentinel.simulation import (
    FakeClock,
    ScriptedHealthChecker,
    ScriptedOutcome,
    persistent_outage_checker,
    timeout_checker,
    unexpected_error_checker,
)


async def test_empty_checker_set_returns_healthy_empty_report() -> None:
    report = await run_health_checks([])
    assert isinstance(report, HealthReport)
    assert report.results == ()
    assert report.healthy is True
    assert report.down == ()


async def test_input_ordering_preserved_regardless_of_completion_order() -> None:
    async def fast_sleep(delay: float) -> None:
        await asyncio.sleep(delay)

    slow_first = ScriptedHealthChecker(
        "first-slow",
        [ScriptedOutcome(reading="ok-1", delay=0.03)],
        sleep=fast_sleep,
    )
    fast_second = ScriptedHealthChecker(
        "second-fast",
        [ScriptedOutcome(reading="ok-2", delay=0.0)],
        sleep=fast_sleep,
    )
    medium_third = ScriptedHealthChecker(
        "third-medium",
        [ScriptedOutcome(reading="ok-3", delay=0.01)],
        sleep=fast_sleep,
    )

    report = await run_health_checks(
        [slow_first, fast_second, medium_third],
        RetryPolicy(max_attempts=1, attempt_timeout=1.0),
    )
    assert [r.feed for r in report.results] == ["first-slow", "second-fast", "third-medium"]
    assert report.healthy is True


async def test_expected_outages_and_timeouts_do_not_cancel_siblings() -> None:
    clock = FakeClock()
    healthy = ScriptedHealthChecker("healthy-feed", [ScriptedOutcome(reading="ok [synthetic]")])
    down = persistent_outage_checker("down-feed")
    slow = timeout_checker("slow-feed", delay=0.2)

    policy = RetryPolicy(max_attempts=2, base_delay=0.01, jitter=0.0, attempt_timeout=0.02)
    report = await run_health_checks(
        [healthy, down, slow],
        policy,
        sleep=clock.sleep,
        rng=random.Random(1),
        clock=clock.monotonic,
    )

    assert [r.feed for r in report.results] == ["healthy-feed", "down-feed", "slow-feed"]
    assert report.results[0].status is Status.HEALTHY
    assert report.results[1].status is Status.DOWN
    assert report.results[2].status is Status.DOWN
    assert report.healthy is False
    assert [r.feed for r in report.down] == ["down-feed", "slow-feed"]


async def test_unexpected_exception_surfaces_as_exception_group() -> None:
    sibling_cancelled = False
    sibling_started = asyncio.Event()

    class WaitingSibling:
        name = "waiting-sibling"

        async def check_health(self) -> str:
            nonlocal sibling_cancelled
            sibling_started.set()
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                sibling_cancelled = True
                raise
            return "ok"

    class BugAfterSiblingStarts:
        name = "buggy"

        async def check_health(self) -> str:
            await sibling_started.wait()
            raise RuntimeError("unexpected programming bug")

    with pytest.raises(ExceptionGroup) as exc_info:
        await run_health_checks(
            [WaitingSibling(), BugAfterSiblingStarts()],
            RetryPolicy(max_attempts=2, base_delay=0.0, jitter=0.0),
        )

    assert any(isinstance(e, RuntimeError) for e in exc_info.value.exceptions)
    assert sibling_cancelled is True


async def test_monitor_cancellation_propagates_cleanly() -> None:
    started = asyncio.Event()

    async def slow_sleep(_: float) -> None:
        started.set()
        await asyncio.sleep(10)

    failing = ScriptedHealthChecker("failing", [ScriptedOutcome(error=FeedUnavailable("down"))])
    task = asyncio.create_task(
        run_health_checks([failing], RetryPolicy(max_attempts=3, base_delay=1.0), sleep=slow_sleep)
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

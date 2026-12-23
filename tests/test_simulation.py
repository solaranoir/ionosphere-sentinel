"""Tests for deterministic simulation feeds and reusable scripted fault scenarios."""

import random
from datetime import datetime, timedelta, timezone

from sentinel.contracts import Availability, Freshness, Integrity
from sentinel.evaluators import (
    FreshnessPolicy,
    compose_instrument_health,
    evaluate_freshness,
    evaluate_integrity,
)
from sentinel.interfaces import Status
from sentinel.monitor import run_health_checks
from sentinel.retry import RetryPolicy, check_with_retry
from sentinel.simulation import (
    FakeClock,
    IonosondeFeed,
    SolarWindFeed,
    SunspotFeed,
    invalid_evidence_checker,
    persistent_outage_checker,
    stale_observation_checker,
    transient_outage_checker,
)


async def test_synthetic_feeds_are_reproducible_and_labeled() -> None:
    sw_a = SolarWindFeed(latency=0.0, rng=random.Random(123))
    sw_b = SolarWindFeed(latency=0.0, rng=random.Random(123))
    assert sw_a.is_synthetic is True
    reading_a = await sw_a.check_health()
    reading_b = await sw_b.check_health()
    assert reading_a == reading_b
    assert "[synthetic]" in reading_a

    ssn = SunspotFeed(latency=0.0, rng=random.Random(123))
    assert ssn.is_synthetic is True
    assert "[synthetic]" in await ssn.check_health()

    ion = IonosondeFeed(station="BC840", schedule=[True, True], latency=0.0, rng=random.Random(123))
    assert ion.is_synthetic is True
    clock = FakeClock()
    res = await check_with_retry(
        ion,
        RetryPolicy(max_attempts=3, base_delay=0.05, jitter=0.0),
        sleep=clock.sleep,
        rng=random.Random(1),
        clock=clock.monotonic,
    )
    assert res.status is Status.HEALTHY
    assert res.attempts == 3
    assert "[synthetic]" in res.detail


async def test_scripted_fault_scenarios_repeat_deterministically() -> None:
    now = datetime(2026, 12, 23, 18, 0, 0, tzinfo=timezone.utc)
    policy = FreshnessPolicy(max_age_seconds=300.0, policy_version="2026.1")
    retry_policy = RetryPolicy(max_attempts=3, base_delay=0.1, jitter=0.0)

    def run_once() -> tuple[list[tuple[str, Status, int]], Freshness, Integrity]:
        clock = FakeClock(utc_start=now)
        transient = transient_outage_checker("transient", failures=2, observation_at=now, sleep=clock.sleep)
        down = persistent_outage_checker("down", sleep=clock.sleep)
        stale = stale_observation_checker("stale", observation_at=now - timedelta(minutes=20), sleep=clock.sleep)
        invalid = invalid_evidence_checker("invalid", observation_at=now - timedelta(seconds=10), sleep=clock.sleep)
        return clock, transient, down, stale, invalid

    # Execute twice and verify bit-for-bit identical outcomes
    snapshots = []
    for _ in range(2):
        clock, transient, down, stale, invalid = run_once()
        report = await run_health_checks(
            [transient, down, stale, invalid],
            retry_policy,
            sleep=clock.sleep,
            rng=random.Random(99),
            clock=clock.monotonic,
        )
        stale_freshness = evaluate_freshness(stale.latest_observation_at, policy, clock=lambda: now)
        invalid_integrity = evaluate_integrity(invalid.latest_integrity_evidence, clock=lambda: now)

        stale_health = compose_instrument_health(
            instrument_id=stale.name,
            source="simulation",
            stage="normalization",
            availability=Availability.REACHABLE,
            checked_at=now,
            freshness_eval=stale_freshness,
            integrity_eval=evaluate_integrity(stale.latest_integrity_evidence, clock=lambda: now),
            last_observation_at=stale.latest_observation_at,
            last_success_at=now,
            attempts=1,
        )
        invalid_health = compose_instrument_health(
            instrument_id=invalid.name,
            source="simulation",
            stage="normalization",
            availability=Availability.REACHABLE,
            checked_at=now,
            freshness_eval=evaluate_freshness(invalid.latest_observation_at, policy, clock=lambda: now),
            integrity_eval=invalid_integrity,
            last_observation_at=invalid.latest_observation_at,
            last_success_at=now,
            attempts=1,
        )
        snapshots.append(
            (
                [(r.feed, r.status, r.attempts) for r in report.results],
                stale_health,
                invalid_health,
            )
        )

    assert snapshots[0] == snapshots[1]
    summary, stale_health, invalid_health = snapshots[0]
    assert summary == [
        ("transient", Status.HEALTHY, 3),
        ("down", Status.DOWN, 3),
        ("stale", Status.HEALTHY, 1),
        ("invalid", Status.HEALTHY, 1),
    ]
    assert stale_health.freshness is Freshness.STALE
    assert invalid_health.integrity is Integrity.INVALID

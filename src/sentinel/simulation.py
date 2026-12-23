"""Deterministic offline simulation feeds and scripted fault scenarios.

All feeds in this module are strictly synthetic and NEVER perform live network
I/O. Future real instrument adapters (GIRO, SILSO, etc.) will live in a
separate adapter namespace once source terms and schemas are verified.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sentinel.contracts import ensure_utc
from sentinel.evaluators import IntegrityEvidence
from sentinel.interfaces import FeedUnavailable
from sentinel.retry import Sleep


class FakeClock:
    """Deterministic monotonic + UTC clock and zero-wait async sleep for tests."""

    def __init__(
        self,
        *,
        monotonic_start: float = 0.0,
        utc_start: datetime | None = None,
    ) -> None:
        self._monotonic = float(monotonic_start)
        self._utc = (
            ensure_utc(utc_start, field_name="utc_start")
            if utc_start is not None
            else datetime(2026, 12, 23, 18, 0, 0, tzinfo=timezone.utc)
        )
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self._monotonic

    def utc(self) -> datetime:
        return self._utc

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("FakeClock cannot move backwards")
        self._monotonic += seconds
        self._utc += timedelta(seconds=seconds)

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(seconds)
        await asyncio.sleep(0)


class SolarWindFeed:
    """Simulates NOAA SWPC real-time solar wind speed and planetary K-index."""

    is_synthetic: bool = True

    def __init__(self, *, latency: float = 0.05, rng: random.Random | None = None) -> None:
        self.name = "solar-wind"
        self._latency = latency
        self._rng = rng or random.Random()

    async def check_health(self) -> str:
        await asyncio.sleep(self._latency)
        speed = self._rng.uniform(300, 700)
        kp = round(self._rng.uniform(0, 6) * 3) / 3  # Kp is reported in thirds
        return f"speed={speed:.0f} km/s, Kp={kp:.1f} [synthetic]"


class SunspotFeed:
    """Simulates the SILSO daily sunspot number, a proxy for solar cycle activity."""

    is_synthetic: bool = True

    def __init__(self, *, latency: float = 0.05, rng: random.Random | None = None) -> None:
        self.name = "sunspot-number"
        self._latency = latency
        self._rng = rng or random.Random()

    async def check_health(self) -> str:
        await asyncio.sleep(self._latency)
        ssn = self._rng.randint(80, 180)
        return f"SSN={ssn} [synthetic]"


class IonosondeFeed:
    """Simulates a GIRO ionosonde reporting foF2, the F2-layer critical frequency.

    Real ionosondes drop offline often, so this feed fails intermittently.

    Pass ``schedule`` for deterministic behavior: an iterable of booleans where
    True means "fail this call". Once the schedule runs out, calls succeed.
    Without a schedule, each call fails with probability ``failure_rate``.
    """

    is_synthetic: bool = True

    # Rough synthetic multiplier from foF2 to estimated MUF over a 3000 km path.
    # Not a production propagation model; see Sentinel Project Brief.
    M3000_FACTOR = 3.0

    def __init__(
        self,
        *,
        station: str = "BC840",
        schedule: Iterable[bool] | None = None,
        failure_rate: float = 0.4,
        latency: float = 0.05,
        rng: random.Random | None = None,
    ) -> None:
        self.name = f"ionosonde-{station}"
        self._schedule: Iterator[bool] | None = iter(schedule) if schedule is not None else None
        self._failure_rate = failure_rate
        self._latency = latency
        self._rng = rng or random.Random()
        self.calls = 0

    def _should_fail(self) -> bool:
        if self._schedule is not None:
            return next(self._schedule, False)
        return self._rng.random() < self._failure_rate

    async def check_health(self) -> str:
        self.calls += 1
        await asyncio.sleep(self._latency)
        if self._should_fail():
            raise FeedUnavailable(f"{self.name}: no ionogram received (call {self.calls})")
        fof2 = self._rng.uniform(4.0, 11.0)
        muf = fof2 * self.M3000_FACTOR
        return f"foF2={fof2:.1f} MHz, est. MUF(3000)={muf:.1f} MHz [synthetic]"


@dataclass(frozen=True, slots=True)
class ScriptedOutcome:
    """One deterministic call outcome for ``ScriptedHealthChecker``."""

    reading: str | None = None
    error: Exception | None = None
    delay: float = 0.0
    observation_at: datetime | None = None
    integrity_evidence: IntegrityEvidence | None = None

    def __post_init__(self) -> None:
        if self.reading is not None and self.error is not None:
            raise ValueError("ScriptedOutcome cannot specify both reading and error")
        if self.reading is None and self.error is None:
            raise ValueError("ScriptedOutcome must specify either reading or error")
        if self.observation_at is not None:
            object.__setattr__(
                self,
                "observation_at",
                ensure_utc(self.observation_at, field_name="observation_at"),
            )


class ScriptedHealthChecker:
    """Reusable deterministic checker supporting outages, timeouts, stale/invalid evidence."""

    is_synthetic: bool = True

    def __init__(
        self,
        name: str,
        outcomes: Sequence[ScriptedOutcome],
        *,
        repeat_last: bool = True,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if not outcomes:
            raise ValueError("outcomes must contain at least one ScriptedOutcome")
        self.name = name
        self._outcomes = tuple(outcomes)
        self._repeat_last = repeat_last
        self._sleep = sleep
        self.calls = 0
        self.latest_observation_at: datetime | None = None
        self.latest_integrity_evidence: IntegrityEvidence | None = None

    async def check_health(self) -> str:
        idx = self.calls
        self.calls += 1

        if idx < len(self._outcomes):
            outcome = self._outcomes[idx]
        elif self._repeat_last:
            outcome = self._outcomes[-1]
        else:
            outcome = ScriptedOutcome(reading=f"{self.name}: ok [synthetic]")

        if outcome.delay > 0:
            await self._sleep(outcome.delay)

        self.latest_observation_at = outcome.observation_at
        self.latest_integrity_evidence = outcome.integrity_evidence

        if outcome.error is not None:
            raise outcome.error
        assert outcome.reading is not None
        return outcome.reading


def transient_outage_checker(
    name: str = "transient-feed",
    *,
    failures: int = 2,
    reading: str = "recovered [synthetic]",
    observation_at: datetime | None = None,
    sleep: Sleep = asyncio.sleep,
) -> ScriptedHealthChecker:
    """Fail ``failures`` times with ``FeedUnavailable``, then recover."""
    outcomes = [
        ScriptedOutcome(error=FeedUnavailable(f"{name}: transient failure #{i + 1}"))
        for i in range(failures)
    ]
    outcomes.append(
        ScriptedOutcome(
            reading=reading,
            observation_at=observation_at,
            integrity_evidence=IntegrityEvidence(valid=True),
        )
    )
    return ScriptedHealthChecker(name, outcomes, repeat_last=True, sleep=sleep)


def persistent_outage_checker(
    name: str = "down-feed",
    *,
    message: str = "upstream unreachable",
    sleep: Sleep = asyncio.sleep,
) -> ScriptedHealthChecker:
    """Fail every call with ``FeedUnavailable``."""
    return ScriptedHealthChecker(
        name,
        [ScriptedOutcome(error=FeedUnavailable(f"{name}: {message}"))],
        repeat_last=True,
        sleep=sleep,
    )


def timeout_checker(
    name: str = "slow-feed",
    *,
    delay: float = 5.0,
    sleep: Sleep = asyncio.sleep,
) -> ScriptedHealthChecker:
    """Hang longer than ``attempt_timeout`` on every call."""
    return ScriptedHealthChecker(
        name,
        [ScriptedOutcome(reading=f"{name}: late [synthetic]", delay=delay)],
        repeat_last=True,
        sleep=sleep,
    )


def stale_observation_checker(
    name: str = "stale-feed",
    *,
    observation_at: datetime,
    reading: str = "stale reading [synthetic]",
    sleep: Sleep = asyncio.sleep,
) -> ScriptedHealthChecker:
    """Succeed at transport level while exposing an old observation timestamp."""
    return ScriptedHealthChecker(
        name,
        [
            ScriptedOutcome(
                reading=reading,
                observation_at=observation_at,
                integrity_evidence=IntegrityEvidence(valid=True),
            )
        ],
        repeat_last=True,
        sleep=sleep,
    )


def invalid_evidence_checker(
    name: str = "invalid-feed",
    *,
    observation_at: datetime | None = None,
    reason_code: str = "invalid_payload",
    detail: str = "schema mismatch",
    reading: str = "payload received [synthetic]",
    sleep: Sleep = asyncio.sleep,
) -> ScriptedHealthChecker:
    """Succeed at transport level while carrying explicit invalid integrity evidence."""
    return ScriptedHealthChecker(
        name,
        [
            ScriptedOutcome(
                reading=reading,
                observation_at=observation_at,
                integrity_evidence=IntegrityEvidence(
                    valid=False,
                    reason_code=reason_code,
                    detail=detail,
                ),
            )
        ],
        repeat_last=True,
        sleep=sleep,
    )


def unexpected_error_checker(
    name: str = "buggy-feed",
    *,
    exc: Exception | None = None,
    sleep: Sleep = asyncio.sleep,
) -> ScriptedHealthChecker:
    """Raise a non-FeedUnavailable bug exception to verify ExceptionGroup surfacing."""
    return ScriptedHealthChecker(
        name,
        [ScriptedOutcome(error=exc or RuntimeError(f"{name}: unexpected bug"))],
        repeat_last=True,
        sleep=sleep,
    )

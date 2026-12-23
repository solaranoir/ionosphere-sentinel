"""Structured, immutable health contracts and UTC temporal primitives.

These types sit alongside the legacy ``sentinel.interfaces`` contracts so
existing callers using ``HealthResult``, ``Status``, and ``HealthChecker``
remain unaffected while Radio Atlas and newer consumers adopt independent
availability, freshness, and integrity dimensions.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum

from sentinel.interfaces import HealthResult, Status

UtcClock = Callable[[], datetime]


def utc_now() -> datetime:
    """Return the current UTC-aware timestamp."""
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime, *, field_name: str = "timestamp") -> datetime:
    """Validate that ``value`` is timezone-aware and normalize it to UTC."""
    if not isinstance(value, datetime):
        raise TypeError(f"{field_name} must be a datetime instance")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware (UTC)")
    return value.astimezone(timezone.utc)


class Availability(StrEnum):
    """Connectivity / reachability of an instrument or pipeline stage."""

    REACHABLE = "reachable"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class Freshness(StrEnum):
    """Recency of an observation relative to its source cadence policy."""

    CURRENT = "current"
    STALE = "stale"
    UNKNOWN = "unknown"


class Integrity(StrEnum):
    """Validity of supplied payload or stage verification evidence."""

    VALID = "valid"
    INVALID = "invalid"
    UNKNOWN = "unknown"


class Coverage(StrEnum):
    """Analytical interval coverage (use-specific; not inferred from reachability)."""

    ADEQUATE = "adequate"
    LIMITED = "limited"
    UNKNOWN = "unknown"


class QualityLevel(StrEnum):
    """Use-specific quality classification (evaluated independently per domain)."""

    VERIFIED = "verified"
    DEGRADED = "degraded"
    COMPROMISED = "compromised"
    UNKNOWN = "unknown"


class PipelineStage(StrEnum):
    """Canonical pipeline stages for structured health observations."""

    CONNECTIVITY = "connectivity"
    TRANSPORT = "transport"
    NORMALIZATION = "normalization"
    COMMIT = "commit"
    STORAGE_GUARD = "storage_guard"
    ROLLUP = "rollup"
    API_DELIVERY = "api_delivery"


class ReasonCode(StrEnum):
    """Stable machine-readable reason codes for structured health outcomes."""

    OK = "ok"
    FEED_UNAVAILABLE = "feed_unavailable"
    TIMEOUT = "timeout"
    BUDGET_EXHAUSTED = "budget_exhausted"
    MISSING_OBSERVATION_TIME = "missing_observation_time"
    FUTURE_OBSERVATION_TIME = "future_observation_time"
    STALE_OBSERVATION = "stale_observation"
    INVALID_PAYLOAD = "invalid_payload"
    VALIDATION_ABSENT = "validation_absent"
    STORAGE_GUARD_PAUSED = "storage_guard_paused"
    HEARTBEAT_EXPIRED = "heartbeat_expired"
    QUIET_STREAM = "quiet_stream"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class UtcInterval:
    """Half-open UTC interval ``[start, end)`` with ``start < end``."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        start_utc = ensure_utc(self.start, field_name="start")
        end_utc = ensure_utc(self.end, field_name="end")
        if start_utc >= end_utc:
            raise ValueError("start must be strictly earlier than end for half-open [start, end)")
        object.__setattr__(self, "start", start_utc)
        object.__setattr__(self, "end", end_utc)

    @property
    def duration_seconds(self) -> float:
        """Interval duration in seconds."""
        return (self.end - self.start).total_seconds()

    def contains(self, timestamp: datetime) -> bool:
        """Return True iff ``start <= timestamp < end`` in UTC."""
        ts_utc = ensure_utc(timestamp, field_name="timestamp")
        return self.start <= ts_utc < self.end


@dataclass(frozen=True, slots=True)
class InstrumentHealth:
    """Immutable, structured health snapshot for an instrument or pipeline stage."""

    instrument_id: str
    source: str
    stage: PipelineStage | str
    checked_at: datetime
    last_observation_at: datetime | None = None
    last_success_at: datetime | None = None
    availability: Availability = Availability.UNKNOWN
    freshness: Freshness = Freshness.UNKNOWN
    integrity: Integrity = Integrity.UNKNOWN
    attempts: int = 0
    latency_ms: float | None = None
    error_code: str | None = None
    detail: str = ""
    policy_version: str = "1.0.0"
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for attr in ("instrument_id", "source", "stage", "policy_version"):
            val = getattr(self, attr)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{attr} must be a non-empty string")

        object.__setattr__(self, "checked_at", ensure_utc(self.checked_at, field_name="checked_at"))
        if self.last_observation_at is not None:
            object.__setattr__(
                self,
                "last_observation_at",
                ensure_utc(self.last_observation_at, field_name="last_observation_at"),
            )
        if self.last_success_at is not None:
            object.__setattr__(
                self,
                "last_success_at",
                ensure_utc(self.last_success_at, field_name="last_success_at"),
            )

        if not isinstance(self.availability, Availability):
            raise TypeError("availability must be an Availability enum member")
        if not isinstance(self.freshness, Freshness):
            raise TypeError("freshness must be a Freshness enum member")
        if not isinstance(self.integrity, Integrity):
            raise TypeError("integrity must be an Integrity enum member")

        if isinstance(self.attempts, bool) or not isinstance(self.attempts, int) or self.attempts < 0:
            raise ValueError("attempts must be a non-negative integer")

        if self.latency_ms is not None:
            if (
                isinstance(self.latency_ms, bool)
                or not isinstance(self.latency_ms, (int, float))
                or not math.isfinite(self.latency_ms)
                or self.latency_ms < 0
            ):
                raise ValueError("latency_ms must be a finite non-negative number or None")
            object.__setattr__(self, "latency_ms", float(self.latency_ms))

        if not isinstance(self.detail, str):
            raise TypeError("detail must be a string")

        if self.error_code is not None and (
            not isinstance(self.error_code, str) or not self.error_code.strip()
        ):
            raise ValueError("error_code must be a non-empty string or None")

        object.__setattr__(self, "reasons", tuple(str(r) for r in self.reasons))


def from_legacy_health_result(
    result: HealthResult,
    *,
    checked_at: datetime,
    source: str = "legacy",
    stage: str = "connectivity",
    policy_version: str = "1.0.0",
    latency_ms: float | None = None,
) -> InstrumentHealth:
    """Map a legacy ``HealthResult`` into an ``InstrumentHealth`` snapshot.

    Diagnostic strings in ``result.detail`` are NEVER parsed to infer
    freshness or integrity: absent structured evidence always maps to
    ``Freshness.UNKNOWN`` and ``Integrity.UNKNOWN``.
    """
    checked_utc = ensure_utc(checked_at, field_name="checked_at")

    if result.status is Status.HEALTHY:
        availability = Availability.REACHABLE
        last_success_at: datetime | None = checked_utc
        error_code: str | None = None
        reasons = (
            ReasonCode.MISSING_OBSERVATION_TIME.value,
            ReasonCode.VALIDATION_ABSENT.value,
        )
    else:
        availability = Availability.UNAVAILABLE
        last_success_at = None
        error_code = ReasonCode.FEED_UNAVAILABLE.value
        reasons = (
            ReasonCode.FEED_UNAVAILABLE.value,
            ReasonCode.MISSING_OBSERVATION_TIME.value,
            ReasonCode.VALIDATION_ABSENT.value,
        )

    return InstrumentHealth(
        instrument_id=result.feed,
        source=source,
        stage=stage,
        checked_at=checked_utc,
        last_observation_at=None,
        last_success_at=last_success_at,
        availability=availability,
        freshness=Freshness.UNKNOWN,
        integrity=Integrity.UNKNOWN,
        attempts=result.attempts,
        latency_ms=latency_ms,
        error_code=error_code,
        detail=result.detail,
        policy_version=policy_version,
        reasons=reasons,
    )

"""Tests for structured health contracts, UTC intervals, and legacy compatibility."""

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

import pytest

import sentinel
from sentinel.contracts import (
    Availability,
    Coverage,
    Freshness,
    InstrumentHealth,
    Integrity,
    PipelineStage,
    QualityLevel,
    ReasonCode,
    UtcInterval,
    ensure_utc,
    from_legacy_health_result,
)
from sentinel.feeds import IonosondeFeed as LegacyIonosondeFeed
from sentinel.feeds import SolarWindFeed as LegacySolarWindFeed
from sentinel.feeds import SunspotFeed as LegacySunspotFeed
from sentinel.interfaces import FeedUnavailable, HealthResult, Status
from sentinel.monitor import default_feeds
from sentinel.simulation import IonosondeFeed, SolarWindFeed, SunspotFeed


def test_independent_enum_values() -> None:
    assert [e.value for e in Availability] == ["reachable", "unavailable", "unknown"]
    assert [e.value for e in Freshness] == ["current", "stale", "unknown"]
    assert [e.value for e in Integrity] == ["valid", "invalid", "unknown"]
    assert [e.value for e in Coverage] == ["adequate", "limited", "unknown"]
    assert [e.value for e in QualityLevel] == ["verified", "degraded", "compromised", "unknown"]
    assert [e.value for e in PipelineStage] == [
        "connectivity",
        "transport",
        "normalization",
        "commit",
        "storage_guard",
        "rollup",
        "api_delivery",
    ]
    assert ReasonCode.OK.value == "ok"
    assert ReasonCode.STORAGE_GUARD_PAUSED.value == "storage_guard_paused"
    assert ReasonCode.HEARTBEAT_EXPIRED.value == "heartbeat_expired"
    assert ReasonCode.QUIET_STREAM.value == "quiet_stream"


def test_ensure_utc_normalizes_aware_and_rejects_naive() -> None:
    plus_two = timezone(timedelta(hours=2))
    aware = datetime(2026, 12, 23, 20, 0, 0, tzinfo=plus_two)
    normalized = ensure_utc(aware)
    assert normalized.tzinfo == timezone.utc
    assert normalized == datetime(2026, 12, 23, 18, 0, 0, tzinfo=timezone.utc)

    with pytest.raises(ValueError, match="timezone-aware"):
        ensure_utc(datetime(2026, 12, 23, 18, 0, 0))


def test_utc_interval_half_open_semantics() -> None:
    start = datetime(2026, 12, 23, 18, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 12, 23, 19, 0, 0, tzinfo=timezone.utc)
    interval = UtcInterval(start=start, end=end)

    assert interval.duration_seconds == 3600.0
    assert interval.contains(start) is True
    assert interval.contains(start + timedelta(minutes=30)) is True
    assert interval.contains(end) is False
    assert interval.contains(start - timedelta(seconds=1)) is False

    with pytest.raises(ValueError, match="strictly earlier"):
        UtcInterval(start=start, end=start)
    with pytest.raises(ValueError, match="strictly earlier"):
        UtcInterval(start=end, end=start)


def test_instrument_health_is_frozen_and_defaults_to_unknown() -> None:
    checked = datetime(2026, 12, 23, 18, 0, 0, tzinfo=timezone.utc)
    record = InstrumentHealth(
        instrument_id="noaa-solar-wind",
        source="noaa-swpc",
        stage="connectivity",
        checked_at=checked,
    )
    assert record.availability is Availability.UNKNOWN
    assert record.freshness is Freshness.UNKNOWN
    assert record.integrity is Integrity.UNKNOWN
    assert record.policy_version == "1.0.0"

    with pytest.raises(FrozenInstanceError):
        record.availability = Availability.REACHABLE  # type: ignore[misc]


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"instrument_id": "   "}, "instrument_id"),
        ({"source": ""}, "source"),
        ({"stage": ""}, "stage"),
        ({"policy_version": ""}, "policy_version"),
        ({"attempts": -1}, "attempts"),
        ({"attempts": True}, "attempts"),
        ({"latency_ms": -0.5}, "latency_ms"),
        ({"latency_ms": float("nan")}, "latency_ms"),
        ({"latency_ms": float("inf")}, "latency_ms"),
        ({"error_code": "  "}, "error_code"),
    ],
)
def test_instrument_health_rejects_invalid_fields(kwargs: dict, match: str) -> None:
    base = {
        "instrument_id": "noaa-solar-wind",
        "source": "noaa-swpc",
        "stage": "connectivity",
        "checked_at": datetime(2026, 12, 23, 18, 0, 0, tzinfo=timezone.utc),
    }
    base.update(kwargs)
    with pytest.raises(ValueError, match=match):
        InstrumentHealth(**base)


def test_from_legacy_health_result_never_infers_freshness_or_integrity() -> None:
    checked = datetime(2026, 12, 23, 18, 0, 0, tzinfo=timezone.utc)

    healthy_legacy = HealthResult(
        feed="solar-wind",
        status=Status.HEALTHY,
        attempts=1,
        detail="speed=450 km/s, Kp=2.0",
    )
    mapped_ok = from_legacy_health_result(healthy_legacy, checked_at=checked, source="noaa-swpc")
    assert mapped_ok.instrument_id == "solar-wind"
    assert mapped_ok.availability is Availability.REACHABLE
    assert mapped_ok.freshness is Freshness.UNKNOWN
    assert mapped_ok.integrity is Integrity.UNKNOWN
    assert mapped_ok.last_observation_at is None
    assert mapped_ok.last_success_at == checked
    assert mapped_ok.error_code is None
    assert ReasonCode.MISSING_OBSERVATION_TIME.value in mapped_ok.reasons
    assert ReasonCode.VALIDATION_ABSENT.value in mapped_ok.reasons

    down_legacy = HealthResult(
        feed="ionosonde-BC840",
        status=Status.DOWN,
        attempts=3,
        detail="no ionogram received",
    )
    mapped_down = from_legacy_health_result(down_legacy, checked_at=checked)
    assert mapped_down.availability is Availability.UNAVAILABLE
    assert mapped_down.freshness is Freshness.UNKNOWN
    assert mapped_down.integrity is Integrity.UNKNOWN
    assert mapped_down.last_success_at is None
    assert mapped_down.error_code == ReasonCode.FEED_UNAVAILABLE.value


def test_legacy_imports_and_compatibility_boundary() -> None:
    assert issubclass(FeedUnavailable, ConnectionError)
    assert LegacySolarWindFeed is SolarWindFeed
    assert LegacySunspotFeed is SunspotFeed
    assert LegacyIonosondeFeed is IonosondeFeed
    feeds = default_feeds()
    assert len(feeds) == 3
    assert [f.name for f in feeds] == ["solar-wind", "sunspot-number", "ionosonde-BC840"]
    for symbol in sentinel.__all__:
        assert hasattr(sentinel, symbol)

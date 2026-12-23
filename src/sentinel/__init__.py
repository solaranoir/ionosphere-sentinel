"""Ionosphere Sentinel — portable async health contracts, retry policy, and evaluators."""

from sentinel.contracts import (
    Availability,
    Coverage,
    Freshness,
    InstrumentHealth,
    Integrity,
    QualityLevel,
    ReasonCode,
    UtcClock,
    UtcInterval,
    ensure_utc,
    from_legacy_health_result,
    utc_now,
)
from sentinel.evaluators import (
    FreshnessEvaluation,
    FreshnessPolicy,
    IntegrityEvaluation,
    IntegrityEvidence,
    compose_instrument_health,
    evaluate_freshness,
    evaluate_integrity,
)
from sentinel.interfaces import FeedUnavailable, HealthChecker, HealthResult, Status
from sentinel.monitor import HealthReport, default_feeds, run_health_checks
from sentinel.retry import Clock, RetryPolicy, Sleep, check_with_retry
from sentinel.simulation import (
    FakeClock,
    IonosondeFeed,
    ScriptedHealthChecker,
    ScriptedOutcome,
    SolarWindFeed,
    SunspotFeed,
)

__version__ = "0.1.0"

__all__ = [
    "Availability",
    "Clock",
    "Coverage",
    "FakeClock",
    "FeedUnavailable",
    "Freshness",
    "FreshnessEvaluation",
    "FreshnessPolicy",
    "HealthChecker",
    "HealthReport",
    "HealthResult",
    "InstrumentHealth",
    "Integrity",
    "IntegrityEvaluation",
    "IntegrityEvidence",
    "IonosondeFeed",
    "QualityLevel",
    "ReasonCode",
    "RetryPolicy",
    "ScriptedHealthChecker",
    "ScriptedOutcome",
    "Sleep",
    "SolarWindFeed",
    "Status",
    "SunspotFeed",
    "UtcClock",
    "UtcInterval",
    "__version__",
    "check_with_retry",
    "compose_instrument_health",
    "default_feeds",
    "ensure_utc",
    "evaluate_freshness",
    "evaluate_integrity",
    "from_legacy_health_result",
    "run_health_checks",
    "utc_now",
]

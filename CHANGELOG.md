# Changelog

All notable changes to `ionosphere-sentinel` are documented here.

## [Unreleased] — P1 Portable Core (`0.2.0a1` candidate, pending human release approval #24/#25)

### Added
- Structured health contracts in `sentinel.contracts`: `InstrumentHealth`, independent `Availability`, `Freshness`, `Integrity`, `Coverage`, `QualityLevel`, `ReasonCode` enums, half-open `UtcInterval`, `ensure_utc`, and `from_legacy_health_result`.
- Pure versioned evaluators in `sentinel.evaluators`: `FreshnessPolicy`, `evaluate_freshness`, `IntegrityEvidence`, `evaluate_integrity`, and `compose_instrument_health`.
- Dedicated simulation & deterministic fault fixture namespace in `sentinel.simulation` (`FakeClock`, `ScriptedOutcome`, `ScriptedHealthChecker`, scenario builders, and synthetic-labeled feeds).
- Explicit public package exports in `sentinel.__init__` (`__all__`).
- P0 baseline report (`docs/baseline-report.md`), ADRs (`docs/adr/0001-health-and-temporal-contract.md`, `docs/adr/0002-retry-and-package-compatibility.md`), public API guide, evaluator composition examples, and P1 verification matrix.
- Deterministic offline `pytest` suite (`tests/`) and GitHub Actions CI workflow (`.github/workflows/ci.yml`).

### Changed
- Hardened `RetryPolicy` validation (finite bounds, overflow-safe backoff, post-jitter delay ceiling `<= max_delay`, optional `total_timeout` retry budget, and injectable monotonic `clock`).
- Preserved `sentinel.feeds` as a backwards-compatible re-export shim for synthetic feeds.
- Untracked accidentally committed `src/.venv/` and `src/sentinel/__pycache__/` files from git.

### Compatibility & Rollback
- All `0.1.0` public imports (`sentinel.interfaces`, `sentinel.feeds`, `sentinel.retry`, `sentinel.monitor`) and default behaviors remain intact.
- Runtime dependencies remain empty (`dependencies = []`); no real network feeds are enabled.
- Consumers can roll back by pinning commit `a60b3c4` (`0.1.0`).

## [0.1.0] — Initial Baseline
- `HealthChecker` protocol, `FeedUnavailable`, `Status`, `HealthResult`, `RetryPolicy`, `check_with_retry`, `HealthReport`, `run_health_checks`, and simulated feeds.

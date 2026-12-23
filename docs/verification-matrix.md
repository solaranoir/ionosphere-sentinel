# P1 Verification Evidence Matrix (`SEN-004-C` / #21)

Maps every P1 roadmap and backlog verification requirement to concrete offline deterministic tests.

| Requirement | Issue(s) | Test Reference | Notes |
| --- | --- | --- | --- |
| Immutable structured `InstrumentHealth` & independent enums | `#8`, `#7` | `tests/test_contracts.py::test_independent_enum_values`, `test_instrument_health_is_frozen_and_defaults_to_unknown`, `test_instrument_health_rejects_invalid_fields` | Verifies frozen dataclass, `UNKNOWN` defaults, and field validation. |
| UTC-aware timestamp normalization & half-open `[start, end)` intervals | `#5`, `#8` | `tests/test_contracts.py::test_ensure_utc_normalizes_aware_and_rejects_naive`, `test_utc_interval_half_open_semantics` | Rejects naive datetimes; `[start, end)` excludes `end`. |
| Legacy compatibility boundary & no detail-string parsing | `#9`, `#19` | `tests/test_contracts.py::test_from_legacy_health_result_never_infers_freshness_or_integrity`, `test_legacy_imports_and_compatibility_boundary` | `sentinel.feeds` shim and `default_feeds()` preserved. |
| Invalid retry parameter rejection | `#11` | `tests/test_retry.py::test_retry_policy_rejects_invalid_parameters` | Covers attempts, NaN/inf/negative delays, multiplier, jitter, attempt & total timeout. |
| Post-jitter delay ceiling & overflow safety | `#11` | `tests/test_retry.py::test_delay_for_caps_post_jitter_and_handles_large_exponents` | Verified across 50 seeded draws per exponent up to `100_000`. |
| Total retry budget & no sleep after final attempt | `#12` | `tests/test_retry.py::test_transient_recovery_with_fake_clock_and_no_final_sleep`, `test_persistent_outage_never_sleeps_after_final_attempt`, `test_total_retry_budget_stops_before_exhausting_budget_on_sleep`, `test_total_retry_budget_skips_sleep_that_would_exceed_remaining_budget` | Deterministic `FakeClock`; zero wall-clock sleeps. |
| Attempt timeout handling | `#12`, `#20` | `tests/test_retry.py::test_attempt_timeout_produces_down` | Converts expected timeout to `Status.DOWN`. |
| Cancellation propagation during check and sleep | `#12`, `#13` | `tests/test_retry.py::test_cancellation_propagates_during_check_and_during_sleep`, `tests/test_monitor.py::test_monitor_cancellation_propagates_cleanly` | `asyncio.CancelledError` is never swallowed. |
| Unexpected exceptions surface via `ExceptionGroup` | `#12`, `#13` | `tests/test_retry.py::test_unexpected_exception_propagates_and_is_not_swallowed`, `tests/test_monitor.py::test_unexpected_exception_surfaces_as_exception_group` | Programming bugs cancel siblings and surface loudly. |
| Sibling isolation for expected outages | `#13` | `tests/test_monitor.py::test_expected_outages_and_timeouts_do_not_cancel_siblings` | Healthy feeds still report `HEALTHY` alongside `DOWN` peers. |
| Empty checker set & input ordering | `#13` | `tests/test_monitor.py::test_empty_checker_set_returns_healthy_empty_report`, `test_input_ordering_preserved_regardless_of_completion_order` | Order matches input sequence regardless of completion order. |
| Freshness evaluator boundaries & missing/future timestamps | `#15` | `tests/test_evaluators.py::test_evaluate_freshness_boundaries`, `test_evaluate_freshness_normalizes_timezone_and_rejects_naive` | Missing and future-beyond-skew timestamps map to `Freshness.UNKNOWN`. |
| Integrity evaluator independent of connectivity | `#16` | `tests/test_evaluators.py::test_evaluate_integrity_table` | Absent evidence stays `Integrity.UNKNOWN`; invalid stays `INVALID`. |
| Reproducible evaluator composition examples | `#17` | `tests/test_evaluators.py::test_composition_example_reachable_stale`, `test_composition_example_unavailable_unknown`, `test_composition_example_reachable_invalid` | Mirrors `docs/evaluator-composition.md`. |
| Synthetic feeds & deterministic fault scenarios | `#19`, `#20` | `tests/test_simulation.py::test_synthetic_feeds_are_reproducible_and_labeled`, `test_scripted_fault_scenarios_repeat_deterministically` | Explicitly labeled `[synthetic]`; zero network I/O. |
| Clean wheel build & zero runtime dependency install | `#23`, `#26` | `.github/workflows/ci.yml` and `docs/release-evidence-p1.md` | Verified with `pip install --no-deps dist/*.whl` in clean venv. |

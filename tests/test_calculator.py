"""Unit tests for spread calculations, inner-join alignment, percentiles, and alerts."""

from __future__ import annotations

from datetime import date
import pandas as pd
import pytest

from src.calculator.alerts import evaluate_alerts
from src.calculator.spreads import (
    build_thermometer_table,
    compute_all_spreads,
    compute_rolling_percentiles,
)


def _base_config() -> dict:
    return {
        "target_ratings": ["AAA", "AA+", "AA", "AA(2)", "AA-"],
        "benchmarks": {"primary": "CDB", "secondary": "CGB"},
        "display_tenors": ["1Y", "3Y", "5Y"],
        "alerts": {
            "crowding_percentile_threshold": 10.0,
            "repricing_20d_bp_threshold": 15.0,
            "stale_calendar_days_threshold": 5,
            "percentile_min_coverage_ratio": 0.6,
        },
    }


def test_spread_units_and_inner_join_prevents_fake_spikes() -> None:
    # Construct 3 dates where CDB is missing 2026-01-05 (must NOT forward-fill!)
    rows = [
        ("2026-01-04", "CDB", "3Y", 1.50, "chinabond"),
        ("2026-01-06", "CDB", "3Y", 1.60, "chinabond"),
        ("2026-01-04", "LGFV_AAA", "3Y", 2.00, "chinabond"),
        ("2026-01-05", "LGFV_AAA", "3Y", 2.90, "chinabond"),  # Should be dropped by inner join
        ("2026-01-06", "LGFV_AAA", "3Y", 2.15, "chinabond"),
        ("2026-01-04", "LGFV_AAA", "1Y", 1.80, "chinabond"),
        ("2026-01-04", "LGFV_AAA", "5Y", 2.30, "chinabond"),
        ("2026-01-04", "LGFV_AA(2)", "3Y", 2.45, "chinabond"),
    ]
    df = pd.DataFrame(rows, columns=["date", "curve_key", "tenor", "yield_pct", "source"])
    metrics = compute_all_spreads(df, _base_config())

    cs = metrics[
        (metrics["metric_type"] == "credit_spread")
        & (metrics["benchmark"] == "CDB")
        & (metrics["rating"] == "AAA")
        & (metrics["tenor"] == "3Y")
    ]
    assert cs["date"].tolist() == ["2026-01-04", "2026-01-06"]
    assert cs["value_bp"].tolist() == pytest.approx([50.0, 55.0])

    rs = metrics[
        (metrics["metric_type"] == "rating_spread")
        & (metrics["rating"] == "AA(2)-AAA")
        & (metrics["tenor"] == "3Y")
    ]
    assert len(rs) == 1
    assert rs["value_bp"].iloc[0] == pytest.approx(45.0)

    ts = metrics[
        (metrics["metric_type"] == "term_spread")
        & (metrics["rating"] == "AAA")
        & (metrics["tenor"] == "5Y-1Y")
    ]
    assert len(ts) == 1
    assert ts["value_bp"].iloc[0] == pytest.approx(50.0)


def test_rolling_percentile_and_deltas() -> None:
    dates = pd.bdate_range("2023-01-02", periods=300)
    # Strictly increasing 1..300
    vals = pd.Series(range(1, 301), dtype="float64")
    pcts = compute_rolling_percentiles(pd.Series(dates), vals, years_list=(1,), min_coverage_ratio=0.6)
    s1 = pcts[1]
    # Early window (< 150 samples) must be NaN
    assert pd.isna(s1.iloc[10])
    # Last point is the maximum of the trailing 1Y window -> 100.0%
    assert s1.iloc[-1] == pytest.approx(100.0)


def test_alerts_crowding_repricing_and_staleness() -> None:
    cfg = _base_config()
    dates = pd.bdate_range("2023-01-02", periods=600)
    rows = []
    for i, dt in enumerate(dates):
        d_str = dt.strftime("%Y-%m-%d")
        cdb_3y = 1.50
        # AAA spread tightens at end to trigger crowding (<10%), while AA(2) widens sharply >=15BP in last 20D
        if i < 580:
            aaa_3y = 2.00 - (i % 10) * 0.01
            aa2_3y = 2.30
        else:
            aaa_3y = 1.65  # 15 BP spread -> lowest in 3Y window -> pct_3y < 10%
            aa2_3y = 2.35 + (i - 580) * 0.01  # AA(2)-AAA jumps from ~30 BP to 89 BP (> +15 BP over 20D)
        rows.append((d_str, "CDB", "3Y", cdb_3y, "chinabond"))
        rows.append((d_str, "LGFV_AAA", "3Y", aaa_3y, "chinabond"))
        rows.append((d_str, "LGFV_AA(2)", "3Y", aa2_3y, "chinabond"))

    df = pd.DataFrame(rows, columns=["date", "curve_key", "tenor", "yield_pct", "source"])
    metrics = compute_all_spreads(df, cfg)

    # Check thermometer builds cleanly
    therm = build_thermometer_table(metrics, benchmark="CDB", tenors=["3Y"], ratings=["AAA", "AA(2)"], pct_window=3)
    assert len(therm) == 2

    # As of 20 days after latest date -> triggers STALE + CROWDING + REPRICING
    latest_dt = pd.to_datetime(metrics["date"].max()).date()
    alerts = evaluate_alerts(metrics, cfg, as_of_date=date.fromordinal(latest_dt.toordinal() + 10))
    codes = {a.code for a in alerts}
    assert {"DATA_STALE", "VALUATION_LOW_COMPENSATION", "CREDIT_REPRICING"}.issubset(codes)
    assert {"data", "valuation", "credit"}.issubset({a.category for a in alerts})

    # As of latest_dt -> no DATA_STALE
    alerts_fresh = evaluate_alerts(metrics, cfg, as_of_date=latest_dt)
    assert "DATA_STALE" not in {a.code for a in alerts_fresh}

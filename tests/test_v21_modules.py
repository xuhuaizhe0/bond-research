"""Unit tests for V2.1 analytics: acceleration, adaptive alerts, funding percentiles, anomalies, second-order scenario & cross-rating events."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.calculator.alerts import evaluate_alerts
from src.calculator.events import build_single_event_cross_rating
from src.calculator.scenario import (
    ScenarioInput,
    estimate_curve_rolldown_and_convexity,
    evaluate_return_scenario,
)
from src.calculator.spreads import (
    compute_all_spreads,
    compute_funding_percentiles,
    detect_yield_anomalies,
)
from src.config import load_config


def test_rating_spread_acceleration_and_streak() -> None:
    cfg = load_config()
    n_days = 100
    dates = pd.bdate_range("2025-01-02", periods=n_days).strftime("%Y-%m-%d").tolist()
    t = np.arange(n_days, dtype=float)
    # Quadratic widening in AA(2) while AAA & CDB stay flat -> strictly positive 20D acceleration
    aaa = np.full(n_days, 2.00)
    cdb = np.full(n_days, 1.70)
    aa2 = 2.20 + 0.00025 * (t ** 2)

    yield_df = pd.concat([
        pd.DataFrame({"date": dates, "curve_key": "CDB", "tenor": "3Y", "yield_pct": cdb, "source": "test"}),
        pd.DataFrame({"date": dates, "curve_key": "LGFV_AAA", "tenor": "3Y", "yield_pct": aaa, "source": "test"}),
        pd.DataFrame({"date": dates, "curve_key": "LGFV_AA(2)", "tenor": "3Y", "yield_pct": aa2, "source": "test"}),
    ], ignore_index=True)

    metrics = compute_all_spreads(yield_df, cfg)
    rs = metrics[(metrics["metric_type"] == "rating_spread") & (metrics["rating"] == "AA(2)-AAA") & (metrics["tenor"] == "3Y")].sort_values("date")
    last = rs.iloc[-1]
    assert last["accel_20d_bp"] > 0.0
    assert int(last["accel_pos_streak"]) >= 10

    alerts = evaluate_alerts(metrics, cfg)
    codes = {a.code for a in alerts}
    assert "CREDIT_ACCELERATION" in codes


def test_adaptive_credit_repricing_alert() -> None:
    cfg = load_config()
    n_days = 140
    dates = pd.bdate_range("2025-01-02", periods=n_days).strftime("%Y-%m-%d").tolist()
    aaa = np.full(n_days, 2.00)
    cdb = np.full(n_days, 1.70)
    # Tight 1bp daily jitter for 119 days, then +10 BP widening over last 20 days (exceeds adaptive std*1.5 but < 15 BP)
    rng = np.random.default_rng(7)
    aa2 = 2.30 + rng.normal(0.0, 0.01, size=n_days)
    aa2[-20:] += np.linspace(0.01, 0.10, 20)

    yield_df = pd.concat([
        pd.DataFrame({"date": dates, "curve_key": "CDB", "tenor": "3Y", "yield_pct": cdb, "source": "test"}),
        pd.DataFrame({"date": dates, "curve_key": "LGFV_AAA", "tenor": "3Y", "yield_pct": aaa, "source": "test"}),
        pd.DataFrame({"date": dates, "curve_key": "LGFV_AA(2)", "tenor": "3Y", "yield_pct": aa2, "source": "test"}),
    ], ignore_index=True)

    metrics = compute_all_spreads(yield_df, cfg)
    alerts = evaluate_alerts(metrics, cfg)
    codes = {a.code for a in alerts}
    assert "CREDIT_REPRICING" in codes


def test_funding_percentiles_and_yield_anomalies() -> None:
    n_days = 300
    dates = pd.bdate_range("2025-01-02", periods=n_days).strftime("%Y-%m-%d").tolist()
    dr = np.linspace(1.40, 1.85, n_days)
    r7 = dr + np.linspace(0.05, 0.35, n_days)
    funding_df = pd.concat([
        pd.DataFrame({"date": dates, "rate_key": "DR007", "rate_pct": dr, "source": "ifind"}),
        pd.DataFrame({"date": dates, "rate_key": "R007", "rate_pct": r7, "source": "ifind"}),
    ], ignore_index=True)

    fp = compute_funding_percentiles(funding_df)
    assert set(fp.keys()) == {"DR007", "R007", "R007-DR007"}
    assert fp["DR007"]["pct_1y"] > 90.0
    assert fp["R007-DR007"]["unit"] == "BP"

    # Anomaly detection: daily jump >= 50 BP + rating inversion
    y_df = pd.DataFrame({
        "date": ["2026-11-25", "2026-11-26", "2026-11-25", "2026-11-26"],
        "curve_key": ["LGFV_AAA", "LGFV_AAA", "LGFV_AA+", "LGFV_AA+"],
        "tenor": ["3Y", "3Y", "3Y", "3Y"],
        "yield_pct": [2.00, 2.65, 2.15, 2.20],
    })
    anom = detect_yield_anomalies(y_df, daily_jump_bp=50.0, inversion_bp=10.0)
    assert anom["total_count"] >= 2
    assert anom["recent_count"] >= 2
    assert anom["has_severe"] is True
    types = {x["anomaly_type"] for x in anom["recent_items"]}
    assert "单日大幅跳变" in types
    assert "评级收益率倒挂" in types


def test_second_order_scenario_and_rolldown_estimator() -> None:
    rd = estimate_curve_rolldown_and_convexity({"1Y": 1.80, "2Y": 1.95, "3Y": 2.15}, tenor="3Y", mod_duration=2.75)
    assert rd["rolldown_annual_bp"] == pytest.approx(55.0)
    assert rd["convexity"] == pytest.approx(10.31)

    # First-order compatibility check
    base = evaluate_return_scenario(ScenarioInput(ytm_pct=2.40, mod_duration=2.8, horizon_months=12.0, bench_shift_bp=0.0, spread_shift_bp=30.0))
    assert base.unlevered_total_return_pct == pytest.approx(1.56)

    # Second-order with convexity + rolldown - cost
    sec = evaluate_return_scenario(
        ScenarioInput(
            ytm_pct=2.40,
            mod_duration=4.45,
            horizon_months=12.0,
            bench_shift_bp=0.0,
            spread_shift_bp=100.0,
            convexity=24.0,
            rolldown_annual_bp=30.0,
            trading_cost_bp=5.0,
            credit_loss_annual_bp=10.0,
        )
    )
    assert sec.rolldown_pnl_pct == pytest.approx(0.30)
    assert sec.convexity_pnl_pct == pytest.approx(0.12)
    assert sec.cost_and_credit_pct == pytest.approx(-0.15)


def test_single_event_cross_rating() -> None:
    cfg = load_config()
    dates = pd.bdate_range("2026-10-01", periods=50).strftime("%Y-%m-%d").tolist()
    cdb = np.full(50, 1.70)
    aaa = np.full(50, 2.00)
    aaa[34:] -= 0.05  # rebound around index 34
    aa_p = np.full(50, 2.15)
    aa2 = np.full(50, 2.45)
    aa2[34:] += 0.10  # widen around index 34

    y_df = pd.concat([
        pd.DataFrame({"date": dates, "curve_key": "CDB", "tenor": "3Y", "yield_pct": cdb, "source": "test"}),
        pd.DataFrame({"date": dates, "curve_key": "LGFV_AAA", "tenor": "3Y", "yield_pct": aaa, "source": "test"}),
        pd.DataFrame({"date": dates, "curve_key": "LGFV_AA+", "tenor": "3Y", "yield_pct": aa_p, "source": "test"}),
        pd.DataFrame({"date": dates, "curve_key": "LGFV_AA(2)", "tenor": "3Y", "yield_pct": aa2, "source": "test"}),
    ], ignore_index=True)

    metrics = compute_all_spreads(y_df, cfg)
    cr = build_single_event_cross_rating(metrics, {"id": "2026_high_grade_rebound", "date": dates[33], "name": "11-18修复"}, tenor="3Y")
    assert cr["has_data"] is True
    labels = {r["series_label"]: r for r in cr["summary_rows"]}
    assert labels["AAA 信用利差"]["d_latest_bp"] < 0
    assert labels["AA(2) 信用利差"]["d_latest_bp"] > 0
    assert labels["AA(2)-AAA 等级利差"]["d_latest_bp"] > 0


def test_ifind_regional_national_and_weekly_history() -> None:
    from src.calculator.regional import compute_regional_analytics
    from src.calculator.v2_bundle import build_v2_analytics_bundle

    cfg = load_config()
    dates = pd.bdate_range("2024-01-02", periods=450).strftime("%Y-%m-%d").tolist()
    reg_df = pd.concat([
        pd.DataFrame({
            "date": dates,
            "province": "全国",
            "rating": "全评级(超额利差)",
            "tenor": "余额平均",
            "spread_bp": np.full(450, 7.0),
            "yield_pct": np.nan,
            "source": "ifind_edb",
        }),
        pd.DataFrame({
            "date": dates,
            "province": "陕西",
            "rating": "全评级(超额利差)",
            "tenor": "余额平均",
            "spread_bp": np.linspace(25.0, 42.0, 450),
            "yield_pct": np.nan,
            "source": "ifind_edb",
        }),
        pd.DataFrame({
            "date": dates,
            "province": "浙江",
            "rating": "全评级(超额利差)",
            "tenor": "余额平均",
            "spread_bp": np.linspace(2.0, 1.0, 450),
            "yield_pct": np.nan,
            "source": "ifind_edb",
        }),
    ], ignore_index=True)

    ana = compute_regional_analytics(reg_df, None, rating="全评级(超额利差)", tenor="余额平均")
    assert ana["has_data"] is True
    assert ana["national_spread_bp"] == 7.0
    assert ana["summary"]["provinces_covered"] == 2
    assert ana["summary"]["max_min_bp"] == pytest.approx(41.0, abs=0.1)
    # Downsampled weekly + latest_date (< 450)
    assert len(ana["history"]["dates"]) < 150
    assert ana["history"]["dates"][-1] == dates[-1]
    assert "全国" in ana["history"]["series"]
    sx = [r for r in ana["rows"] if r["province"] == "陕西"][0]
    assert sx["chg_5d_bp"] is not None
    assert sx["excess_spread_bp"] == pytest.approx(35.0, abs=0.1)

    bundle = build_v2_analytics_bundle(pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), reg_df, cfg)
    assert bundle["regional"]["has_data"] is True
    assert bundle["regional"]["default_combo"] == "全评级(超额利差)_余额平均"
    assert len(bundle["regional"]["combo_options"]) == 1

"""V1.5 unit tests: CTS, adjacent spreads, regime percentiles, scenario, events, 4D alerts & per-curve incremental."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest

from src.calculator.alerts import evaluate_alerts
from src.calculator.events import build_event_trajectories, compute_event_study_summary
from src.calculator.scenario import ScenarioInput, build_scenario_matrix, evaluate_return_scenario
from src.calculator.spreads import compute_all_spreads
from src.config import load_config, resolve_paths
from src.fetcher.manager import YieldDataManager


def test_cts_adjacent_spreads_and_regime_percentiles() -> None:
    cfg = load_config()
    dates = pd.bdate_range("2022-01-04", "2024-06-28")
    rows = []
    for i, dt in enumerate(dates):
        d = dt.strftime("%Y-%m-%d")
        # Construct deterministic yields for 1Y and 5Y across CDB, AAA, AA+, AA, AA(2)
        rows.extend([
            (d, "CDB", "1Y", 1.50, "chinabond"),
            (d, "CDB", "3Y", 1.70, "chinabond"),
            (d, "CDB", "5Y", 2.00, "chinabond"),  # CDB 5Y-1Y = 50 BP
            (d, "LGFV_AAA", "1Y", 1.80, "chinabond"),
            (d, "LGFV_AAA", "3Y", 2.05, "chinabond"),
            (d, "LGFV_AAA", "5Y", 2.50, "chinabond"),  # AAA 5Y-1Y = 70 BP -> CTS = 20 BP
            (d, "LGFV_AA+", "3Y", 2.15, "chinabond"),
            (d, "LGFV_AA", "3Y", 2.28, "chinabond"),
            (d, "LGFV_AA(2)", "1Y", 2.10, "chinabond"),
            (d, "LGFV_AA(2)", "3Y", 2.45 + (i % 5) * 0.01, "chinabond"),
            (d, "LGFV_AA(2)", "5Y", 2.85, "chinabond"),
        ])
    df = pd.DataFrame(rows, columns=["date", "curve_key", "tenor", "yield_pct", "source"])
    metrics = compute_all_spreads(df, cfg)

    # 1. CTS identity: CTS(AAA 5Y-1Y vs CDB) == (2.50-1.80)*100 - (2.00-1.50)*100 == 20.0 BP
    cts = metrics[
        (metrics["metric_type"] == "credit_term_spread")
        & (metrics["benchmark"] == "CDB")
        & (metrics["rating"] == "AAA")
        & (metrics["tenor"] == "5Y-1Y")
    ]
    assert not cts.empty
    assert cts["value_bp"].iloc[-1] == pytest.approx(20.0)
    assert cts["yield_pct"].iloc[-1] == pytest.approx(70.0)
    assert cts["bench_yield_pct"].iloc[-1] == pytest.approx(50.0)

    # 2. Adjacent step spreads add up to AA(2)-AAA
    adj = metrics[(metrics["metric_type"] == "adjacent_rating_spread") & (metrics["tenor"] == "3Y")].sort_values("date")
    last_dt = adj["date"].max()
    adj_last = adj[adj["date"] == last_dt].set_index("rating")["value_bp"]
    rs_last = metrics[
        (metrics["metric_type"] == "rating_spread")
        & (metrics["rating"] == "AA(2)-AAA")
        & (metrics["tenor"] == "3Y")
        & (metrics["date"] == last_dt)
    ]["value_bp"].iloc[0]
    assert (adj_last["AA+-AAA"] + adj_last["AA-AA+"] + adj_last["AA(2)-AA"]) == pytest.approx(rs_last)

    # 3. Post-2023H2 percentile must be NaN before 2023-07-01 and populated after sufficient samples
    aa2 = metrics[
        (metrics["metric_type"] == "credit_spread")
        & (metrics["benchmark"] == "CDB")
        & (metrics["rating"] == "AA(2)")
        & (metrics["tenor"] == "3Y")
    ].sort_values("date")
    pre = aa2[aa2["date"] < "2023-07-01"]
    assert pre["pct_post_2023h2"].isna().all()
    assert pd.notna(aa2["pct_post_2023h2"].iloc[-1])


def test_scenario_calculator_exact_math() -> None:
    inp = ScenarioInput(
        ytm_pct=2.40,
        mod_duration=2.8,
        horizon_months=12.0,
        bench_shift_bp=0.0,
        spread_shift_bp=30.0,
        leverage_ratio=1.5,
        funding_rate_pct=1.40,
    )
    res = evaluate_return_scenario(inp)
    assert res.static_carry_pct == pytest.approx(2.40)
    assert res.bench_rate_pnl_pct == pytest.approx(0.0)
    assert res.spread_pnl_pct == pytest.approx(-0.84)
    assert res.unlevered_total_return_pct == pytest.approx(1.56)
    assert res.breakeven_spread_bp == pytest.approx(85.71, abs=0.02)
    # Levered: 1.5 * 1.56 - 0.5 * 1.40 * 1.0 = 2.34 - 0.70 = 1.64%
    assert res.levered_total_return_pct == pytest.approx(1.64)

    matrix = build_scenario_matrix(inp)
    assert matrix.shape == (7, 5)


def test_event_study_and_liquidity_alert() -> None:
    cfg = load_config()
    dates = pd.bdate_range("2020-09-01", "2021-06-01")
    rows = []
    f_rows = []
    for i, dt in enumerate(dates):
        d = dt.strftime("%Y-%m-%d")
        # Spike on 2020-11-10 (index ~50), peak at +25BP, recover by +60 trading days
        bump = 0.0
        if 50 <= i <= 60:
            bump = (i - 49) * 0.025  # up to +25 BP
        elif 61 <= i <= 85:
            bump = max(0.0, 0.25 - (i - 60) * 0.01)
        rows.append((d, "CDB", "3Y", 1.50, "chinabond"))
        rows.append((d, "LGFV_AAA", "3Y", 1.80, "chinabond"))
        rows.append((d, "LGFV_AA(2)", "3Y", 2.10 + bump, "chinabond"))

        dr = 1.40 + (0.40 if i >= len(dates) - 10 else 0.0)
        r7 = 1.45 + (0.85 if i >= len(dates) - 10 else 0.0)
        f_rows.append((d, "DR007", dr, "ifind"))
        f_rows.append((d, "R007", r7, "ifind"))

    ydf = pd.DataFrame(rows, columns=["date", "curve_key", "tenor", "yield_pct", "source"])
    fdf = pd.DataFrame(f_rows, columns=["date", "rate_key", "rate_pct", "source"])
    metrics = compute_all_spreads(ydf, cfg, funding_df=fdf)

    events = [{"date": "2020-11-10", "name": "永煤事件", "category": "信用冲击"}]
    summary = compute_event_study_summary(metrics, events, metric_type="credit_spread", benchmark="CDB", rating="AA(2)", tenor="3Y")
    assert len(summary) == 1
    assert summary["120日最大走阔(BP)"].iloc[0] >= 20.0
    assert "交易日" in summary["修复耗时"].iloc[0]

    traj = build_event_trajectories(metrics, events, metric_type="credit_spread", benchmark="CDB", rating="AA(2)", tenor="3Y")
    assert not traj.empty
    assert 0 in set(traj["day_offset"])

    alerts = evaluate_alerts(metrics, cfg, funding_df=fdf, as_of_date=pd.to_datetime(dates[-1]).date())
    categories = {a.category for a in alerts}
    assert "liquidity" in categories


def test_per_curve_independent_windows_and_revision_log(tmp_path: Path) -> None:
    cfg = load_config()
    cfg["paths"] = {
        "raw_dir": str(tmp_path / "raw"),
        "manual_import_dir": str(tmp_path / "manual"),
        "processed_dir": str(tmp_path / "processed"),
    }
    paths = resolve_paths(cfg, root=tmp_path)
    paths.processed_dir.mkdir(parents=True, exist_ok=True)

    existing = pd.DataFrame([
        ("2026-11-26", "CGB", "3Y", 1.20, "chinabond"),
        ("2026-11-26", "CDB", "3Y", 1.40, "chinabond"),
        ("2026-09-15", "LGFV_AA(2)", "3Y", 2.00, "chinabond"),  # Lagging by >2 months!
    ], columns=["date", "curve_key", "tenor", "yield_pct", "source"])
    existing.to_parquet(paths.yield_curves_file, index=False)

    mock_cb = MagicMock()
    mock_cb.fetch.return_value = pd.DataFrame([
        ("2026-11-26", "CGB", "3Y", 1.21, "chinabond"),  # Revised +1 BP!
        ("2026-11-26", "CDB", "3Y", 1.40, "chinabond"),
        ("2026-11-26", "LGFV_AA(2)", "3Y", 2.16, "chinabond"),
    ], columns=["date", "curve_key", "tenor", "yield_pct", "source"])

    mock_ifind = MagicMock()
    mock_ifind.configured_curves.return_value = []
    mock_ifind.fetch_funding_rates.return_value = pd.DataFrame(columns=["date", "rate_key", "rate_pct", "source"])

    mock_ak = MagicMock()
    mock_ak.fetch.return_value = pd.DataFrame(columns=["date", "curve_key", "tenor", "yield_pct", "source"])
    mock_man = MagicMock()
    mock_man.fetch.return_value = pd.DataFrame(columns=["date", "curve_key", "tenor", "yield_pct", "source"])

    mgr = YieldDataManager(
        cfg,
        paths,
        ifind_adapter=mock_ifind,
        chinabond_adapter=mock_cb,
        akshare_adapter=mock_ak,
        manual_adapter=mock_man,
    )
    windows = mgr._compute_per_curve_windows(
        existing,
        ["CGB", "CDB", "LGFV_AA(2)", "LGFV_AAA"],
        mode="incremental",
        start_date=None,
        end_date="2026-11-30",
    )
    assert windows["CGB"][0] == "2026-11-21"
    assert windows["LGFV_AA(2)"][0] == "2026-09-10"  # Independently backfills from its own max_date!
    assert windows["LGFV_AAA"][0] == "2015-01-01"

    status = mgr.update(mode="incremental", source="chinabond", end_date="2026-11-30", run_ifind_crosscheck=False)
    assert status["revisions_recorded"] == 1
    rev_log = mgr.load_revision_log()
    assert len(rev_log) == 1
    assert rev_log["diff_bp"].iloc[0] == pytest.approx(1.0)

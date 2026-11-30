"""Unit tests for V2.0-A wealth backtest, macro drivers, and 31-province regional analytics."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from src.calculator.backtest import compute_forward_holding_stats, compute_wealth_nav_comparison
from src.calculator.regional import compute_regional_analytics
from src.calculator.v2_bundle import build_v2_analytics_bundle
from src.config import load_config
from src.fetcher.macro_adapter import MacroDriverAdapter
from src.fetcher.regional_adapter import PROVINCES_31, RegionalSpreadAdapter, normalize_province


def _make_sample_wealth_and_metrics(n_days: int = 360) -> tuple[pd.DataFrame, pd.DataFrame]:
    dates = pd.bdate_range("2023-01-02", periods=n_days).strftime("%Y-%m-%d").tolist()
    c_vals = 200.0 * np.cumprod(1.0 + np.full(n_days, 0.0002))
    # Inject a brief mid-sample dip to verify non-zero window MDD
    c_vals[120:130] *= 0.99
    b_vals = 180.0 * np.cumprod(1.0 + np.full(n_days, 0.00012))

    wealth_df = pd.concat([
        pd.DataFrame({
            "date": dates,
            "index_key": "CREDIT_ALL",
            "code": "CBA02701.CB",
            "name": "Credit",
            "close": c_vals,
            "source": "test",
        }),
        pd.DataFrame({
            "date": dates,
            "index_key": "CDB_ALL",
            "code": "CBA02501.CB",
            "name": "CDB",
            "close": b_vals,
            "source": "test",
        }),
    ], ignore_index=True)

    pcts = 50.0 + 45.0 * np.sin(np.linspace(0.0, 4.5 * np.pi, n_days))
    pcts[-1] = 95.0
    spreads = np.linspace(25.0, 85.0, n_days)
    metrics_df = pd.DataFrame({
        "metric_type": "credit_spread",
        "benchmark": "CDB",
        "rating": "AA+",
        "tenor": "3Y",
        "spread_name": "AA+ 3Y - 国开3Y",
        "date": dates,
        "value_bp": spreads,
        "pct_3y": pcts,
    })
    return wealth_df, metrics_df


def test_wealth_nav_and_forward_backtest() -> None:
    wealth_df, metrics_df = _make_sample_wealth_and_metrics(520)
    nav = compute_wealth_nav_comparison(wealth_df, credit_key="CREDIT_ALL", bench_key="CDB_ALL")
    assert nav["has_data"] is True
    assert nav["series"][0]["credit_nav"] == 1.0
    assert nav["series"][0]["bench_nav"] == 1.0
    assert nav["summary"]["excess_total_return_pct"] > 0
    assert nav["summary"]["credit"]["max_drawdown_pct"] <= 0.0

    cb = compute_forward_holding_stats(
        wealth_df,
        metrics_df,
        credit_key="CREDIT_ALL",
        bench_key="CDB_ALL",
        rating="AA+",
        tenor="3Y",
        benchmark="CDB",
    )
    assert cb["has_data"] is True
    assert cb["current_signal"]["bucket"] == ">90%"
    row_1m_high = [r for r in cb["rows"] if r["horizon_label"] == "1M" and r["bucket"] == ">90%"][0]
    row_1y_low = [r for r in cb["rows"] if r["horizon_label"] == "1Y" and r["bucket"] == "<10%"][0]
    assert row_1m_high["sample_count"] > 0
    assert row_1y_low["mean_return_pct"] is not None
    assert row_1y_low["worst_mdd_pct"] <= 0.0


def test_province_normalization_and_empty_regional_guard(tmp_path: Path) -> None:
    assert len(PROVINCES_31) == 31
    assert normalize_province("贵州省") == "贵州"
    assert normalize_province("上海市") == "上海"
    assert normalize_province("新疆维吾尔自治区") == "新疆"
    assert normalize_province("内蒙古自治区") == "内蒙古"
    assert normalize_province("黑龙江省") == "黑龙江"

    # Only .example file present -> must return empty (never fabricate rows)
    (tmp_path / "template.csv.example").write_text(
        "date,province,rating,tenor,spread_bp\n2026-10-31,贵州省,AA+,3Y,120.5\n",
        encoding="utf-8",
    )
    adapter = RegionalSpreadAdapter(tmp_path)
    df_empty, _ = adapter.load_all()
    assert df_empty.empty

    # Adding a real CSV file activates normalization & excess/dispersion metrics
    (tmp_path / "real_regional.csv").write_text(
        "date,province,rating,tenor,spread_bp,yield_pct\n"
        "2026-09-30,贵州省,AA+,3Y,115.0,3.10\n"
        "2026-09-30,江苏省,AA+,3Y,30.0,2.25\n"
        "2026-10-31,贵州省,AA+,3Y,120.0,3.15\n"
        "2026-10-31,江苏省,AA+,3Y,28.0,2.23\n"
        "2026-10-31,山东省,AA+,3Y,55.0,2.50\n",
        encoding="utf-8",
    )
    df_real, _ = adapter.load_all()
    assert len(df_real) == 5
    assert set(df_real["province"].unique()) == {"贵州", "江苏", "山东"}

    metrics_df = pd.DataFrame({
        "metric_type": ["credit_spread", "credit_spread"],
        "benchmark": ["CDB", "CDB"],
        "rating": ["AA+", "AA+"],
        "tenor": ["3Y", "3Y"],
        "date": ["2026-09-30", "2026-10-31"],
        "value_bp": [40.0, 42.0],
    })
    ana = compute_regional_analytics(df_real, metrics_df, rating="AA+", tenor="3Y")
    assert ana["has_data"] is True
    assert ana["latest_date"] == "2026-10-31"
    assert ana["national_spread_bp"] == 42.0
    gz = [r for r in ana["rows"] if r["province"] == "贵州"][0]
    assert gz["excess_spread_bp"] == pytest.approx(78.0)
    assert gz["chg_1m_bp"] == pytest.approx(5.0)
    assert ana["summary"]["provinces_covered"] == 3
    assert ana["summary"]["std_bp"] > 0
    assert ana["summary"]["iqr_bp"] > 0


def test_macro_manual_override_and_v2_bundle(tmp_path: Path) -> None:
    cfg = load_config()
    macro_dir = tmp_path / "macro"
    macro_dir.mkdir(parents=True, exist_ok=True)
    (macro_dir / "custom_macro.csv").write_text(
        "date,indicator_key,value\n"
        "2026-08-31,TSF_STOCK_YOY,8.2\n"
        "2026-09-30,TSF_STOCK_YOY,8.1\n",
        encoding="utf-8",
    )
    ma = MacroDriverAdapter(cfg, ifind_adapter=None, manual_dir=macro_dir)
    m_df = ma.load_manual_macro()
    assert len(m_df) == 2
    assert m_df["month"].tolist() == ["2026-08", "2026-09"]

    wealth_df, metrics_df = _make_sample_wealth_and_metrics(60)
    bundle = build_v2_analytics_bundle(metrics_df, wealth_df, m_df, pd.DataFrame(), cfg)
    assert bundle["wealth_nav"]["ALL"]["has_data"] is True
    assert bundle["regional"]["has_data"] is False
    assert "TSF_STOCK_YOY" in bundle["macro"]["indicators"]

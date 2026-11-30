"""Historical wealth-index NAV comparison and quantile-conditioned forward backtest (V2.0-A)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

DEFAULT_HORIZONS: list[tuple[str, int]] = [
    ("1M", 21),
    ("3M", 63),
    ("6M", 126),
    ("1Y", 252),
]

PERCENTILE_BUCKETS: list[tuple[str, float, float]] = [
    ("<10%", 0.0, 10.0),
    ("10%-30%", 10.0, 30.0),
    ("30%-70%", 30.0, 70.0),
    ("70%-90%", 70.0, 90.0),
    (">90%", 90.0, 100.0001),
]


def _bucket_label(pct: float) -> str:
    for label, lo, hi in PERCENTILE_BUCKETS:
        if lo <= pct < hi:
            return label
    return ">90%" if pct >= 90.0 else "<10%"


def _calc_nav_stats(series: pd.Series) -> dict[str, float | None]:
    clean = series.dropna()
    if len(clean) < 2:
        return {
            "total_return_pct": None,
            "ann_return_pct": None,
            "ann_vol_pct": None,
            "max_drawdown_pct": None,
            "return_vol_ratio": None,
            "calmar": None,
        }
    first = float(clean.iloc[0])
    last = float(clean.iloc[-1])
    n = len(clean)
    total_ret = (last / first - 1.0) * 100.0
    ann_ret = ((last / first) ** (252.0 / max(1, n - 1)) - 1.0) * 100.0
    daily_ret = clean.pct_change().dropna()
    ann_vol = float(daily_ret.std() * math.sqrt(252.0) * 100.0) if not daily_ret.empty else 0.0
    dd = (clean / clean.cummax() - 1.0) * 100.0
    mdd = float(dd.min())
    rv = (ann_ret / ann_vol) if ann_vol > 1e-9 else None
    calmar = (ann_ret / abs(mdd)) if abs(mdd) > 1e-9 else None
    return {
        "total_return_pct": round(total_ret, 2),
        "ann_return_pct": round(ann_ret, 2),
        "ann_vol_pct": round(ann_vol, 2),
        "max_drawdown_pct": round(mdd, 2),
        "return_vol_ratio": round(rv, 2) if rv is not None else None,
        "calmar": round(calmar, 2) if calmar is not None else None,
    }


def compute_wealth_nav_comparison(
    wealth_df: pd.DataFrame,
    *,
    credit_key: str = "CREDIT_ALL",
    bench_key: str = "CDB_ALL",
    start_date: str | None = None,
) -> dict[str, Any]:
    """Compute normalized NAV, excess NAV, drawdown series, and summary metrics."""
    if wealth_df is None or wealth_df.empty:
        return {"has_data": False, "series": [], "summary": {}}

    piv = wealth_df.pivot_table(index="date", columns="index_key", values="close", aggfunc="last").sort_index()
    if credit_key not in piv.columns or bench_key not in piv.columns:
        return {"has_data": False, "series": [], "summary": {}}

    sub = piv[[credit_key, bench_key]].dropna().copy()
    if start_date:
        sub = sub[sub.index >= start_date]
    if len(sub) < 2:
        return {"has_data": False, "series": [], "summary": {}}

    nav_credit = sub[credit_key] / float(sub[credit_key].iloc[0])
    nav_bench = sub[bench_key] / float(sub[bench_key].iloc[0])
    excess_nav = nav_credit / nav_bench
    dd_credit = (nav_credit / nav_credit.cummax() - 1.0) * 100.0
    dd_bench = (nav_bench / nav_bench.cummax() - 1.0) * 100.0

    rows = []
    for dt in sub.index:
        rows.append({
            "date": str(dt),
            "credit_nav": round(float(nav_credit.loc[dt]), 4),
            "bench_nav": round(float(nav_bench.loc[dt]), 4),
            "excess_nav": round(float(excess_nav.loc[dt]), 4),
            "credit_dd_pct": round(float(dd_credit.loc[dt]), 2),
            "bench_dd_pct": round(float(dd_bench.loc[dt]), 2),
        })

    return {
        "has_data": True,
        "credit_key": credit_key,
        "bench_key": bench_key,
        "start_date": str(sub.index[0]),
        "end_date": str(sub.index[-1]),
        "trading_days": int(len(sub)),
        "series": rows,
        "summary": {
            "credit": _calc_nav_stats(nav_credit),
            "bench": _calc_nav_stats(nav_bench),
            "excess_total_return_pct": round((float(excess_nav.iloc[-1]) - 1.0) * 100.0, 2),
        },
    }


def compute_forward_holding_stats(
    wealth_df: pd.DataFrame,
    metrics_df: pd.DataFrame,
    *,
    credit_key: str = "CREDIT_ALL",
    bench_key: str = "CDB_ALL",
    rating: str = "AA+",
    tenor: str = "3Y",
    benchmark: str = "CDB",
    horizons: list[tuple[str, int]] | None = None,
) -> dict[str, Any]:
    """Group entry dates strictly by entry-date pct_3y (no lookahead) and evaluate forward wealth returns."""
    if wealth_df is None or wealth_df.empty or metrics_df is None or metrics_df.empty:
        return {"has_data": False, "rows": [], "current_signal": None}

    piv = wealth_df.pivot_table(index="date", columns="index_key", values="close", aggfunc="last").sort_index()
    if credit_key not in piv.columns or bench_key not in piv.columns:
        return {"has_data": False, "rows": [], "current_signal": None}

    w_sub = piv[[credit_key, bench_key]].dropna().reset_index()
    m_sub = metrics_df[
        (metrics_df["metric_type"] == "credit_spread")
        & (metrics_df["benchmark"] == benchmark)
        & (metrics_df["rating"] == rating)
        & (metrics_df["tenor"] == tenor)
    ][["date", "value_bp", "pct_3y"]].dropna(subset=["date", "pct_3y"])

    if w_sub.empty or m_sub.empty:
        return {"has_data": False, "rows": [], "current_signal": None}

    merged = pd.merge(w_sub, m_sub, on="date", how="inner").sort_values("date").reset_index(drop=True)
    if len(merged) < 30:
        return {"has_data": False, "rows": [], "current_signal": None}

    credit_arr = merged[credit_key].to_numpy(dtype=float)
    bench_arr = merged[bench_key].to_numpy(dtype=float)
    pct_arr = merged["pct_3y"].to_numpy(dtype=float)
    buckets_all = np.array([_bucket_label(p) for p in pct_arr])

    horizon_defs = horizons or DEFAULT_HORIZONS
    result_rows: list[dict[str, Any]] = []
    n = len(merged)

    for h_label, h_days in horizon_defs:
        if n <= h_days:
            continue
        limit = n - h_days
        ret_c = (credit_arr[h_days:] / credit_arr[:limit] - 1.0) * 100.0
        ret_b = (bench_arr[h_days:] / bench_arr[:limit] - 1.0) * 100.0
        ret_ex = ret_c - ret_b

        # Exact peak-to-trough max drawdown within [t, t + h_days] for each entry t
        windows = np.lib.stride_tricks.sliding_window_view(credit_arr, h_days + 1)[:limit]
        run_max = np.maximum.accumulate(windows, axis=1)
        win_mdd = (windows / run_max - 1.0).min(axis=1) * 100.0

        b_slice = buckets_all[:limit]
        for b_label, _, _ in PERCENTILE_BUCKETS:
            mask = b_slice == b_label
            cnt = int(mask.sum())
            if cnt == 0:
                result_rows.append({
                    "bucket": b_label,
                    "horizon_label": h_label,
                    "horizon_days": h_days,
                    "sample_count": 0,
                    "win_rate_pct": None,
                    "excess_win_rate_pct": None,
                    "mean_return_pct": None,
                    "median_return_pct": None,
                    "mean_excess_pct": None,
                    "p25_return_pct": None,
                    "p75_return_pct": None,
                    "median_mdd_pct": None,
                    "worst_mdd_pct": None,
                })
                continue

            rc = ret_c[mask]
            re = ret_ex[mask]
            md = win_mdd[mask]
            result_rows.append({
                "bucket": b_label,
                "horizon_label": h_label,
                "horizon_days": h_days,
                "sample_count": cnt,
                "win_rate_pct": round(float((rc > 0).mean() * 100.0), 1),
                "excess_win_rate_pct": round(float((re > 0).mean() * 100.0), 1),
                "mean_return_pct": round(float(rc.mean()), 2),
                "median_return_pct": round(float(np.median(rc)), 2),
                "mean_excess_pct": round(float(re.mean()), 2),
                "p25_return_pct": round(float(np.percentile(rc, 25)), 2),
                "p75_return_pct": round(float(np.percentile(rc, 75)), 2),
                "median_mdd_pct": round(float(np.median(md)), 2),
                "worst_mdd_pct": round(float(md.min()), 2),
            })

    latest_row = merged.iloc[-1]
    latest_bucket = _bucket_label(float(latest_row["pct_3y"]))
    return {
        "has_data": True,
        "credit_key": credit_key,
        "bench_key": bench_key,
        "rating": rating,
        "tenor": tenor,
        "benchmark": benchmark,
        "sample_start": str(merged["date"].iloc[0]),
        "sample_end": str(merged["date"].iloc[-1]),
        "total_aligned_days": int(n),
        "rows": result_rows,
        "current_signal": {
            "date": str(latest_row["date"]),
            "spread_bp": round(float(latest_row["value_bp"]), 2),
            "pct_3y": round(float(latest_row["pct_3y"]), 2),
            "bucket": latest_bucket,
        },
    }

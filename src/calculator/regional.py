"""31-province regional credit spread, excess spread, and cross-sectional dispersion analytics (V2.0-A)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.fetcher.regional_adapter import PROVINCES_31


def compute_regional_analytics(
    regional_df: pd.DataFrame,
    metrics_df: pd.DataFrame | None = None,
    *,
    rating: str = "AA+",
    tenor: str = "3Y",
    benchmark: str = "CDB",
) -> dict[str, Any]:
    """Compute province snapshot table, regional excess spread, and std/IQR dispersion series."""
    if regional_df is None or regional_df.empty:
        return {
            "has_data": False,
            "provinces_31": PROVINCES_31,
            "rating": rating,
            "tenor": tenor,
            "latest_date": None,
            "national_spread_bp": None,
            "rows": [],
            "dispersion_series": [],
            "summary": {
                "provinces_covered": 0,
                "median_spread_bp": None,
                "std_bp": None,
                "iqr_bp": None,
            },
        }

    sub = regional_df[
        (regional_df["rating"] == rating)
        & (regional_df["tenor"] == tenor)
        & regional_df["spread_bp"].notna()
    ].copy()
    if sub.empty:
        return {
            "has_data": False,
            "provinces_31": PROVINCES_31,
            "rating": rating,
            "tenor": tenor,
            "latest_date": None,
            "national_spread_bp": None,
            "rows": [],
            "dispersion_series": [],
            "summary": {"provinces_covered": 0, "median_spread_bp": None, "std_bp": None, "iqr_bp": None},
        }

    sub = sub.sort_values(["date", "province"])
    latest_date = str(sub["date"].max())
    dates_sorted = sorted(sub["date"].unique().tolist())

    # Find reference national spread on or nearest prior to latest_date
    national_map: dict[str, float] = {}
    if metrics_df is not None and not metrics_df.empty:
        nat_sub = metrics_df[
            (metrics_df["metric_type"] == "credit_spread")
            & (metrics_df["benchmark"] == benchmark)
            & (metrics_df["rating"] == rating)
            & (metrics_df["tenor"] == tenor)
        ][["date", "value_bp"]].dropna()
        if not nat_sub.empty:
            nat_series = nat_sub.set_index("date")["value_bp"].sort_index()
            for dt in dates_sorted:
                prior = nat_series[nat_series.index <= dt]
                if not prior.empty:
                    national_map[dt] = float(prior.iloc[-1])

    latest_nat = national_map.get(latest_date)
    latest_dt_obj = pd.to_datetime(latest_date)

    # Previous ~1M date for monthly change
    prev_1m_date: str | None = None
    for dt in reversed(dates_sorted[:-1]):
        if (latest_dt_obj - pd.to_datetime(dt)).days >= 20:
            prev_1m_date = dt
            break

    prev_map: dict[str, float] = {}
    if prev_1m_date:
        prev_map = (
            sub[sub["date"] == prev_1m_date]
            .set_index("province")["spread_bp"]
            .to_dict()
        )

    latest_rows_df = sub[sub["date"] == latest_date].copy()
    rows: list[dict[str, Any]] = []
    for _, rec in latest_rows_df.iterrows():
        prov = str(rec["province"])
        val = float(rec["spread_bp"])
        excess = round(val - latest_nat, 2) if latest_nat is not None else None
        prev_val = prev_map.get(prov)
        chg_1m = round(val - float(prev_val), 2) if prev_val is not None and pd.notna(prev_val) else None
        hist = sub[sub["province"] == prov]["spread_bp"].dropna()
        pct_hist = round(float((hist <= val).mean() * 100.0), 1) if len(hist) >= 2 else None
        yld = rec.get("yield_pct")
        rows.append({
            "province": prov,
            "spread_bp": round(val, 2),
            "excess_spread_bp": excess,
            "chg_1m_bp": chg_1m,
            "hist_pct": pct_hist,
            "yield_pct": round(float(yld), 4) if pd.notna(yld) else None,
            "source": str(rec.get("source", "")),
        })

    rows.sort(key=lambda r: r["spread_bp"], reverse=True)

    disp_series: list[dict[str, Any]] = []
    for dt, grp in sub.groupby("date"):
        vals = grp["spread_bp"].dropna().to_numpy(dtype=float)
        if len(vals) < 2:
            continue
        q25 = float(np.percentile(vals, 25))
        q50 = float(np.percentile(vals, 50))
        q75 = float(np.percentile(vals, 75))
        std_val = float(np.std(vals, ddof=1))
        disp_series.append({
            "date": str(dt),
            "province_count": int(len(vals)),
            "median_bp": round(q50, 2),
            "q25_bp": round(q25, 2),
            "q75_bp": round(q75, 2),
            "iqr_bp": round(q75 - q25, 2),
            "std_bp": round(std_val, 2),
        })

    latest_vals = latest_rows_df["spread_bp"].dropna().to_numpy(dtype=float)
    summary = {
        "provinces_covered": int(len(latest_rows_df)),
        "median_spread_bp": round(float(np.median(latest_vals)), 2) if len(latest_vals) else None,
        "std_bp": round(float(np.std(latest_vals, ddof=1)), 2) if len(latest_vals) > 1 else None,
        "iqr_bp": round(float(np.percentile(latest_vals, 75) - np.percentile(latest_vals, 25)), 2) if len(latest_vals) > 1 else None,
    }

    return {
        "has_data": True,
        "provinces_31": PROVINCES_31,
        "rating": rating,
        "tenor": tenor,
        "latest_date": latest_date,
        "national_spread_bp": round(latest_nat, 2) if latest_nat is not None else None,
        "rows": rows,
        "dispersion_series": disp_series,
        "summary": summary,
    }

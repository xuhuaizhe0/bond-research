"""31-province regional credit spread, excess spread, history, and cross-sectional dispersion analytics."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from src.fetcher.regional_adapter import PROVINCES_31


def _downsample_weekly_dates(dates_sorted: list[str]) -> list[str]:
    """Keep weekly last trading day (and always latest date) when series exceeds 400 days."""
    if len(dates_sorted) <= 400:
        return dates_sorted
    s = pd.Series(dates_sorted, index=pd.to_datetime(dates_sorted))
    weekly = s.groupby(s.index.to_period("W")).last().tolist()
    if dates_sorted[-1] not in weekly:
        weekly.append(dates_sorted[-1])
    return sorted(set(weekly))


def compute_regional_analytics(
    regional_df: pd.DataFrame,
    metrics_df: pd.DataFrame | None = None,
    *,
    rating: str = "AA+",
    tenor: str = "3Y",
    benchmark: str = "CDB",
) -> dict[str, Any]:
    """Compute province snapshot table, regional excess spread, multi-province history, and std/IQR/max-min dispersion."""
    empty_out = {
        "has_data": False,
        "provinces_31": PROVINCES_31,
        "rating": rating,
        "tenor": tenor,
        "latest_date": None,
        "national_spread_bp": None,
        "rows": [],
        "dispersion_series": [],
        "history": {"dates": [], "series": {}},
        "summary": {
            "provinces_covered": 0,
            "median_spread_bp": None,
            "std_bp": None,
            "iqr_bp": None,
            "max_min_bp": None,
        },
    }
    if regional_df is None or regional_df.empty:
        return empty_out

    sub = regional_df[
        (regional_df["rating"] == rating)
        & (regional_df["tenor"] == tenor)
        & regional_df["spread_bp"].notna()
    ].copy()
    if sub.empty:
        return empty_out

    sub = sub.sort_values(["date", "province"])
    prov_sub = sub[sub["province"] != "全国"].copy()
    if prov_sub.empty:
        return empty_out

    latest_date = str(prov_sub["date"].max())
    dates_sorted = sorted(prov_sub["date"].unique().tolist())

    # National benchmark series: prefer explicit "全国" row in regional_df if present, else metrics_df
    national_map: dict[str, float] = {}
    nat_rows = sub[sub["province"] == "全国"]
    if not nat_rows.empty:
        national_map = (
            nat_rows.drop_duplicates(subset=["date"], keep="last")
            .set_index("date")["spread_bp"]
            .astype(float)
            .to_dict()
        )
    elif metrics_df is not None and not metrics_df.empty:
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

    prev_5d_date: str | None = None
    prev_1m_date: str | None = None
    for dt in reversed(dates_sorted[:-1]):
        gap = (latest_dt_obj - pd.to_datetime(dt)).days
        if prev_5d_date is None and gap >= 5:
            prev_5d_date = dt
        if gap >= 20:
            prev_1m_date = dt
            break

    prev_5d_map = (
        prov_sub[prov_sub["date"] == prev_5d_date].set_index("province")["spread_bp"].to_dict()
        if prev_5d_date
        else {}
    )
    prev_1m_map = (
        prov_sub[prov_sub["date"] == prev_1m_date].set_index("province")["spread_bp"].to_dict()
        if prev_1m_date
        else {}
    )

    latest_rows_df = prov_sub[prov_sub["date"] == latest_date].copy()
    rows: list[dict[str, Any]] = []
    for _, rec in latest_rows_df.iterrows():
        prov = str(rec["province"])
        val = float(rec["spread_bp"])
        excess = round(val - latest_nat, 2) if latest_nat is not None else None
        p5 = prev_5d_map.get(prov)
        p1m = prev_1m_map.get(prov)
        chg_5d = round(val - float(p5), 2) if p5 is not None and pd.notna(p5) else None
        chg_1m = round(val - float(p1m), 2) if p1m is not None and pd.notna(p1m) else None
        hist = prov_sub[prov_sub["province"] == prov]["spread_bp"].dropna()
        pct_hist = round(float((hist <= val).mean() * 100.0), 1) if len(hist) >= 2 else None
        yld = rec.get("yield_pct")
        rows.append({
            "province": prov,
            "spread_bp": round(val, 2),
            "excess_spread_bp": excess,
            "chg_5d_bp": chg_5d,
            "chg_1m_bp": chg_1m,
            "hist_pct": pct_hist,
            "yield_pct": round(float(yld), 4) if pd.notna(yld) else None,
            "source": str(rec.get("source", "")),
        })

    rows.sort(key=lambda r: r["spread_bp"], reverse=True)

    sample_dates = set(_downsample_weekly_dates(dates_sorted))
    disp_series: list[dict[str, Any]] = []
    for dt, grp in prov_sub.groupby("date"):
        if str(dt) not in sample_dates:
            continue
        vals = grp["spread_bp"].dropna().to_numpy(dtype=float)
        if len(vals) < 2:
            continue
        q25 = float(np.percentile(vals, 25))
        q50 = float(np.percentile(vals, 50))
        q75 = float(np.percentile(vals, 75))
        std_val = float(np.std(vals, ddof=1))
        max_min = float(np.max(vals) - np.min(vals))
        disp_series.append({
            "date": str(dt),
            "province_count": int(len(vals)),
            "median_bp": round(q50, 2),
            "q25_bp": round(q25, 2),
            "q75_bp": round(q75, 2),
            "iqr_bp": round(q75 - q25, 2),
            "std_bp": round(std_val, 2),
            "max_min_bp": round(max_min, 2),
        })

    # Weekly-downsampled multi-province history
    hist_dates = sorted(sample_dates)
    piv = (
        sub[sub["date"].isin(sample_dates)]
        .pivot_table(index="date", columns="province", values="spread_bp", aggfunc="last")
        .reindex(hist_dates)
    )
    hist_series: dict[str, list[float | None]] = {}
    for col in piv.columns:
        vals_col = []
        for v in piv[col].tolist():
            if v is None or pd.isna(v):
                vals_col.append(None)
            else:
                fv = float(v)
                vals_col.append(None if (math.isnan(fv) or math.isinf(fv)) else round(fv, 2))
        hist_series[str(col)] = vals_col

    latest_vals = latest_rows_df["spread_bp"].dropna().to_numpy(dtype=float)
    summary = {
        "provinces_covered": int(len(latest_rows_df)),
        "median_spread_bp": round(float(np.median(latest_vals)), 2) if len(latest_vals) else None,
        "std_bp": round(float(np.std(latest_vals, ddof=1)), 2) if len(latest_vals) > 1 else None,
        "iqr_bp": round(float(np.percentile(latest_vals, 75) - np.percentile(latest_vals, 25)), 2) if len(latest_vals) > 1 else None,
        "max_min_bp": round(float(np.max(latest_vals) - np.min(latest_vals)), 2) if len(latest_vals) > 1 else None,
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
        "history": {
            "dates": hist_dates,
            "series": hist_series,
        },
        "summary": summary,
    }

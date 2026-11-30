"""Historical credit & policy event study module (T-20 to T+120 trading days)."""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np
import pandas as pd


def _filter_metric_series(
    metrics_df: pd.DataFrame,
    *,
    metric_type: str,
    benchmark: str,
    rating: str,
    tenor: str,
) -> pd.DataFrame:
    sub = metrics_df[
        (metrics_df["metric_type"] == metric_type)
        & (metrics_df["benchmark"] == benchmark)
        & (metrics_df["rating"] == rating)
        & (metrics_df["tenor"] == tenor)
    ].sort_values("date")
    return sub.drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)


def compute_event_study_summary(
    metrics_df: pd.DataFrame,
    events: Sequence[dict[str, Any]],
    *,
    metric_type: str = "credit_spread",
    benchmark: str = "CDB",
    rating: str = "AA(2)",
    tenor: str = "3Y",
    horizons: Sequence[int] = (5, 20, 60, 120),
    recovery_tolerance_bp: float = 5.0,
) -> pd.DataFrame:
    """Compute pre/post event spread changes (BP), peak widening, and recovery duration."""
    if metrics_df is None or metrics_df.empty or not events:
        return pd.DataFrame()

    series_df = _filter_metric_series(
        metrics_df,
        metric_type=metric_type,
        benchmark=benchmark,
        rating=rating,
        tenor=tenor,
    )
    if series_df.empty:
        return pd.DataFrame()

    dates = series_df["date"].tolist()
    vals = pd.to_numeric(series_df["value_bp"], errors="coerce").to_numpy(dtype="float64")
    date_arr = np.asarray(dates, dtype="object")

    rows: list[dict[str, Any]] = []
    for ev in events:
        ev_date = str(ev.get("date", ""))
        idx0 = int(np.searchsorted(date_arr, ev_date, side="left"))
        if idx0 >= len(dates):
            continue
        t0_val = float(vals[idx0])
        if np.isnan(t0_val):
            continue

        row: dict[str, Any] = {
            "事件名称": str(ev.get("name", ev_date)),
            "类别": str(ev.get("category", "")),
            "事件日(T0)": dates[idx0],
            "T0利差(BP)": round(t0_val, 2),
        }

        # Pre-event 20D change (T0 - T-20)
        row["前20日变动(BP)"] = round(t0_val - float(vals[idx0 - 20]), 2) if idx0 >= 20 and not np.isnan(vals[idx0 - 20]) else np.nan

        for h in horizons:
            col = f"后{h}日变动(BP)"
            if idx0 + h < len(vals) and not np.isnan(vals[idx0 + h]):
                row[col] = round(float(vals[idx0 + h]) - t0_val, 2)
            else:
                row[col] = np.nan

        post_end = min(len(vals), idx0 + 121)
        post_slice = vals[idx0:post_end] - t0_val
        valid_post = post_slice[~np.isnan(post_slice)]
        peak_widen = float(np.max(valid_post)) if len(valid_post) > 0 else np.nan
        row["120日最大走阔(BP)"] = round(peak_widen, 2) if not np.isnan(peak_widen) else np.nan

        # Recovery days: after peak (if widened > recovery_tolerance_bp), first trading day returning <= T0 + tol
        rec_label = "-"
        if len(valid_post) > 1 and peak_widen > recovery_tolerance_bp:
            peak_rel = int(np.nanargmax(post_slice))
            recovered = np.where(post_slice[peak_rel + 1 :] <= recovery_tolerance_bp)[0]
            if len(recovered) > 0:
                rec_days = int(peak_rel + 1 + recovered[0])
                rec_label = f"{rec_days} 交易日"
            else:
                rec_label = "未修复(>120日)"
        elif len(valid_post) > 1:
            rec_label = "未显著走阔"
        row["修复耗时"] = rec_label
        rows.append(row)

    return pd.DataFrame(rows)


def build_event_trajectories(
    metrics_df: pd.DataFrame,
    events: Sequence[dict[str, Any]],
    *,
    metric_type: str = "credit_spread",
    benchmark: str = "CDB",
    rating: str = "AA(2)",
    tenor: str = "3Y",
    pre_days: int = 20,
    post_days: int = 120,
) -> pd.DataFrame:
    """Build relative trading-day trajectories (T-pre_days .. T+post_days) around each event."""
    if metrics_df is None or metrics_df.empty or not events:
        return pd.DataFrame()

    series_df = _filter_metric_series(
        metrics_df,
        metric_type=metric_type,
        benchmark=benchmark,
        rating=rating,
        tenor=tenor,
    )
    if series_df.empty:
        return pd.DataFrame()

    dates = series_df["date"].tolist()
    vals = pd.to_numeric(series_df["value_bp"], errors="coerce").to_numpy(dtype="float64")
    date_arr = np.asarray(dates, dtype="object")

    records: list[dict[str, Any]] = []
    for ev in events:
        ev_date = str(ev.get("date", ""))
        ev_name = str(ev.get("name", ev_date))
        idx0 = int(np.searchsorted(date_arr, ev_date, side="left"))
        if idx0 >= len(dates):
            continue
        t0_val = float(vals[idx0])
        if np.isnan(t0_val):
            continue

        lo = max(0, idx0 - pre_days)
        hi = min(len(dates), idx0 + post_days + 1)
        for idx in range(lo, hi):
            if np.isnan(vals[idx]):
                continue
            records.append({
                "event_name": ev_name,
                "event_date": dates[idx0],
                "day_offset": idx - idx0,
                "date": dates[idx],
                "value_bp": float(vals[idx]),
                "delta_from_t0_bp": float(vals[idx]) - t0_val,
            })

    return pd.DataFrame(records)


def build_single_event_cross_rating(
    metrics_df: pd.DataFrame,
    event: dict[str, Any],
    *,
    benchmark: str = "CDB",
    tenor: str = "3Y",
    pre_days: int = 20,
    post_days: int = 40,
    horizons: Sequence[int] = (5, 10, 20, 40),
) -> dict[str, Any]:
    """Compare credit & rating spreads across AAA/AA+/AA/AA(2) around a single event date."""
    if metrics_df is None or metrics_df.empty or not event:
        return {"has_data": False, "event": event or {}, "summary_rows": [], "trajectories": {}}

    ev_date = str(event.get("date", ""))
    series_specs: list[tuple[str, str, str, str]] = [
        ("AAA 信用利差", "credit_spread", benchmark, "AAA"),
        ("AA+ 信用利差", "credit_spread", benchmark, "AA+"),
        ("AA 信用利差", "credit_spread", benchmark, "AA"),
        ("AA(2) 信用利差", "credit_spread", benchmark, "AA(2)"),
        ("AA+-AAA 等级利差", "adjacent_rating_spread", "AAA", "AA+-AAA"),
        ("AA-AA+ 等级利差", "adjacent_rating_spread", "AA+", "AA-AA+"),
        ("AA(2)-AAA 等级利差", "rating_spread", "AAA", "AA(2)-AAA"),
    ]

    summary_rows: list[dict[str, Any]] = []
    trajectories: dict[str, list[dict[str, Any]]] = {}
    t0_actual: str | None = None

    for label, mtype, bench_val, r_val in series_specs:
        sub = _filter_metric_series(
            metrics_df,
            metric_type=mtype,
            benchmark=bench_val,
            rating=r_val,
            tenor=tenor,
        )
        if sub.empty:
            continue
        dates = sub["date"].tolist()
        vals = pd.to_numeric(sub["value_bp"], errors="coerce").to_numpy(dtype="float64")
        date_arr = np.asarray(dates, dtype="object")
        idx0 = int(np.searchsorted(date_arr, ev_date, side="left"))
        if idx0 >= len(dates):
            continue
        t0_val = float(vals[idx0])
        if np.isnan(t0_val):
            continue
        if t0_actual is None:
            t0_actual = dates[idx0]

        s_row: dict[str, Any] = {
            "series_label": label,
            "t0_date": dates[idx0],
            "t0_bp": round(t0_val, 2),
        }
        for h in horizons:
            key_h = f"d_{h}d_bp"
            if idx0 + h < len(vals) and not np.isnan(vals[idx0 + h]):
                s_row[key_h] = round(float(vals[idx0 + h]) - t0_val, 2)
            else:
                s_row[key_h] = None
        # Latest point change since T0
        s_row["d_latest_bp"] = round(float(vals[-1]) - t0_val, 2) if not np.isnan(vals[-1]) else None
        s_row["latest_date"] = dates[-1]
        summary_rows.append(s_row)

        lo = max(0, idx0 - pre_days)
        hi = min(len(dates), idx0 + post_days + 1)
        traj_pts: list[dict[str, Any]] = []
        for idx in range(lo, hi):
            if np.isnan(vals[idx]):
                continue
            traj_pts.append({
                "day_offset": idx - idx0,
                "date": dates[idx],
                "value_bp": round(float(vals[idx]), 2),
                "delta_from_t0_bp": round(float(vals[idx]) - t0_val, 2),
            })
        trajectories[label] = traj_pts

    return {
        "has_data": bool(summary_rows),
        "event": event,
        "t0_actual": t0_actual,
        "benchmark": benchmark,
        "tenor": tenor,
        "summary_rows": summary_rows,
        "trajectories": trajectories,
    }

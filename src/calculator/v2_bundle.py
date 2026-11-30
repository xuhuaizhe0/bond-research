"""Unified V2.0-A analytics payload builder shared by static bundler and local API server."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.fetcher.regional_adapter import PROVINCES_31

from .backtest import compute_forward_holding_stats, compute_wealth_nav_comparison
from .regional import compute_regional_analytics

REGIONAL_TEMPLATE_CSV = "\n".join([
    "date,province,rating,tenor,spread_bp,yield_pct",
    "2026-10-31,江苏,AA+,3Y,28.5,2.24",
    "2026-10-31,浙江,AA+,3Y,25.2,2.21",
    "2026-10-31,广东,AA+,3Y,22.8,2.18",
    "2026-10-31,山东,AA+,3Y,54.6,2.50",
    "2026-10-31,贵州,AA+,3Y,118.4,3.14",
    "2026-10-31,云南,AA+,3Y,96.0,2.91",
    "2026-10-31,天津,AA+,3Y,68.5,2.64",
]) + "\n"

WEALTH_PAIR_DEFS: list[tuple[str, str, str, str, str]] = [
    ("ALL", "CREDIT_ALL", "CDB_ALL", "3Y", "中债信用债总财富指数 vs 国开债总财富指数"),
    ("1-3Y", "CREDIT_1_3Y", "CDB_1_3Y", "3Y", "中债信用债1-3年 vs 国开债1-3年"),
    ("3-5Y", "CREDIT_3_5Y", "CDB_3_5Y", "5Y", "中债信用债3-5年 vs 国开债3-5年"),
]


def _build_macro_payload(
    macro_df: pd.DataFrame,
    metrics_df: pd.DataFrame,
    config: dict[str, Any],
) -> dict[str, Any]:
    macro_cfg = config.get("macro_indicators", {}) or {}

    # Build monthly LGFV credit spread benchmark from daily metrics
    spread_months: list[str] = []
    monthly_spread_map: dict[str, dict[str, float]] = {}
    if metrics_df is not None and not metrics_df.empty:
        cs = metrics_df[
            (metrics_df["metric_type"] == "credit_spread")
            & (metrics_df["benchmark"] == "CDB")
            & (metrics_df["tenor"] == "3Y")
            & (metrics_df["rating"].isin(["AAA", "AA+", "AA(2)"]))
        ].copy()
        if not cs.empty:
            cs["month"] = cs["date"].astype(str).str.slice(0, 7)
            grp = cs.groupby(["rating", "month"])["value_bp"].mean()
            for r in ("AAA", "AA+", "AA(2)"):
                if r in grp.index.get_level_values(0):
                    s = grp.loc[r]
                    monthly_spread_map[r] = {str(k): round(float(v), 2) for k, v in s.items()}
                    spread_months.extend([str(k) for k in s.index])

    macro_months = macro_df["month"].astype(str).tolist() if macro_df is not None and not macro_df.empty else []
    all_months = sorted(set(macro_months) | set(spread_months))

    indicators_out: dict[str, Any] = {}
    correlations: list[dict[str, Any]] = []
    aa2_series = pd.Series(
        [monthly_spread_map.get("AA(2)", {}).get(m, np.nan) for m in all_months],
        index=all_months,
        dtype=float,
    )

    for key, meta in macro_cfg.items():
        sub = (
            macro_df[macro_df["indicator_key"] == key].drop_duplicates(subset=["month"], keep="last")
            if macro_df is not None and not macro_df.empty
            else pd.DataFrame()
        )
        val_map = (
            dict(zip(sub["month"].astype(str), pd.to_numeric(sub["value"], errors="coerce")))
            if not sub.empty
            else {}
        )
        aligned_vals = [
            None if (m not in val_map or pd.isna(val_map[m])) else round(float(val_map[m]), 4)
            for m in all_months
        ]
        non_null = [(m, v) for m, v in zip(all_months, aligned_vals) if v is not None]
        is_placeholder = meta.get("source") == "placeholder"
        indicators_out[key] = {
            "key": key,
            "name": meta.get("name", key),
            "unit": meta.get("unit", ""),
            "category": meta.get("category", ""),
            "source_type": meta.get("source", ""),
            "is_placeholder": is_placeholder,
            "count": len(non_null),
            "latest_month": non_null[-1][0] if non_null else None,
            "latest_value": non_null[-1][1] if non_null else None,
            "values": aligned_vals,
        }

        if len(non_null) >= 12:
            m_ser = pd.Series(
                [np.nan if v is None else float(v) for v in aligned_vals],
                index=all_months,
                dtype=float,
            )
            joined = pd.concat([aa2_series.rename("spread"), m_ser.rename("macro")], axis=1).dropna()
            if len(joined) >= 12 and joined["macro"].std() > 1e-9 and joined["spread"].std() > 1e-9:
                corr_lvl = float(joined["spread"].corr(joined["macro"]))
                correlations.append({
                    "key": key,
                    "name": meta.get("name", key),
                    "category": meta.get("category", ""),
                    "sample_months": int(len(joined)),
                    "corr_level": round(corr_lvl, 3),
                })

    spread_monthly_out = {
        r: [monthly_spread_map.get(r, {}).get(m, None) for m in all_months]
        for r in ("AAA", "AA+", "AA(2)")
    }

    return {
        "months": all_months,
        "indicators": indicators_out,
        "spread_monthly": spread_monthly_out,
        "correlations": correlations,
    }


def build_v2_analytics_bundle(
    metrics_df: pd.DataFrame,
    wealth_df: pd.DataFrame,
    macro_df: pd.DataFrame,
    regional_df: pd.DataFrame,
    config: dict[str, Any],
) -> dict[str, Any]:
    """Assemble V2.0-A wealth backtest, macro drivers, and 31-province regional analytics."""
    ratings = list(config.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))

    wealth_nav: dict[str, Any] = {}
    conditional_backtest: dict[str, dict[str, Any]] = {}
    for pair_key, c_key, b_key, tenor_ref, label in WEALTH_PAIR_DEFS:
        nav_obj = compute_wealth_nav_comparison(wealth_df, credit_key=c_key, bench_key=b_key)
        nav_obj["label"] = label
        nav_obj["tenor_ref"] = tenor_ref
        wealth_nav[pair_key] = nav_obj

        conditional_backtest[pair_key] = {}
        for r in ratings:
            conditional_backtest[pair_key][r] = compute_forward_holding_stats(
                wealth_df,
                metrics_df,
                credit_key=c_key,
                bench_key=b_key,
                rating=r,
                tenor=tenor_ref,
                benchmark="CDB",
            )

    macro_payload = _build_macro_payload(macro_df, metrics_df, config)

    has_regional = regional_df is not None and not regional_df.empty
    regional_combos: dict[str, Any] = {}
    combo_options: list[dict[str, str]] = []
    if has_regional:
        seen_pairs = (
            regional_df[["rating", "tenor"]]
            .dropna()
            .drop_duplicates()
            .values.tolist()
        )
        # Prioritize balanced-weighted, median, arithmetic mean first, then others
        priority = {("全评级(超额利差)", "余额平均"): 0, ("全评级(超额利差)", "中位数"): 1, ("全评级(超额利差)", "算术平均"): 2}
        seen_pairs.sort(key=lambda pair: (priority.get((str(pair[0]), str(pair[1])), 99), str(pair[0]), str(pair[1])))
        for r_raw, t_raw in seen_pairs:
            r_str = str(r_raw)
            t_str = str(t_raw)
            res = compute_regional_analytics(regional_df, metrics_df, rating=r_str, tenor=t_str, benchmark="CDB")
            if res.get("has_data"):
                c_key = f"{r_str}_{t_str}"
                regional_combos[c_key] = res
                combo_options.append({"key": c_key, "label": f"{r_str} · {t_str}"})

    default_combo = combo_options[0]["key"] if combo_options else ""

    regional_payload = {
        "has_data": bool(regional_combos),
        "provinces_31": PROVINCES_31,
        "combo_options": combo_options,
        "default_combo": default_combo,
        "combos": regional_combos,
        "template_csv": REGIONAL_TEMPLATE_CSV,
        "import_hint": "data/manual_import/regional/",
    }

    return {
        "wealth_nav": wealth_nav,
        "conditional_backtest": conditional_backtest,
        "macro": macro_payload,
        "regional": regional_payload,
    }

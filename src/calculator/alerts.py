"""Four-dimensional risk alert rules: Valuation, Liquidity, Credit, and Data Quality."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

import pandas as pd

from .spreads import pick_primary_rating_spread


@dataclass(frozen=True)
class AlertItem:
    """Structured alert item displayed as categorized dashboard banners and in reports."""

    level: str  # "warning" | "error" | "info"
    category: str  # "valuation" | "liquidity" | "credit" | "data"
    code: str
    title: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def evaluate_alerts(
    metrics_df: pd.DataFrame,
    config: dict[str, Any],
    *,
    funding_df: pd.DataFrame | None = None,
    status: dict[str, Any] | None = None,
    as_of_date: date | None = None,
) -> list[AlertItem]:
    """Evaluate Valuation, Liquidity, Credit, and Data Quality alerts."""
    alerts_cfg = config.get("alerts", {})
    crowding_thr = float(alerts_cfg.get("crowding_percentile_threshold", 10.0))
    repricing_thr = float(alerts_cfg.get("repricing_20d_bp_threshold", 15.0))
    zscore_thr = float(alerts_cfg.get("repricing_20d_zscore_threshold", 2.0))
    adaptive_z_thr = float(alerts_cfg.get("adaptive_zscore_threshold", zscore_thr))
    adaptive_std_mult = float(alerts_cfg.get("adaptive_std_multiplier", 1.5))
    adaptive_min_floor = float(alerts_cfg.get("adaptive_min_bp_floor", 6.0))
    accel_streak_thr = int(alerts_cfg.get("accel_streak_days_threshold", 5))
    dr007_jump_thr = float(alerts_cfg.get("liquidity_dr007_20d_bp", 25.0))
    r007_spread_thr = float(alerts_cfg.get("liquidity_r007_dr007_bp", 30.0))
    sync_widen_thr = float(alerts_cfg.get("liquidity_sync_widening_20d_bp", 10.0))
    stale_thr = int(alerts_cfg.get("stale_calendar_days_threshold", 5))

    today = as_of_date or date.today()
    items: list[AlertItem] = []

    if metrics_df is None or metrics_df.empty:
        items.append(
            AlertItem(
                level="error",
                category="data",
                code="NO_DATA",
                title="数据缺失：暂无可用利差数据",
                detail="请点击侧边栏“立即增量更新数据”或在命令行运行 run_update.py 初始化数据。",
            )
        )
        return items

    # 1. Data quality & staleness alerts
    latest_date_str = str(metrics_df["date"].max())
    latest_dt = pd.to_datetime(latest_date_str).date()
    gap_days = (today - latest_dt).days
    if gap_days > stale_thr:
        items.append(
            AlertItem(
                level="warning",
                category="data",
                code="DATA_STALE",
                title=f"数据质量提醒：最新交易日滞后 {gap_days} 个自然日",
                detail=f"本地最新交易日为 {latest_date_str}，距今已超过 {stale_thr} 天，请检查接口连通性。",
            )
        )

    if status:
        q_report = status.get("curve_quality_report", [])
        bad_curves = [r["series_key"] for r in q_report if r.get("quality_status") in ("缺失", "滞后断更")]
        if bad_curves:
            items.append(
                AlertItem(
                    level="warning",
                    category="data",
                    code="CURVE_QUALITY_ISSUE",
                    title="数据质量提醒：部分序列存在滞后或缺失",
                    detail=f"请前往“08 数据覆盖与质量台账”核查序列：{', '.join(bad_curves)}。",
                )
            )

        anomalies = status.get("yield_anomalies", {}) or {}
        if int(anomalies.get("recent_count", 0)) > 0:
            items.append(
                AlertItem(
                    level="warning" if anomalies.get("has_severe") else "info",
                    category="data",
                    code="DATA_ANOMALY",
                    title=f"数据质量巡检：近 {anomalies.get('lookback_days', 120)} 日发现 {anomalies.get('recent_count')} 条收益率异常记录",
                    detail="包含单日大幅跳变或评级收益率倒挂，请前往“08 数据覆盖与质量台账”核查明细。",
                )
            )

    bench = config.get("benchmarks", {}).get("primary", "CDB")
    display_tenors = list(config.get("display_tenors", ["1Y", "3Y", "5Y"]))
    core_ratings = list(config.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))

    credit_sub = metrics_df[
        (metrics_df["metric_type"] == "credit_spread")
        & (metrics_df["benchmark"] == bench)
        & (metrics_df["tenor"].isin(display_tenors))
        & (metrics_df["rating"].isin(core_ratings))
    ]
    latest_credit = credit_sub.sort_values("date").groupby(["rating", "tenor"], as_index=False).last()

    # 2. Valuation alert: low 3Y percentile (<10%), annotated with post-2023H2 regime percentile
    crowded_labels: list[str] = []
    for _, row in latest_credit.iterrows():
        pct3 = row.get("pct_3y")
        if pd.notna(pct3) and float(pct3) < crowding_thr:
            p_post = row.get("pct_post_2023h2")
            post_note = f"/化债后{float(p_post):.0f}%" if pd.notna(p_post) else ""
            crowded_labels.append(f"{row['rating']}({row['tenor']}): 3Y分位{float(pct3):.1f}%{post_note}")

    primary_pair = pick_primary_rating_spread(metrics_df, tenor="3Y")
    rs_latest = None
    if primary_pair:
        rs_df = metrics_df[
            (metrics_df["metric_type"] == "rating_spread")
            & (metrics_df["rating"] == primary_pair)
            & (metrics_df["tenor"] == "3Y")
        ].sort_values("date")
        if not rs_df.empty:
            rs_latest = rs_df.iloc[-1]
            if pd.notna(rs_latest["pct_3y"]) and float(rs_latest["pct_3y"]) < crowding_thr:
                p_post = rs_latest.get("pct_post_2023h2")
                post_note = f"/化债后{float(p_post):.0f}%" if pd.notna(p_post) else ""
                crowded_labels.append(f"{primary_pair}(3Y): 3Y分位{float(rs_latest['pct_3y']):.1f}%{post_note}")

    if crowded_labels:
        preview = "、".join(crowded_labels[:5])
        if len(crowded_labels) > 5:
            preview += f" 等 {len(crowded_labels)} 项"
        items.append(
            AlertItem(
                level="warning",
                category="valuation",
                code="VALUATION_LOW_COMPENSATION",
                title=f"估值预警：核心利差风险补偿较薄（近3年分位 < {crowding_thr:.0f}%）",
                detail=f"{preview}。若化债后分位同步偏低，需警惕短期配置性价比不足。",
            )
        )

    # 3. Liquidity alert: DR007 surge OR R007-DR007 stratification OR broad-based credit widening
    liq_reasons: list[str] = []
    if funding_df is not None and not funding_df.empty:
        fdf = funding_df.copy()
        dr = fdf[fdf["rate_key"] == "DR007"].sort_values("date")
        if len(dr) > 20:
            dr_20d_bp = (float(dr["rate_pct"].iloc[-1]) - float(dr["rate_pct"].iloc[-21])) * 100.0
            if dr_20d_bp >= dr007_jump_thr:
                liq_reasons.append(f"DR007近20日上行 {dr_20d_bp:+.1f} BP (≥{dr007_jump_thr:.0f})")

    fs_df = metrics_df[metrics_df["metric_type"] == "funding_spread"].sort_values("date")
    if not fs_df.empty:
        fs_val = float(fs_df["value_bp"].iloc[-1])
        if fs_val >= r007_spread_thr:
            liq_reasons.append(f"非银分层 R007-DR007 达 {fs_val:.1f} BP (≥{r007_spread_thr:.0f})")

    sync_3y = latest_credit[
        (latest_credit["tenor"] == "3Y")
        & (latest_credit["rating"].isin(["AAA", "AA+", "AA(2)"]))
    ]
    if len(sync_3y) >= 3 and (sync_3y["delta_20d_bp"].fillna(-999) >= sync_widen_thr).all():
        vals_str = ", ".join(f"{r['rating']}:{float(r['delta_20d_bp']):+.1f}BP" for _, r in sync_3y.iterrows())
        liq_reasons.append(f"各等级3Y利差近20日同步走阔 ({vals_str})")

    if liq_reasons:
        items.append(
            AlertItem(
                level="warning",
                category="liquidity",
                code="LIQUIDITY_STRESS",
                title="流动性预警：资金面或跨等级赎回压力抬升",
                detail="；".join(liq_reasons) + "。",
            )
        )

    # 4. Adaptive credit repricing & acceleration alerts across 3Y rating/adjacent pairs
    pair_specs: list[tuple[str, str]] = [
        ("rating_spread", "AA(2)-AAA"),
        ("rating_spread", "AA-AAA"),
        ("rating_spread", "AA--AAA"),
        ("rating_spread", "AA+-AAA"),
        ("adjacent_rating_spread", "AA-AA+"),
        ("adjacent_rating_spread", "AA(2)-AA"),
    ]
    repricing_hits: list[tuple[str, float, float, float | None, float]] = []
    accel_hits: list[tuple[str, float, int]] = []

    for mtype, p_label in pair_specs:
        p_df = metrics_df[
            (metrics_df["metric_type"] == mtype)
            & (metrics_df["rating"] == p_label)
            & (metrics_df["tenor"] == "3Y")
        ].sort_values("date")
        if p_df.empty:
            continue
        last_row = p_df.iloc[-1]
        delta_20 = last_row.get("delta_20d_bp")
        zscore = last_row.get("delta_20d_zscore")
        valid_d20 = pd.to_numeric(p_df["delta_20d_bp"], errors="coerce").dropna().tail(756)

        if len(valid_d20) >= 60:
            hist_std = float(valid_d20.std(ddof=1))
            eff_thr = max(adaptive_min_floor, adaptive_std_mult * hist_std)
            triggered = (
                pd.notna(delta_20)
                and float(delta_20) >= eff_thr
                and ((pd.notna(zscore) and float(zscore) >= adaptive_z_thr) or float(delta_20) >= repricing_thr)
            )
        else:
            eff_thr = repricing_thr
            triggered = pd.notna(delta_20) and float(delta_20) >= eff_thr

        if triggered:
            repricing_hits.append((
                p_label,
                float(last_row["value_bp"]),
                float(delta_20),
                float(zscore) if pd.notna(zscore) else None,
                eff_thr,
            ))

        a20 = last_row.get("accel_20d_bp")
        streak = last_row.get("accel_pos_streak")
        if pd.notna(a20) and float(a20) > 0.0 and pd.notna(streak) and int(streak) >= accel_streak_thr:
            accel_hits.append((p_label, float(a20), int(streak)))

    if repricing_hits:
        # Prioritize primary_pair first if present
        repricing_hits.sort(key=lambda x: (0 if x[0] == primary_pair else 1, -x[2]))
        lead = repricing_hits[0]
        z_note = f"（近3年变动 Z-score={lead[3]:+.2f}）" if lead[3] is not None else ""
        is_extreme = lead[3] is None or lead[3] >= adaptive_z_thr
        extra = ""
        if len(repricing_hits) > 1:
            others = "、".join(f"{x[0]}({x[2]:+.1f}BP/阈值{x[4]:.1f})" for x in repricing_hits[1:4])
            extra = f"；联动异常对：{others}"
        items.append(
            AlertItem(
                level="error" if is_extreme else "warning",
                category="credit",
                code="CREDIT_REPRICING",
                title=f"信用预警：{lead[0]} 3Y 近20日走阔 {lead[2]:+.1f} BP",
                detail=(
                    f"3年期等级利差 {lead[0]} 当前为 {lead[1]:.1f} BP，"
                    f"近20个交易日走阔超过自适应阈值 {lead[4]:.1f} BP{z_note}{extra}，提示下沉信用风险重定价。"
                ),
            )
        )

    if accel_hits:
        accel_hits.sort(key=lambda x: (-x[2], -x[1]))
        top_a = accel_hits[0]
        all_desc = "、".join(f"{x[0]}(连续{x[2]}日/+Δ={x[1]:+.1f}BP)" for x in accel_hits[:4])
        items.append(
            AlertItem(
                level="error" if top_a[2] >= accel_streak_thr * 2 else "warning",
                category="credit",
                code="CREDIT_ACCELERATION",
                title=f"信用加速度预警：{top_a[0]} 等级利差连续 {top_a[2]} 日加速走阔",
                detail=f"3年期等级利差 20日变化二阶加速度持续为正：{all_desc}，提示信用分层风险正在加速发散。",
            )
        )

    return items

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
                    detail=f"请前往“05 数据覆盖与质量台账”核查序列：{', '.join(bad_curves)}。",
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

    # 4. Credit alert: AA(2)-AAA 3Y 20D widening >= 15 BP (validated with 3Y Z-score)
    if rs_latest is not None:
        delta_20 = rs_latest.get("delta_20d_bp")
        zscore = rs_latest.get("delta_20d_zscore")
        if pd.notna(delta_20) and float(delta_20) >= repricing_thr:
            z_note = f"（近3年变动 Z-score={float(zscore):+.2f}）" if pd.notna(zscore) else ""
            is_extreme = pd.isna(zscore) or float(zscore) >= zscore_thr
            items.append(
                AlertItem(
                    level="error" if is_extreme else "warning",
                    category="credit",
                    code="CREDIT_REPRICING",
                    title=f"信用预警：{primary_pair} 3Y 近20日走阔 {float(delta_20):+.1f} BP",
                    detail=(
                        f"3年期等级利差 {primary_pair} 当前为 {float(rs_latest['value_bp']):.1f} BP，"
                        f"近20个交易日走阔超过 {repricing_thr:.0f} BP 阈值{z_note}，提示下沉信用风险重定价。"
                    ),
                )
            )

    return items

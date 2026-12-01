"""Incremental yield curve & funding rate orchestrator with per-curve tracking and revision logs."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
import json
from pathlib import Path
from typing import Any

import pandas as pd

from src.calculator.alerts import evaluate_alerts
from src.calculator.spreads import compute_all_spreads, compute_funding_percentiles, detect_yield_anomalies
from src.config import AppPaths, get_curve_keys, load_config, resolve_paths

from .akshare_adapter import AkShareAdapter
from .base import coalesce_yield_frames, empty_yield_frame, upsert_yield_frames
from .chinabond_adapter import ChinaBondAdapter
from .ifind_adapter import IFinDAdapter
from .macro_adapter import MacroDriverAdapter, empty_macro_frame
from .manual_adapter import ManualImportAdapter
from .regional_adapter import RegionalSpreadAdapter, empty_regional_frame

REVISION_COLUMNS = [
    "revised_at",
    "date",
    "curve_key",
    "tenor",
    "old_yield_pct",
    "new_yield_pct",
    "diff_bp",
    "old_source",
    "new_source",
]


def _empty_funding_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.Series(dtype="object"),
        "rate_key": pd.Series(dtype="object"),
        "rate_pct": pd.Series(dtype="float64"),
        "source": pd.Series(dtype="object"),
    })


def _empty_revision_frame() -> pd.DataFrame:
    return pd.DataFrame({col: pd.Series(dtype="object") for col in REVISION_COLUMNS})


class YieldDataManager:
    """Coordinate per-curve incremental updates, funding rates, revisions, and quality audits."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        paths: AppPaths | None = None,
        *,
        ifind_adapter: IFinDAdapter | None = None,
        chinabond_adapter: ChinaBondAdapter | None = None,
        akshare_adapter: AkShareAdapter | None = None,
        manual_adapter: ManualImportAdapter | None = None,
        macro_adapter: MacroDriverAdapter | None = None,
        regional_adapter: RegionalSpreadAdapter | None = None,
    ) -> None:
        self.config = config or load_config()
        self.paths = paths or resolve_paths(self.config)
        self.paths.raw_dir.mkdir(parents=True, exist_ok=True)
        self.paths.chinabond_raw_dir.mkdir(parents=True, exist_ok=True)
        self.paths.manual_import_dir.mkdir(parents=True, exist_ok=True)
        self.paths.regional_import_dir.mkdir(parents=True, exist_ok=True)
        self.paths.macro_import_dir.mkdir(parents=True, exist_ok=True)
        self.paths.processed_dir.mkdir(parents=True, exist_ok=True)

        self.ifind = ifind_adapter or IFinDAdapter(self.config)
        self.chinabond = chinabond_adapter or ChinaBondAdapter(self.config, self.paths.chinabond_raw_dir)
        self.akshare = akshare_adapter or AkShareAdapter(self.config)
        self.manual = manual_adapter or ManualImportAdapter(self.config, self.paths.manual_import_dir)
        self.macro = macro_adapter or MacroDriverAdapter(self.config, self.ifind, self.paths.macro_import_dir)
        self.regional = regional_adapter or RegionalSpreadAdapter(self.paths.regional_import_dir)

    def load_yield_curves(self) -> pd.DataFrame:
        if self.paths.yield_curves_file.exists():
            return pd.read_parquet(self.paths.yield_curves_file)
        return empty_yield_frame()

    def load_funding_rates(self) -> pd.DataFrame:
        if self.paths.funding_rates_file.exists():
            return pd.read_parquet(self.paths.funding_rates_file)
        return _empty_funding_frame()

    def load_spread_metrics(self) -> pd.DataFrame:
        if self.paths.spread_metrics_file.exists():
            return pd.read_parquet(self.paths.spread_metrics_file)
        return pd.DataFrame()

    def load_revision_log(self) -> pd.DataFrame:
        if self.paths.revision_log_file.exists():
            return pd.read_parquet(self.paths.revision_log_file)
        return _empty_revision_frame()

    def load_wealth_indices(self) -> pd.DataFrame:
        if self.paths.wealth_indices_file.exists():
            return pd.read_parquet(self.paths.wealth_indices_file)
        return pd.DataFrame({
            "date": pd.Series(dtype="object"),
            "index_key": pd.Series(dtype="object"),
            "code": pd.Series(dtype="object"),
            "name": pd.Series(dtype="object"),
            "close": pd.Series(dtype="float64"),
            "source": pd.Series(dtype="object"),
        })

    def load_macro_drivers(self) -> pd.DataFrame:
        if self.paths.macro_drivers_file.exists():
            return pd.read_parquet(self.paths.macro_drivers_file)
        return empty_macro_frame()

    def load_regional_spreads(self) -> pd.DataFrame:
        if self.paths.regional_spreads_file.exists():
            return pd.read_parquet(self.paths.regional_spreads_file)
        return empty_regional_frame()

    def load_city_spreads(self) -> pd.DataFrame:
        if self.paths.city_spreads_file.exists():
            return pd.read_parquet(self.paths.city_spreads_file)
        return pd.DataFrame({
            "date": pd.Series(dtype="object"),
            "province": pd.Series(dtype="object"),
            "city": pd.Series(dtype="object"),
            "method": pd.Series(dtype="object"),
            "edb_code": pd.Series(dtype="object"),
            "spread_bp": pd.Series(dtype="float64"),
            "source": pd.Series(dtype="object"),
        })

    def load_status(self) -> dict[str, Any]:
        if self.paths.status_file.exists():
            try:
                return json.loads(self.paths.status_file.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _compute_per_curve_windows(
        self,
        existing_df: pd.DataFrame,
        curve_keys: list[str],
        *,
        mode: str,
        start_date: str | None,
        end_date: str | None,
    ) -> dict[str, tuple[str, str]]:
        """Compute independent [start, end] fetch window for each curve_key."""
        cfg_start = start_date or str(self.config.get("start_date", "2015-01-01"))
        eff_end = end_date or date.today().isoformat()
        lookback = int(self.config.get("incremental_lookback_days", 5))

        if mode == "full" or existing_df.empty:
            return {ck: (cfg_start, eff_end) for ck in curve_keys}

        curve_max = existing_df.groupby("curve_key")["date"].max().to_dict()
        curve_min = existing_df.groupby("curve_key")["date"].min().to_dict()
        windows: dict[str, tuple[str, str]] = {}

        for ck in curve_keys:
            if ck not in curve_max:
                windows[ck] = (cfg_start, eff_end)
                continue
            # If user lowered start_date (e.g. 2019 -> 2015), backfill earlier history
            if cfg_start < str(curve_min.get(ck, cfg_start)) and mode == "full":
                windows[ck] = (cfg_start, eff_end)
                continue
            back_dt = (pd.to_datetime(curve_max[ck]).date() - timedelta(days=lookback)).isoformat()
            eff_start = max(cfg_start, back_dt)
            if eff_start > eff_end:
                eff_start = eff_end
            windows[ck] = (eff_start, eff_end)
        return windows

    def _fetch_from_adapters(
        self,
        curve_keys: list[str],
        start_date: str,
        end_date: str,
        allowed_tenors: list[str],
        *,
        source: str,
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        errors: dict[str, str] = {}
        frames_priority: list[pd.DataFrame] = []

        if source in ("ifind", "chinabond", "akshare", "manual"):
            adapter = getattr(self, source)
            try:
                df = adapter.fetch(curve_keys, start_date, end_date, allowed_tenors=allowed_tenors)
                if not df.empty:
                    frames_priority.append(df)
            except Exception as exc:
                errors[source] = str(exc)
            return coalesce_yield_frames(frames_priority), errors

        # source == "auto": multi-tier fusion
        ifind_priority = bool(self.config.get("ifind", {}).get("ifind_priority", True))
        ifind_curves = self.ifind.configured_curves(curve_keys) if ifind_priority else []
        if ifind_curves:
            try:
                df_if = self.ifind.fetch(ifind_curves, start_date, end_date, allowed_tenors=allowed_tenors)
                if not df_if.empty:
                    frames_priority.append(df_if)
            except Exception as exc:
                errors["ifind"] = str(exc)

        try:
            df_cb = self.chinabond.fetch(curve_keys, start_date, end_date, allowed_tenors=allowed_tenors)
            if not df_cb.empty:
                frames_priority.append(df_cb)
        except Exception as exc:
            errors["chinabond"] = str(exc)

        merged_so_far = coalesce_yield_frames(frames_priority)
        covered_curves = set(merged_so_far["curve_key"].unique()) if not merged_so_far.empty else set()
        missing_curves = [ck for ck in curve_keys if ck not in covered_curves]

        if missing_curves or merged_so_far.empty:
            fallback_targets = missing_curves or curve_keys
            try:
                df_ak = self.akshare.fetch(fallback_targets, start_date, end_date, allowed_tenors=allowed_tenors)
                if not df_ak.empty:
                    frames_priority.append(df_ak)
            except Exception as exc:
                errors["akshare"] = str(exc)

        combined_auto = coalesce_yield_frames(frames_priority)

        try:
            df_man = self.manual.fetch(curve_keys, start_date, end_date, allowed_tenors=allowed_tenors)
            if not df_man.empty:
                combined_auto = upsert_yield_frames(combined_auto, df_man)
        except Exception as exc:
            errors["manual"] = str(exc)

        return combined_auto, errors

    def _record_revisions(self, existing_df: pd.DataFrame, incoming_df: pd.DataFrame, timestamp: str) -> int:
        """Append any yield revisions (> 1e-6%) on overlapping keys to revision_log.parquet."""
        if existing_df.empty or incoming_df.empty:
            return 0
        merged = pd.merge(
            existing_df[["date", "curve_key", "tenor", "yield_pct", "source"]],
            incoming_df[["date", "curve_key", "tenor", "yield_pct", "source"]],
            on=["date", "curve_key", "tenor"],
            how="inner",
            suffixes=("_old", "_new"),
        )
        if merged.empty:
            return 0
        diff = (merged["yield_pct_new"] - merged["yield_pct_old"]).abs()
        changed = merged[diff >= 1e-6].copy()
        if changed.empty:
            return 0

        rev = pd.DataFrame({
            "revised_at": timestamp,
            "date": changed["date"],
            "curve_key": changed["curve_key"],
            "tenor": changed["tenor"],
            "old_yield_pct": changed["yield_pct_old"],
            "new_yield_pct": changed["yield_pct_new"],
            "diff_bp": (changed["yield_pct_new"] - changed["yield_pct_old"]) * 100.0,
            "old_source": changed["source_old"],
            "new_source": changed["source_new"],
        })
        prev_log = self.load_revision_log()
        combined_log = pd.concat([prev_log, rev], ignore_index=True) if not prev_log.empty else rev
        combined_log = combined_log.tail(5000).reset_index(drop=True)
        self._write_parquet(combined_log, self.paths.revision_log_file)
        return int(len(rev))

    def _update_funding_rates(
        self,
        *,
        mode: str,
        source: str,
        start_date: str | None,
        end_date: str | None,
    ) -> tuple[pd.DataFrame, str | None]:
        existing = self.load_funding_rates()
        funding_cfg = self.config.get("funding_rates", {}) or {}
        rate_keys = list(funding_cfg.keys())
        if not rate_keys or source in ("chinabond", "akshare", "manual"):
            return existing, None

        cfg_start = start_date or str(self.config.get("start_date", "2015-01-01"))
        eff_end = end_date or date.today().isoformat()
        lookback = int(self.config.get("incremental_lookback_days", 5))

        if mode == "full" or existing.empty or not set(rate_keys).issubset(set(existing["rate_key"].unique())):
            f_start = cfg_start
        else:
            min_max = min(existing.groupby("rate_key")["date"].max().to_dict().values())
            back_dt = (pd.to_datetime(min_max).date() - timedelta(days=lookback)).isoformat()
            f_start = min(eff_end, max(cfg_start, back_dt))

        try:
            incoming = self.ifind.fetch_funding_rates(rate_keys, f_start, eff_end)
        except Exception as exc:
            return existing, str(exc)

        if incoming.empty:
            return existing, None

        combined = pd.concat([existing, incoming], ignore_index=True) if not existing.empty else incoming
        combined = (
            combined.drop_duplicates(subset=["date", "rate_key"], keep="last")
            .sort_values(["date", "rate_key"])
            .reset_index(drop=True)
        )
        self._write_parquet(combined, self.paths.funding_rates_file)
        return combined, None

    def _build_quality_report(
        self,
        merged_df: pd.DataFrame,
        funding_df: pd.DataFrame,
        curve_keys: list[str],
        updated_at: str,
    ) -> list[dict[str, Any]]:
        """Build per-curve and per-funding-rate coverage & missingness audit records."""
        curves_cfg = self.config.get("curves", {}) or {}
        funding_cfg = self.config.get("funding_rates", {}) or {}
        stale_thr = int(self.config.get("alerts", {}).get("stale_calendar_days_threshold", 5))
        today = date.today()

        ref_dates = set(merged_df["date"].unique()) if not merged_df.empty else set()
        total_ref = len(ref_dates)
        report: list[dict[str, Any]] = []

        for ck in curve_keys:
            meta = curves_cfg.get(ck, {})
            sub = merged_df[merged_df["curve_key"] == ck]
            if sub.empty:
                report.append({
                    "series_key": ck,
                    "series_name": meta.get("label", ck),
                    "category": "债券收益率曲线",
                    "provider": meta.get("provider", "中债估值中心"),
                    "sources": [],
                    "earliest_date": None,
                    "latest_date": None,
                    "trading_days": 0,
                    "missing_dates_count": total_ref,
                    "missing_rate_pct": 100.0 if total_ref else 0.0,
                    "recent_missing_dates": [],
                    "updated_at": updated_at,
                    "quality_status": "缺失",
                })
                continue

            dates_here = set(sub["date"].unique())
            missing_dates = sorted(ref_dates - dates_here)
            max_dt = str(sub["date"].max())
            gap_days = (today - pd.to_datetime(max_dt).date()).days
            miss_rate = (len(missing_dates) / total_ref * 100.0) if total_ref else 0.0
            status_label = "滞后断更" if gap_days > stale_thr else ("存在缺口" if missing_dates else "正常")

            report.append({
                "series_key": ck,
                "series_name": meta.get("label", ck),
                "category": "债券收益率曲线",
                "provider": meta.get("provider", "中债估值中心"),
                "sources": sorted(sub["source"].unique().tolist()),
                "earliest_date": str(sub["date"].min()),
                "latest_date": max_dt,
                "trading_days": len(dates_here),
                "missing_dates_count": len(missing_dates),
                "missing_rate_pct": round(miss_rate, 3),
                "recent_missing_dates": missing_dates[-10:],
                "updated_at": updated_at,
                "quality_status": status_label,
            })

        for rk, meta in funding_cfg.items():
            sub = funding_df[funding_df["rate_key"] == rk] if not funding_df.empty else pd.DataFrame()
            if sub.empty:
                report.append({
                    "series_key": rk,
                    "series_name": meta.get("label", rk),
                    "category": "资金面利率",
                    "provider": meta.get("provider", "全国银行间同业拆借中心"),
                    "sources": [],
                    "earliest_date": None,
                    "latest_date": None,
                    "trading_days": 0,
                    "missing_dates_count": total_ref,
                    "missing_rate_pct": 100.0 if total_ref else 0.0,
                    "recent_missing_dates": [],
                    "updated_at": updated_at,
                    "quality_status": "未接入",
                })
                continue

            dates_here = set(sub["date"].unique())
            missing_dates = sorted(ref_dates - dates_here)
            max_dt = str(sub["date"].max())
            gap_days = (today - pd.to_datetime(max_dt).date()).days
            miss_rate = (len(missing_dates) / total_ref * 100.0) if total_ref else 0.0
            status_label = "滞后断更" if gap_days > stale_thr else ("存在缺口" if missing_dates else "正常")

            report.append({
                "series_key": rk,
                "series_name": meta.get("label", rk),
                "category": "资金面利率",
                "provider": meta.get("provider", "全国银行间同业拆借中心"),
                "sources": sorted(sub["source"].unique().tolist()),
                "earliest_date": str(sub["date"].min()),
                "latest_date": max_dt,
                "trading_days": len(dates_here),
                "missing_dates_count": len(missing_dates),
                "missing_rate_pct": round(miss_rate, 3),
                "recent_missing_dates": missing_dates[-10:],
                "updated_at": updated_at,
                "quality_status": status_label,
            })

        return report

    def _update_wealth_indices(
        self,
        *,
        mode: str,
        source: str,
        start_date: str | None,
        end_date: str | None,
    ) -> tuple[pd.DataFrame, str | None]:
        existing = self.load_wealth_indices()
        wealth_cfg = self.config.get("wealth_indices", {}) or {}
        index_keys = list(wealth_cfg.keys())
        if not index_keys or source in ("chinabond", "akshare", "manual"):
            return existing, None

        cfg_start = start_date or str(self.config.get("start_date", "2015-01-01"))
        eff_end = end_date or date.today().isoformat()
        lookback = int(self.config.get("incremental_lookback_days", 5))

        if mode == "full" or existing.empty or not set(index_keys).issubset(set(existing["index_key"].unique())):
            w_start = cfg_start
        else:
            min_max = min(existing.groupby("index_key")["date"].max().to_dict().values())
            back_dt = (pd.to_datetime(min_max).date() - timedelta(days=lookback)).isoformat()
            w_start = min(eff_end, max(cfg_start, back_dt))

        try:
            incoming = self.ifind.fetch_wealth_indices(index_keys, w_start, eff_end)
        except Exception as exc:
            return existing, str(exc)

        if incoming.empty:
            return existing, None

        combined = pd.concat([existing, incoming], ignore_index=True) if not existing.empty else incoming
        combined = (
            combined.drop_duplicates(subset=["date", "index_key"], keep="last")
            .sort_values(["date", "index_key"])
            .reset_index(drop=True)
        )
        self._write_parquet(combined, self.paths.wealth_indices_file)
        return combined, None

    def _update_macro_drivers(
        self,
        *,
        mode: str,
        source: str,
        start_date: str | None,
        end_date: str | None,
    ) -> tuple[pd.DataFrame, list[str]]:
        existing = self.load_macro_drivers()
        macro_cfg = self.config.get("macro_indicators", {}) or {}
        if not macro_cfg:
            return existing, []
        if source in ("chinabond",):
            return existing, []

        cfg_start = start_date or str(self.config.get("start_date", "2015-01-01"))
        eff_end = end_date or date.today().isoformat()

        if source == "manual":
            incoming = self.macro.load_manual_macro()
            notes: list[str] = []
        else:
            m_start = cfg_start if mode == "full" or existing.empty else max(cfg_start, (date.today() - timedelta(days=180)).isoformat())
            incoming, notes = self.macro.fetch_all(m_start, eff_end)

        if incoming.empty:
            return existing, notes

        combined = pd.concat([existing, incoming], ignore_index=True) if not existing.empty else incoming
        combined = (
            combined.drop_duplicates(subset=["month", "indicator_key"], keep="last")
            .sort_values(["month", "indicator_key"])
            .reset_index(drop=True)
        )
        self._write_parquet(combined, self.paths.macro_drivers_file)
        return combined, notes

    def _update_regional_spreads(
        self,
        *,
        mode: str = "incremental",
        source: str = "auto",
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> tuple[pd.DataFrame, list[str]]:
        notes: list[str] = []
        existing = self.load_regional_spreads()
        ex_ifind = (
            existing[existing["source"] == "ifind_edb"].copy()
            if not existing.empty and "source" in existing.columns
            else empty_regional_frame()
        )

        reg_edb_cfg = (self.config.get("regional", {}) or {}).get("ifind_regional_edb", {}) or {}
        if source in ("auto", "ifind") and reg_edb_cfg and self.ifind.enabled:
            cfg_start = start_date or str(self.config.get("start_date", "2015-01-01"))
            eff_end = end_date or date.today().isoformat()
            lookback = int(self.config.get("incremental_lookback_days", 5))

            if mode == "full" or ex_ifind.empty:
                r_start = cfg_start
            else:
                max_dt = str(ex_ifind["date"].max())
                back_dt = (pd.to_datetime(max_dt).date() - timedelta(days=lookback)).isoformat()
                r_start = min(eff_end, max(cfg_start, back_dt))

            try:
                incoming_ifind = self.ifind.fetch_regional_edb(None, r_start, eff_end)
                if not incoming_ifind.empty:
                    ex_ifind = (
                        pd.concat([ex_ifind, incoming_ifind], ignore_index=True)
                        if not ex_ifind.empty
                        else incoming_ifind
                    )
                    ex_ifind = ex_ifind.drop_duplicates(
                        subset=["date", "province", "rating", "tenor"], keep="last"
                    )
            except Exception as exc:
                notes.append(f"iFinD区域利差抓取失败: {exc}")

        manual_df, man_notes = self.regional.load_all()
        notes.extend(man_notes)

        parts = [p for p in (ex_ifind, manual_df) if p is not None and not p.empty]
        if parts:
            combined = (
                pd.concat(parts, ignore_index=True)
                .drop_duplicates(subset=["date", "province", "rating", "tenor"], keep="last")
                .sort_values(["date", "rating", "tenor", "province"])
                .reset_index(drop=True)
            )
        else:
            combined = empty_regional_frame()

        if not combined.empty or self.paths.regional_spreads_file.exists():
            self._write_parquet(combined, self.paths.regional_spreads_file)
        return combined, notes

    def _update_city_spreads(
        self,
        *,
        mode: str = "incremental",
        source: str = "auto",
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> tuple[pd.DataFrame, str | None]:
        existing = self.load_city_spreads()
        ranges_cfg = (self.config.get("regional", {}) or {}).get("ifind_city_edb_ranges", {}) or {}
        if not ranges_cfg or source in ("chinabond", "akshare", "manual") or not self.ifind.enabled:
            return existing, None

        cfg_start = start_date or str(self.config.get("start_date", "2015-01-01"))
        eff_end = end_date or date.today().isoformat()
        lookback = int(self.config.get("incremental_lookback_days", 5))

        active_codes: dict[str, list[str]] | None = None
        if mode == "full" or existing.empty:
            c_start = cfg_start
        else:
            max_dt = str(existing["date"].max())
            back_dt = (pd.to_datetime(max_dt).date() - timedelta(days=lookback)).isoformat()
            c_start = min(eff_end, max(cfg_start, back_dt))
            if "edb_code" in existing.columns and "method" in existing.columns:
                active_codes = {
                    str(m): sorted(grp["edb_code"].dropna().astype(str).unique().tolist())
                    for m, grp in existing.groupby("method")
                }

        try:
            incoming = self.ifind.fetch_city_credit_spreads(
                None,
                c_start,
                eff_end,
                active_codes_by_method=active_codes,
            )
        except Exception as exc:
            return existing, str(exc)

        if incoming.empty:
            return existing, None

        combined = pd.concat([existing, incoming], ignore_index=True) if not existing.empty else incoming
        combined = (
            combined.drop_duplicates(subset=["date", "province", "city", "method"], keep="last")
            .sort_values(["date", "method", "province", "city"])
            .reset_index(drop=True)
        )
        self._write_parquet(combined, self.paths.city_spreads_file)
        return combined, None

    def _build_v2_coverage(
        self,
        wealth_df: pd.DataFrame,
        macro_df: pd.DataFrame,
        regional_df: pd.DataFrame,
        updated_at: str,
        city_df: pd.DataFrame | None = None,
    ) -> dict[str, Any]:
        wealth_cfg = self.config.get("wealth_indices", {}) or {}
        macro_cfg = self.config.get("macro_indicators", {}) or {}

        wealth_rows = []
        for ik, meta in wealth_cfg.items():
            sub = wealth_df[wealth_df["index_key"] == ik] if not wealth_df.empty else pd.DataFrame()
            wealth_rows.append({
                "key": ik,
                "name": meta.get("name", ik),
                "code": meta.get("code", ""),
                "rows": int(len(sub)),
                "earliest_date": str(sub["date"].min()) if not sub.empty else None,
                "latest_date": str(sub["date"].max()) if not sub.empty else None,
                "status": "正常" if not sub.empty else "未接入",
                "updated_at": updated_at,
            })

        macro_rows = []
        for mk, meta in macro_cfg.items():
            sub = macro_df[macro_df["indicator_key"] == mk] if not macro_df.empty else pd.DataFrame()
            if not sub.empty:
                st = "正常"
            elif meta.get("source") == "placeholder":
                st = "V2.0-B待接"
            else:
                st = "未接入"
            macro_rows.append({
                "key": mk,
                "name": meta.get("name", mk),
                "category": meta.get("category", ""),
                "unit": meta.get("unit", ""),
                "source_type": meta.get("source", ""),
                "rows": int(len(sub)),
                "earliest_month": str(sub["month"].min()) if not sub.empty else None,
                "latest_month": str(sub["month"].max()) if not sub.empty else None,
                "status": st,
                "updated_at": updated_at,
            })

        reg_provinces = (
            int(regional_df[regional_df["province"] != "全国"]["province"].nunique())
            if not regional_df.empty
            else 0
        )
        return {
            "wealth_indices": wealth_rows,
            "macro_indicators": macro_rows,
            "regional": {
                "has_data": not regional_df.empty,
                "rows": int(len(regional_df)),
                "provinces_covered": reg_provinces,
                "earliest_date": str(regional_df["date"].min()) if not regional_df.empty else None,
                "latest_date": str(regional_df["date"].max()) if not regional_df.empty else None,
                "import_dir": str(self.paths.regional_import_dir),
            },
            "city": {
                "has_data": city_df is not None and not city_df.empty,
                "rows": int(len(city_df)) if city_df is not None else 0,
                "cities_covered": int(city_df[["province", "city"]].drop_duplicates().shape[0]) if city_df is not None and not city_df.empty else 0,
                "provinces_covered": int(city_df["province"].nunique()) if city_df is not None and not city_df.empty else 0,
                "earliest_date": str(city_df["date"].min()) if city_df is not None and not city_df.empty else None,
                "latest_date": str(city_df["date"].max()) if city_df is not None and not city_df.empty else None,
            },
        }

    def update(
        self,
        *,
        mode: str = "incremental",
        source: str = "auto",
        start_date: str | None = None,
        end_date: str | None = None,
        run_ifind_crosscheck: bool = True,
    ) -> dict[str, Any]:
        """Run per-curve incremental/full update, update funding rates, recalculate metrics & alerts."""
        curve_keys = get_curve_keys(self.config)
        allowed_tenors = list(self.config.get("storage_tenors", ["1Y", "3Y", "5Y"]))
        existing_df = self.load_yield_curves()
        now_ts = datetime.now().isoformat(timespec="seconds")

        per_curve_windows = self._compute_per_curve_windows(
            existing_df,
            curve_keys,
            mode=mode,
            start_date=start_date,
            end_date=end_date,
        )

        grouped_windows: dict[tuple[str, str], list[str]] = defaultdict(list)
        for ck, win in per_curve_windows.items():
            grouped_windows[win].append(ck)

        incoming_parts: list[pd.DataFrame] = []
        adapter_errors: dict[str, str] = {}
        for (w_start, w_end), sub_curves in grouped_windows.items():
            part, errs = self._fetch_from_adapters(
                sub_curves,
                w_start,
                w_end,
                allowed_tenors,
                source=source,
            )
            if not part.empty:
                incoming_parts.append(part)
            adapter_errors.update(errs)

        incoming_df = (
            upsert_yield_frames(empty_yield_frame(), pd.concat(incoming_parts, ignore_index=True))
            if incoming_parts
            else empty_yield_frame()
        )
        revisions_count = self._record_revisions(existing_df, incoming_df, now_ts)
        merged_df = upsert_yield_frames(existing_df, incoming_df)
        if merged_df.empty:
            raise RuntimeError(f"未能获取到任何有效收益率数据，适配器错误: {adapter_errors}")

        funding_df, funding_err = self._update_funding_rates(
            mode=mode,
            source=source,
            start_date=start_date,
            end_date=end_date,
        )
        if funding_err:
            adapter_errors["ifind_funding"] = funding_err

        wealth_df, wealth_err = self._update_wealth_indices(
            mode=mode,
            source=source,
            start_date=start_date,
            end_date=end_date,
        )
        if wealth_err:
            adapter_errors["ifind_wealth"] = wealth_err

        macro_df, macro_notes = self._update_macro_drivers(
            mode=mode,
            source=source,
            start_date=start_date,
            end_date=end_date,
        )
        if macro_notes:
            adapter_errors["macro_notes"] = "; ".join(macro_notes)

        regional_df, regional_notes = self._update_regional_spreads(
            mode=mode,
            source=source,
            start_date=start_date,
            end_date=end_date,
        )
        if regional_notes:
            adapter_errors["regional_notes"] = "; ".join(regional_notes)

        city_df, city_err = self._update_city_spreads(
            mode=mode,
            source=source,
            start_date=start_date,
            end_date=end_date,
        )
        if city_err:
            adapter_errors["ifind_city"] = city_err

        cross_check: dict[str, Any] = {"status": "skipped"}
        if run_ifind_crosscheck and source in ("auto", "chinabond"):
            try:
                latest_year = str(merged_df["date"].max())[:4]
                cb_cgb_cache = self.paths.chinabond_raw_dir / f"CGB_{latest_year}.parquet"
                if cb_cgb_cache.exists():
                    ref_df = pd.read_parquet(cb_cgb_cache)
                else:
                    cb_only = merged_df[(merged_df["source"] == "chinabond") & (merged_df["curve_key"] == "CGB")]
                    ref_df = cb_only if not cb_only.empty else merged_df
                cross_check = self.ifind.cross_check_against(ref_df, curve_key="CGB")
            except Exception as exc:
                cross_check = {"status": "error", "error": str(exc)}

        metrics_df = compute_all_spreads(merged_df, self.config, funding_df=funding_df)
        quality_report = self._build_quality_report(merged_df, funding_df, curve_keys, now_ts)
        v2_coverage = self._build_v2_coverage(wealth_df, macro_df, regional_df, now_ts, city_df=city_df)
        alerts_cfg = self.config.get("alerts", {}) or {}
        regime_cfg = self.config.get("percentile_regimes", {}) or {}
        funding_percentiles = compute_funding_percentiles(
            funding_df,
            full_cycle_start=str(regime_cfg.get("full_cycle_start", "2015-01-01")),
            min_coverage_ratio=float(alerts_cfg.get("percentile_min_coverage_ratio", 0.6)),
        )
        yield_anomalies = detect_yield_anomalies(
            merged_df,
            daily_jump_bp=float(alerts_cfg.get("anomaly_daily_jump_bp", 50.0)),
            inversion_bp=float(alerts_cfg.get("anomaly_rating_inversion_bp", 10.0)),
        )

        curve_sources = (
            merged_df.sort_values("date")
            .groupby("curve_key")["source"]
            .last()
            .to_dict()
        )
        curve_date_ranges = {
            ck: {
                "min_date": str(sub["date"].min()),
                "max_date": str(sub["date"].max()),
                "rows": int(len(sub)),
                "latest_source": curve_sources.get(ck, ""),
            }
            for ck, sub in merged_df.groupby("curve_key")
        }

        min_win_start = min(w[0] for w in per_curve_windows.values())
        max_win_end = max(w[1] for w in per_curve_windows.values())

        status: dict[str, Any] = {
            "calc_version": str(self.config.get("calc_version", "2.1.0")),
            "updated_at": now_ts,
            "mode": mode,
            "requested_source": source,
            "fetch_window": {"start_date": min_win_start, "end_date": max_win_end},
            "per_curve_windows": {ck: {"start_date": w[0], "end_date": w[1]} for ck, w in per_curve_windows.items()},
            "latest_trade_date": str(merged_df["date"].max()),
            "earliest_trade_date": str(merged_df["date"].min()),
            "total_yield_rows": int(len(merged_df)),
            "total_funding_rows": int(len(funding_df)),
            "total_metric_rows": int(len(metrics_df)),
            "total_wealth_rows": int(len(wealth_df)),
            "total_macro_rows": int(len(macro_df)),
            "total_regional_rows": int(len(regional_df)),
            "total_city_rows": int(len(city_df)),
            "incoming_rows": int(len(incoming_df)),
            "revisions_recorded": revisions_count,
            "active_sources": sorted(
                set(merged_df["source"].unique().tolist())
                | (set(funding_df["source"].unique().tolist()) if not funding_df.empty else set())
                | (set(wealth_df["source"].unique().tolist()) if not wealth_df.empty else set())
                | (set(macro_df["source"].unique().tolist()) if not macro_df.empty else set())
            ),
            "curve_coverage": curve_date_ranges,
            "curve_quality_report": quality_report,
            "v2_coverage": v2_coverage,
            "funding_percentiles": funding_percentiles,
            "yield_anomalies": yield_anomalies,
            "ifind_cross_check": cross_check,
            "adapter_errors": adapter_errors,
        }

        alerts = evaluate_alerts(metrics_df, self.config, funding_df=funding_df, status=status)
        status["alerts"] = [a.to_dict() for a in alerts]

        self._write_parquet(merged_df, self.paths.yield_curves_file)
        self._write_parquet(metrics_df, self.paths.spread_metrics_file)
        self.paths.status_file.write_text(
            json.dumps(status, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return status

    @staticmethod
    def _write_parquet(df: pd.DataFrame, target: Path) -> None:
        tmp = target.with_suffix(".parquet.tmp")
        df.to_parquet(tmp, index=False)
        tmp.replace(target)

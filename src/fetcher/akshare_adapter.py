"""AkShare fallback adapter with <365d chunking for ChinaBond yield curves."""

from __future__ import annotations

from datetime import date, timedelta
import random
import time
from typing import Any, Iterable, Sequence

import pandas as pd

from .base import BaseYieldAdapter, empty_yield_frame, normalize_tenor, standardize_yield_frame


def iter_date_chunks(start_date: str, end_date: str, max_days: int = 300) -> list[tuple[str, str]]:
    """Split [start_date, end_date] into inclusive chunks each spanning <= max_days."""
    if max_days < 1:
        raise ValueError("max_days must be >= 1")
    cur = date.fromisoformat(pd.to_datetime(start_date).strftime("%Y-%m-%d"))
    end = date.fromisoformat(pd.to_datetime(end_date).strftime("%Y-%m-%d"))
    if cur > end:
        return []

    chunks: list[tuple[str, str]] = []
    step = timedelta(days=max_days - 1)
    while cur <= end:
        chunk_end = min(end, cur + step)
        chunks.append((cur.isoformat(), chunk_end.isoformat()))
        cur = chunk_end + timedelta(days=1)
    return chunks


class AkShareAdapter(BaseYieldAdapter):
    """Tier-2 fallback adapter wrapping ak.bond_china_yield & bond_china_close_return."""

    name = "akshare"

    def __init__(self, config: dict[str, Any], ak_module: Any | None = None) -> None:
        self.config = config
        self._ak = ak_module
        net_cfg = config.get("network", {})
        delay = net_cfg.get("request_delay_range", [0.8, 1.8])
        self.delay_min = float(delay[0])
        self.delay_max = float(delay[1])
        self.max_retries = int(net_cfg.get("max_retries", 3))
        self.backoff_base = float(net_cfg.get("backoff_base", 1.5))

    def _get_ak(self) -> Any:
        if self._ak is not None:
            return self._ak
        import akshare as ak

        self._ak = ak
        return ak

    def _sleep_polite(self) -> None:
        if self.delay_max > 0:
            time.sleep(random.uniform(self.delay_min, self.delay_max))

    def _call_retry(self, fn: Any, *args: Any, **kwargs: Any) -> pd.DataFrame:
        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                res = fn(*args, **kwargs)
                return res if isinstance(res, pd.DataFrame) else pd.DataFrame()
            except Exception as exc:
                last_err = exc
                if attempt + 1 < self.max_retries:
                    time.sleep(self.backoff_base ** attempt)
        raise RuntimeError(f"AkShare call failed: {last_err}") from last_err

    def _fetch_cgb_via_yield(
        self,
        ak: Any,
        start_date: str,
        end_date: str,
        allowed_tenors: Iterable[str] | None,
    ) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        for s_dt, e_dt in iter_date_chunks(start_date, end_date, max_days=300):
            self._sleep_polite()
            df = self._call_retry(
                ak.bond_china_yield,
                start_date=s_dt.replace("-", ""),
                end_date=e_dt.replace("-", ""),
            )
            if df.empty or "曲线名称" not in df.columns or "日期" not in df.columns:
                continue
            cgb = df[df["曲线名称"].astype(str).str.contains("国债", na=False)].copy()
            if cgb.empty:
                continue
            tenor_cols = [c for c in cgb.columns if c not in ("曲线名称", "日期") and normalize_tenor(c)]
            if not tenor_cols:
                continue
            melted = cgb.melt(id_vars=["日期"], value_vars=tenor_cols, var_name="tenor", value_name="yield_pct")
            melted["date"] = melted["日期"]
            melted["curve_key"] = "CGB"
            melted["source"] = self.name
            frames.append(melted[["date", "curve_key", "tenor", "yield_pct", "source"]])
        if not frames:
            return empty_yield_frame()
        return standardize_yield_frame(pd.concat(frames, ignore_index=True), allowed_tenors=allowed_tenors)

    def _fetch_close_return_curve(
        self,
        ak: Any,
        curve_key: str,
        symbol: str,
        start_date: str,
        end_date: str,
        allowed_tenors: Iterable[str] | None,
    ) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        for s_dt, e_dt in iter_date_chunks(start_date, end_date, max_days=28):
            self._sleep_polite()
            try:
                df = self._call_retry(
                    ak.bond_china_close_return,
                    symbol=symbol,
                    period="1",
                    start_date=s_dt.replace("-", ""),
                    end_date=e_dt.replace("-", ""),
                )
            except Exception:
                continue
            if df.empty or "日期" not in df.columns or "期限" not in df.columns or "到期收益率" not in df.columns:
                continue
            sub = pd.DataFrame({
                "date": df["日期"],
                "curve_key": curve_key,
                "tenor": df["期限"],
                "yield_pct": df["到期收益率"],
                "source": self.name,
            })
            frames.append(sub)
        if not frames:
            return empty_yield_frame()
        return standardize_yield_frame(pd.concat(frames, ignore_index=True), allowed_tenors=allowed_tenors)

    def fetch(
        self,
        curve_keys: Sequence[str],
        start_date: str,
        end_date: str,
        allowed_tenors: Iterable[str] | None = None,
    ) -> pd.DataFrame:
        ak = self._get_ak()
        curves_cfg = self.config.get("curves", {})
        frames: list[pd.DataFrame] = []

        for curve_key in curve_keys:
            if curve_key == "CGB":
                try:
                    cgb_df = self._fetch_cgb_via_yield(ak, start_date, end_date, allowed_tenors)
                    if not cgb_df.empty:
                        frames.append(cgb_df)
                        continue
                except Exception:
                    pass

            symbol = curves_cfg.get(curve_key, {}).get("akshare_close_symbol")
            if symbol:
                cr_df = self._fetch_close_return_curve(ak, curve_key, symbol, start_date, end_date, allowed_tenors)
                if not cr_df.empty:
                    frames.append(cr_df)

        if not frames:
            return empty_yield_frame()
        return standardize_yield_frame(pd.concat(frames, ignore_index=True), allowed_tenors=allowed_tenors)

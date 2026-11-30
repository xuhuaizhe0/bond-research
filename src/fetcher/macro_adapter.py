"""Macro supply, liquidity, and fiscal driver adapter (iFinD EDB + AkShare + manual CSV)."""

from __future__ import annotations

import calendar
from pathlib import Path
import re
from typing import Any

import pandas as pd

from .ifind_adapter import IFinDAdapter

MACRO_COLUMNS = ["date", "month", "indicator_key", "name", "unit", "category", "value", "source"]


def empty_macro_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.Series(dtype="object"),
        "month": pd.Series(dtype="object"),
        "indicator_key": pd.Series(dtype="object"),
        "name": pd.Series(dtype="object"),
        "unit": pd.Series(dtype="object"),
        "category": pd.Series(dtype="object"),
        "value": pd.Series(dtype="float64"),
        "source": pd.Series(dtype="object"),
    })


def _month_end_date(year: int, month: int) -> str:
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-{last_day:02d}"


def _parse_cn_month(text: Any) -> tuple[str, str] | tuple[None, None]:
    raw = str(text or "").strip()
    m = re.search(r"(20\d{2})\D{0,3}(1[0-2]|0?[1-9])", raw)
    if not m:
        return None, None
    year = int(m.group(1))
    month = int(m.group(2))
    return f"{year:04d}-{month:02d}", _month_end_date(year, month)


class MacroDriverAdapter:
    """Collect monthly macro indicators from iFinD EDB, AkShare, and manual overrides."""

    def __init__(self, config: dict[str, Any], ifind_adapter: IFinDAdapter | None = None, manual_dir: Path | None = None) -> None:
        self.config = config
        self.macro_cfg: dict[str, dict[str, Any]] = config.get("macro_indicators", {}) or {}
        self.ifind = ifind_adapter
        self.manual_dir = Path(manual_dir) if manual_dir else Path("data/manual_import/macro")

    def fetch_akshare_macro(self, start_date: str, end_date: str) -> tuple[pd.DataFrame, list[str]]:
        """Fetch fiscal revenue YoY (macro_china_czsr) and TSF corporate bond net supply (macro_china_shrzgm)."""
        notes: list[str] = []
        frames: list[pd.DataFrame] = []
        try:
            import akshare as ak
        except ImportError:
            return empty_macro_frame(), ["akshare未安装，跳过AkShare宏观抓取"]

        start_ym = start_date[:7]
        end_ym = end_date[:7]

        # 1. 全国一般公共预算收入累计同比
        if "FISCAL_REV_YOY" in self.macro_cfg:
            meta = self.macro_cfg["FISCAL_REV_YOY"]
            try:
                raw_czsr = ak.macro_china_czsr()
                if raw_czsr is not None and not raw_czsr.empty and "月份" in raw_czsr.columns:
                    val_col = "累计-同比增长" if "累计-同比增长" in raw_czsr.columns else "当月-同比增长"
                    rows = []
                    for _, rec in raw_czsr.iterrows():
                        ym, dt_str = _parse_cn_month(rec.get("月份"))
                        val = pd.to_numeric(rec.get(val_col), errors="coerce")
                        if ym and dt_str and pd.notna(val) and start_ym <= ym <= end_ym:
                            rows.append({
                                "date": dt_str,
                                "month": ym,
                                "indicator_key": "FISCAL_REV_YOY",
                                "name": str(meta.get("name", "全国公共财政收入累计同比")),
                                "unit": str(meta.get("unit", "%")),
                                "category": str(meta.get("category", "地方财政")),
                                "value": float(val),
                                "source": "akshare_czsr",
                            })
                    if rows:
                        frames.append(pd.DataFrame(rows))
            except Exception as exc:
                notes.append(f"macro_china_czsr抓取失败: {exc}")

        # 2. 社融增量-企业债券净融资
        if "TSF_CORP_BOND" in self.macro_cfg:
            meta = self.macro_cfg["TSF_CORP_BOND"]
            try:
                raw_tsf = ak.macro_china_shrzgm()
                if raw_tsf is not None and not raw_tsf.empty and "月份" in raw_tsf.columns:
                    bond_col = next((c for c in raw_tsf.columns if "企业债券" in str(c)), None)
                    if bond_col:
                        rows = []
                        for _, rec in raw_tsf.iterrows():
                            ym, dt_str = _parse_cn_month(rec.get("月份"))
                            val = pd.to_numeric(rec.get(bond_col), errors="coerce")
                            if ym and dt_str and pd.notna(val) and start_ym <= ym <= end_ym:
                                rows.append({
                                    "date": dt_str,
                                    "month": ym,
                                    "indicator_key": "TSF_CORP_BOND",
                                    "name": str(meta.get("name", "社融企业债券净融资(月度)")),
                                    "unit": str(meta.get("unit", "亿元")),
                                    "category": str(meta.get("category", "信用供给")),
                                    "value": float(val),
                                    "source": "akshare_shrzgm",
                                })
                        if rows:
                            frames.append(pd.DataFrame(rows))
            except Exception as exc:
                notes.append(f"macro_china_shrzgm抓取失败: {exc}")

        if not frames:
            return empty_macro_frame(), notes
        return pd.concat(frames, ignore_index=True)[MACRO_COLUMNS], notes

    def load_manual_macro(self) -> pd.DataFrame:
        """Load any user-supplied CSV/Excel files in data/manual_import/macro/."""
        if not self.manual_dir.exists():
            return empty_macro_frame()

        frames: list[pd.DataFrame] = []
        for path in sorted(self.manual_dir.iterdir()):
            if not path.is_file() or path.name.endswith(".example"):
                continue
            ext = path.suffix.lower()
            if ext not in (".csv", ".xlsx", ".xls"):
                continue
            try:
                df = pd.read_csv(path, encoding="utf-8-sig") if ext == ".csv" else pd.read_excel(path)
            except Exception:
                continue
            if df.empty:
                continue
            df = self._normalize_manual_frame(df)
            if not df.empty:
                frames.append(df)

        if not frames:
            return empty_macro_frame()
        return pd.concat(frames, ignore_index=True)[MACRO_COLUMNS]

    def _normalize_manual_frame(self, raw_df: pd.DataFrame) -> pd.DataFrame:
        df = raw_df.copy()
        df.columns = [str(c).strip() for c in df.columns]
        date_col = next((c for c in ("date", "日期", "month", "月份") if c in df.columns), None)
        key_col = next((c for c in ("indicator_key", "指标代码", "指标") if c in df.columns), None)
        val_col = next((c for c in ("value", "数值", "值") if c in df.columns), None)
        if not (date_col and key_col and val_col):
            return empty_macro_frame()

        rows = []
        for _, rec in df.iterrows():
            ym, dt_str = _parse_cn_month(rec.get(date_col))
            if not ym:
                dt_parsed = pd.to_datetime(rec.get(date_col), errors="coerce")
                if pd.notna(dt_parsed):
                    ym = dt_parsed.strftime("%Y-%m")
                    dt_str = dt_parsed.strftime("%Y-%m-%d")
            key = str(rec.get(key_col) or "").strip()
            val = pd.to_numeric(rec.get(val_col), errors="coerce")
            if ym and dt_str and key and pd.notna(val):
                meta = self.macro_cfg.get(key, {})
                rows.append({
                    "date": dt_str,
                    "month": ym,
                    "indicator_key": key,
                    "name": str(rec.get("name") or meta.get("name") or key),
                    "unit": str(rec.get("unit") or meta.get("unit") or ""),
                    "category": str(rec.get("category") or meta.get("category") or "手工补充"),
                    "value": float(val),
                    "source": "manual_import",
                })
        return pd.DataFrame(rows, columns=MACRO_COLUMNS) if rows else empty_macro_frame()

    def fetch_all(self, start_date: str, end_date: str) -> tuple[pd.DataFrame, list[str]]:
        """Fetch and merge iFinD EDB, AkShare, and manual macro series."""
        notes: list[str] = []
        parts: list[pd.DataFrame] = []

        if self.ifind and self.ifind.enabled:
            try:
                ifind_df = self.ifind.fetch_macro_edb(None, start_date, end_date)
                if not ifind_df.empty:
                    parts.append(ifind_df[MACRO_COLUMNS])
            except Exception as exc:
                notes.append(f"iFinD宏观指标抓取失败: {exc}")

        ak_df, ak_notes = self.fetch_akshare_macro(start_date, end_date)
        notes.extend(ak_notes)
        if not ak_df.empty:
            parts.append(ak_df[MACRO_COLUMNS])

        manual_df = self.load_manual_macro()
        if not manual_df.empty:
            parts.append(manual_df[MACRO_COLUMNS])

        if not parts:
            return empty_macro_frame(), notes

        merged = (
            pd.concat(parts, ignore_index=True)
            .dropna(subset=["month", "indicator_key", "value"])
            .drop_duplicates(subset=["month", "indicator_key"], keep="last")
            .sort_values(["month", "indicator_key"])
            .reset_index(drop=True)
        )
        return merged[MACRO_COLUMNS], notes

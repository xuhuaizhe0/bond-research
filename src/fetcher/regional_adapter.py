"""31-province regional credit spread importer and normalizer (V2.0-A)."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

import pandas as pd

REGIONAL_COLUMNS = ["date", "province", "rating", "tenor", "spread_bp", "yield_pct", "source"]

PROVINCES_31 = [
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
    "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
    "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
    "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆",
]

PROVINCE_ALIASES = {
    "北京市": "北京",
    "天津市": "天津",
    "上海市": "上海",
    "重庆市": "重庆",
    "内蒙古自治区": "内蒙古",
    "广西壮族自治区": "广西",
    "西藏自治区": "西藏",
    "宁夏回族自治区": "宁夏",
    "新疆维吾尔自治区": "新疆",
    "黑龙江省": "黑龙江",
}


def empty_regional_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.Series(dtype="object"),
        "province": pd.Series(dtype="object"),
        "rating": pd.Series(dtype="object"),
        "tenor": pd.Series(dtype="object"),
        "spread_bp": pd.Series(dtype="float64"),
        "yield_pct": pd.Series(dtype="float64"),
        "source": pd.Series(dtype="object"),
    })


def normalize_province(raw_name: Any) -> str:
    """Normalize full Chinese province strings ('贵州省', '上海市', etc.) to 31 short names."""
    text = str(raw_name or "").strip()
    if not text:
        return ""
    if text in PROVINCE_ALIASES:
        return PROVINCE_ALIASES[text]
    if text in PROVINCES_31:
        return text
    cleaned = re.sub(r"(省|市|维吾尔自治区|回族自治区|壮族自治区|自治区|特别行政区)$", "", text).strip()
    if cleaned in PROVINCES_31:
        return cleaned
    for prov in PROVINCES_31:
        if prov in text:
            return prov
    return ""


def _normalize_rating(raw_rating: Any) -> str:
    text = str(raw_rating or "").strip().upper().replace("（", "(").replace("）", ")")
    if text in ("AAA", "AA+", "AA", "AA(2)", "AA-"):
        return text
    return text


def _normalize_tenor(raw_tenor: Any) -> str:
    text = str(raw_tenor or "").strip().upper()
    m = re.search(r"(\d+)", text)
    if not m:
        return ""
    return f"{int(m.group(1))}Y"


class RegionalSpreadAdapter:
    """Read user-supplied CSV/Excel regional LGFV spread files from data/manual_import/regional/."""

    def __init__(self, import_dir: Path | None = None) -> None:
        self.import_dir = Path(import_dir) if import_dir else Path("data/manual_import/regional")

    def list_import_files(self) -> list[Path]:
        if not self.import_dir.exists():
            return []
        files: list[Path] = []
        for path in sorted(self.import_dir.iterdir()):
            if not path.is_file() or path.name.endswith(".example"):
                continue
            if path.suffix.lower() in (".csv", ".xlsx", ".xls"):
                files.append(path)
        return files

    def load_all(self) -> tuple[pd.DataFrame, list[str]]:
        """Load and validate all imported regional files; never returns fabricated rows."""
        files = self.list_import_files()
        if not files:
            return empty_regional_frame(), []

        frames: list[pd.DataFrame] = []
        notes: list[str] = []
        for path in files:
            try:
                raw_df = pd.read_csv(path, encoding="utf-8-sig") if path.suffix.lower() == ".csv" else pd.read_excel(path)
                parsed = self._parse_table(raw_df, source_name=path.name)
                if not parsed.empty:
                    frames.append(parsed)
                else:
                    notes.append(f"区域文件 {path.name} 未解析出有效记录")
            except Exception as exc:
                notes.append(f"区域文件 {path.name} 读取失败: {exc}")

        if not frames:
            return empty_regional_frame(), notes

        merged = (
            pd.concat(frames, ignore_index=True)
            .drop_duplicates(subset=["date", "province", "rating", "tenor"], keep="last")
            .sort_values(["date", "rating", "tenor", "province"])
            .reset_index(drop=True)
        )
        return merged[REGIONAL_COLUMNS], notes

    def _parse_table(self, raw_df: pd.DataFrame, source_name: str) -> pd.DataFrame:
        if raw_df is None or raw_df.empty:
            return empty_regional_frame()
        df = raw_df.copy()
        df.columns = [str(c).strip() for c in df.columns]

        date_col = next((c for c in ("date", "日期", "月末日期") if c in df.columns), None)
        prov_col = next((c for c in ("province", "省份", "省", "区域") if c in df.columns), None)
        rating_col = next((c for c in ("rating", "评级") if c in df.columns), None)
        tenor_col = next((c for c in ("tenor", "期限") if c in df.columns), None)
        spread_col = next((c for c in ("spread_bp", "信用利差(BP)", "信用利差", "利差(BP)", "利差") if c in df.columns), None)
        yield_col = next((c for c in ("yield_pct", "收益率(%)", "收益率") if c in df.columns), None)

        if date_col and prov_col and (spread_col or yield_col):
            out = pd.DataFrame()
            out["date"] = pd.to_datetime(df[date_col], errors="coerce").dt.strftime("%Y-%m-%d")
            out["province"] = df[prov_col].map(normalize_province)
            out["rating"] = df[rating_col].map(_normalize_rating) if rating_col else "AA+"
            out["tenor"] = df[tenor_col].map(_normalize_tenor) if tenor_col else "3Y"
            out["spread_bp"] = pd.to_numeric(df[spread_col], errors="coerce") if spread_col else float("nan")
            out["yield_pct"] = pd.to_numeric(df[yield_col], errors="coerce") if yield_col else float("nan")
            out["source"] = f"manual:{source_name}"
            out = out[out["date"].notna() & (out["province"] != "") & (out["tenor"] != "")].copy()
            out = out[out["spread_bp"].notna() | out["yield_pct"].notna()].copy()
            return out[REGIONAL_COLUMNS] if not out.empty else empty_regional_frame()

        # Wide format fallback: date | province columns
        if date_col:
            prov_cols = [c for c in df.columns if normalize_province(c)]
            if prov_cols:
                melted = df.melt(id_vars=[date_col], value_vars=prov_cols, var_name="raw_province", value_name="spread_bp")
                melted["date"] = pd.to_datetime(melted[date_col], errors="coerce").dt.strftime("%Y-%m-%d")
                melted["province"] = melted["raw_province"].map(normalize_province)
                melted["rating"] = "AA+"
                melted["tenor"] = "3Y"
                melted["spread_bp"] = pd.to_numeric(melted["spread_bp"], errors="coerce")
                melted["yield_pct"] = float("nan")
                melted["source"] = f"manual:{source_name}"
                melted = melted.dropna(subset=["date", "spread_bp"])
                melted = melted[melted["province"] != ""]
                return melted[REGIONAL_COLUMNS] if not melted.empty else empty_regional_frame()

        return empty_regional_frame()

"""iFinD THS_EDB adapter and ChinaBond cross-check verification."""

from __future__ import annotations

import os
from pathlib import Path
import re
import time
from typing import Any, Iterable, Sequence

import pandas as pd

from .base import BaseYieldAdapter, empty_yield_frame, normalize_tenor, standardize_yield_frame
from .regional_adapter import normalize_province

CITY_COLUMNS = ["date", "province", "city", "method", "edb_code", "spread_bp", "source"]


def parse_city_index_name(index_name: Any) -> tuple[str, str] | tuple[None, None]:
    """Extract (normalized_province, city) strictly from '分地市:<province>:<city>' EDB names."""
    text = str(index_name or "").strip()
    if not text or "分地市" not in text or "分区县" in text:
        return None, None
    m = re.search(r"分地市[:：]([^:：]+)[:：]([^:：]+)$", text)
    if not m:
        return None, None
    prov = normalize_province(m.group(1))
    city = m.group(2).strip()
    if not prov or not city:
        return None, None
    return prov, city


def load_ifind_credentials(credential_file: str | Path | None = None) -> tuple[str, str]:
    """Load iFinD credentials from env vars or the configured credential file."""
    env_user = os.getenv("IFIND_USERNAME", "").strip()
    env_pass = os.getenv("IFIND_PASSWORD", "").strip()
    if env_user and env_pass:
        return env_user, env_pass

    if credential_file is None:
        raise ValueError("iFinD credential file path is not configured")

    path = Path(credential_file)
    if not path.exists():
        raise FileNotFoundError(f"iFinD credential file not found: {path}")

    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.replace("：", ":", 1).partition(":")
        if sep and key.strip() in ("账号", "密码", "username", "password"):
            values[key.strip()] = value.strip()

    user = values.get("账号") or values.get("username", "")
    password = values.get("密码") or values.get("password", "")
    if not user or not password:
        raise ValueError("iFinD credential file must contain non-empty 账号 and 密码")
    return user, password


class IFinDAdapter(BaseYieldAdapter):
    """Fetch configured EDB yield series from iFinDPy."""

    name = "ifind"

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.ifind_cfg = config.get("ifind", {})
        self.enabled = bool(self.ifind_cfg.get("enabled", True))
        self.batch_size = int(self.ifind_cfg.get("batch_size", 20))
        self.edb_codes: dict[str, dict[str, str]] = self.ifind_cfg.get("edb_codes", {}) or {}
        net_cfg = config.get("network", {})
        self.max_retries = int(net_cfg.get("max_retries", 3))
        self.backoff_base = float(net_cfg.get("backoff_base", 1.5))

    def configured_curves(self, curve_keys: Sequence[str] | None = None) -> list[str]:
        """Return curve keys that have at least one configured non-empty EDB code."""
        targets = list(curve_keys) if curve_keys is not None else list(self.edb_codes.keys())
        return [
            ck
            for ck in targets
            if isinstance(self.edb_codes.get(ck), dict)
            and any(str(v).strip() for v in self.edb_codes[ck].values())
        ]

    def _build_code_map(self, curve_keys: Sequence[str], allowed_tenors: Iterable[str] | None) -> dict[str, tuple[str, str]]:
        allowed = {normalize_tenor(t) for t in allowed_tenors} if allowed_tenors else None
        mapping: dict[str, tuple[str, str]] = {}
        for curve_key in curve_keys:
            tenor_map = self.edb_codes.get(curve_key, {})
            if not isinstance(tenor_map, dict):
                continue
            for raw_tenor, raw_code in tenor_map.items():
                code = str(raw_code or "").strip()
                tenor = normalize_tenor(raw_tenor)
                if not code or not tenor:
                    continue
                if allowed is not None and tenor not in allowed:
                    continue
                mapping[code] = (curve_key, tenor)
        return mapping

    def _fetch_edb_batches(self, codes: Sequence[str], start_date: str, end_date: str) -> pd.DataFrame:
        """Log into iFinD, fetch raw EDB rows in batches, and always log out."""
        if not codes:
            return pd.DataFrame()
        try:
            from iFinDPy import THS_EDB, THS_iFinDLogin, THS_iFinDLogout
        except ImportError as exc:
            raise RuntimeError("iFinDPy is not installed in the active Python interpreter") from exc

        user, password = load_ifind_credentials(self.ifind_cfg.get("credential_file"))
        login_code = THS_iFinDLogin(user, password)
        if login_code not in (0, -201):
            raise RuntimeError(f"iFinD login failed with errorcode={login_code}")

        chunks: list[pd.DataFrame] = []
        try:
            for offset in range(0, len(codes), self.batch_size):
                batch_codes = list(codes[offset : offset + self.batch_size])
                joined = ";".join(batch_codes)
                res = self._query_with_retry(THS_EDB, joined, start_date, end_date)
                raw = getattr(res, "data", None)
                if raw is None or raw.empty:
                    continue
                df = raw.copy()
                if "id" not in df.columns:
                    if len(batch_codes) != 1:
                        continue
                    df["id"] = batch_codes[0]
                chunks.append(df)
        finally:
            try:
                THS_iFinDLogout()
            except Exception:
                pass

        return pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()

    def _fetch_hq_batches(self, codes: Sequence[str], start_date: str, end_date: str, indicator: str = "close") -> pd.DataFrame:
        """Log into iFinD, fetch daily THS_HQ rows in batches, and always log out."""
        if not codes:
            return pd.DataFrame()
        try:
            from iFinDPy import THS_HQ, THS_iFinDLogin, THS_iFinDLogout
        except ImportError as exc:
            raise RuntimeError("iFinDPy is not installed in the active Python interpreter") from exc

        user, password = load_ifind_credentials(self.ifind_cfg.get("credential_file"))
        login_code = THS_iFinDLogin(user, password)
        if login_code not in (0, -201):
            raise RuntimeError(f"iFinD login failed with errorcode={login_code}")

        chunks: list[pd.DataFrame] = []
        try:
            for offset in range(0, len(codes), self.batch_size):
                batch_codes = list(codes[offset : offset + self.batch_size])
                joined = ",".join(batch_codes)
                last_err: Exception | None = None
                res = None
                for attempt in range(self.max_retries):
                    res = THS_HQ(joined, indicator, "Interval:D", start_date, end_date)
                    err_code = getattr(res, "errorcode", None)
                    if err_code == 0:
                        break
                    last_err = RuntimeError(f"THS_HQ failed: errorcode={err_code}, errmsg={getattr(res, 'errmsg', '')}")
                    if attempt + 1 < self.max_retries:
                        time.sleep(self.backoff_base ** attempt)
                else:
                    raise last_err or RuntimeError("THS_HQ failed")

                raw = getattr(res, "data", None)
                if raw is None or raw.empty:
                    continue
                df = raw.copy()
                if "thscode" not in df.columns and len(batch_codes) == 1:
                    df["thscode"] = batch_codes[0]
                chunks.append(df)
        finally:
            try:
                THS_iFinDLogout()
            except Exception:
                pass

        return pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()

    def fetch_wealth_indices(
        self,
        index_keys: Sequence[str] | None,
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        """Fetch daily ChinaBond wealth index close values via iFinD THS_HQ."""
        empty = pd.DataFrame({
            "date": pd.Series(dtype="object"),
            "index_key": pd.Series(dtype="object"),
            "code": pd.Series(dtype="object"),
            "name": pd.Series(dtype="object"),
            "close": pd.Series(dtype="float64"),
            "source": pd.Series(dtype="object"),
        })
        if not self.enabled:
            return empty

        idx_cfg = self.config.get("wealth_indices", {}) or {}
        targets = list(index_keys) if index_keys is not None else list(idx_cfg.keys())
        code_to_meta: dict[str, tuple[str, str]] = {}
        for ik in targets:
            meta = idx_cfg.get(ik, {}) or {}
            code = str(meta.get("code", "")).strip()
            if code:
                code_to_meta[code] = (ik, str(meta.get("name", ik)))
        if not code_to_meta:
            return empty

        raw_df = self._fetch_hq_batches(list(code_to_meta.keys()), start_date, end_date, indicator="close")
        if raw_df.empty or "thscode" not in raw_df.columns or "close" not in raw_df.columns:
            return empty

        df = raw_df.copy()
        df["code"] = df["thscode"].astype(str).str.strip()
        df = df[df["code"].isin(code_to_meta.keys())].copy()
        if df.empty:
            return empty

        df["index_key"] = df["code"].map(lambda c: code_to_meta[c][0])
        df["name"] = df["code"].map(lambda c: code_to_meta[c][1])
        df["date"] = pd.to_datetime(df["time"], errors="coerce").dt.strftime("%Y-%m-%d")
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
        df["source"] = "ifind_hq"
        df = df.dropna(subset=["date", "index_key", "close"])
        if df.empty:
            return empty

        return (
            df[["date", "index_key", "code", "name", "close", "source"]]
            .drop_duplicates(subset=["date", "index_key"], keep="last")
            .sort_values(["date", "index_key"])
            .reset_index(drop=True)
        )

    def fetch_macro_edb(
        self,
        indicator_keys: Sequence[str] | None,
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        """Fetch configured macro indicators via iFinD THS_EDB."""
        empty = pd.DataFrame({
            "date": pd.Series(dtype="object"),
            "month": pd.Series(dtype="object"),
            "indicator_key": pd.Series(dtype="object"),
            "name": pd.Series(dtype="object"),
            "unit": pd.Series(dtype="object"),
            "category": pd.Series(dtype="object"),
            "value": pd.Series(dtype="float64"),
            "source": pd.Series(dtype="object"),
        })
        if not self.enabled:
            return empty

        macro_cfg = self.config.get("macro_indicators", {}) or {}
        targets = list(indicator_keys) if indicator_keys is not None else list(macro_cfg.keys())
        code_to_meta: dict[str, tuple[str, dict[str, Any]]] = {}
        for key in targets:
            meta = macro_cfg.get(key, {}) or {}
            code = str(meta.get("ifind_edb", "")).strip()
            if code:
                code_to_meta[code] = (key, meta)
        if not code_to_meta:
            return empty

        raw_df = self._fetch_edb_batches(list(code_to_meta.keys()), start_date, end_date)
        if raw_df.empty:
            return empty

        df = raw_df.copy()
        df["edb_code"] = df["id"].astype(str).str.strip()
        df = df[df["edb_code"].isin(code_to_meta.keys())].copy()
        if df.empty:
            return empty

        dt = pd.to_datetime(df["time"], errors="coerce")
        df["date"] = dt.dt.strftime("%Y-%m-%d")
        df["month"] = dt.dt.strftime("%Y-%m")
        df["indicator_key"] = df["edb_code"].map(lambda c: code_to_meta[c][0])
        df["name"] = df["edb_code"].map(lambda c: str(code_to_meta[c][1].get("name", code_to_meta[c][0])))
        df["unit"] = df["edb_code"].map(lambda c: str(code_to_meta[c][1].get("unit", "")))
        df["category"] = df["edb_code"].map(lambda c: str(code_to_meta[c][1].get("category", "")))
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        df["source"] = "ifind_edb"
        df = df.dropna(subset=["date", "indicator_key", "value"])
        if df.empty:
            return empty

        return (
            df[["date", "month", "indicator_key", "name", "unit", "category", "value", "source"]]
            .drop_duplicates(subset=["month", "indicator_key"], keep="last")
            .sort_values(["month", "indicator_key"])
            .reset_index(drop=True)
        )

    def fetch_regional_edb(
        self,
        methods: Sequence[str] | None,
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        """Fetch 31-province LGFV excess spread series (BP) via iFinD THS_EDB."""
        empty = pd.DataFrame({
            "date": pd.Series(dtype="object"),
            "province": pd.Series(dtype="object"),
            "rating": pd.Series(dtype="object"),
            "tenor": pd.Series(dtype="object"),
            "spread_bp": pd.Series(dtype="float64"),
            "yield_pct": pd.Series(dtype="float64"),
            "source": pd.Series(dtype="object"),
        })
        if not self.enabled:
            return empty

        reg_edb_cfg = (self.config.get("regional", {}) or {}).get("ifind_regional_edb", {}) or {}
        targets = list(methods) if methods is not None else list(reg_edb_cfg.keys())
        code_to_meta: dict[str, tuple[str, str]] = {}
        for m_name in targets:
            prov_map = reg_edb_cfg.get(m_name, {}) or {}
            if not isinstance(prov_map, dict):
                continue
            for prov, raw_code in prov_map.items():
                code = str(raw_code or "").strip()
                if code:
                    code_to_meta[code] = (str(prov).strip(), str(m_name).strip())
        if not code_to_meta:
            return empty

        raw_df = self._fetch_edb_batches(list(code_to_meta.keys()), start_date, end_date)
        if raw_df.empty:
            return empty

        df = raw_df.copy()
        df["edb_code"] = df["id"].astype(str).str.strip()
        df = df[df["edb_code"].isin(code_to_meta.keys())].copy()
        if df.empty:
            return empty

        df["date"] = pd.to_datetime(df["time"], errors="coerce").dt.strftime("%Y-%m-%d")
        df["province"] = df["edb_code"].map(lambda c: code_to_meta[c][0])
        df["rating"] = "全评级(超额利差)"
        df["tenor"] = df["edb_code"].map(lambda c: code_to_meta[c][1])
        df["spread_bp"] = pd.to_numeric(df["value"], errors="coerce")
        df["yield_pct"] = float("nan")
        df["source"] = "ifind_edb"
        df = df.dropna(subset=["date", "province", "tenor", "spread_bp"])
        if df.empty:
            return empty

        return (
            df[["date", "province", "rating", "tenor", "spread_bp", "yield_pct", "source"]]
            .drop_duplicates(subset=["date", "province", "rating", "tenor"], keep="last")
            .sort_values(["date", "rating", "tenor", "province"])
            .reset_index(drop=True)
        )

    def fetch_city_credit_spreads(
        self,
        methods: Sequence[str] | None,
        start_date: str,
        end_date: str,
        *,
        active_codes_by_method: dict[str, list[str]] | None = None,
    ) -> pd.DataFrame:
        """Fetch 200+ prefecture-level city LGFV credit spreads (BP) via iFinD THS_EDB."""
        empty = pd.DataFrame({
            "date": pd.Series(dtype="object"),
            "province": pd.Series(dtype="object"),
            "city": pd.Series(dtype="object"),
            "method": pd.Series(dtype="object"),
            "edb_code": pd.Series(dtype="object"),
            "spread_bp": pd.Series(dtype="float64"),
            "source": pd.Series(dtype="object"),
        })
        if not self.enabled:
            return empty

        ranges_cfg = (self.config.get("regional", {}) or {}).get("ifind_city_edb_ranges", {}) or {}
        targets = list(methods) if methods is not None else list(ranges_cfg.keys())
        code_to_method: dict[str, str] = {}
        for m_name in targets:
            if active_codes_by_method and active_codes_by_method.get(m_name):
                for code in active_codes_by_method[m_name]:
                    c_str = str(code).strip()
                    if c_str:
                        code_to_method[c_str] = m_name
                continue
            spec = ranges_cfg.get(m_name, {}) or {}
            start_num = spec.get("start")
            end_num = spec.get("end")
            prefix = str(spec.get("prefix", "L")).strip()
            if start_num is not None and end_num is not None:
                for num in range(int(start_num), int(end_num) + 1):
                    code_to_method[f"{prefix}{num:09d}"] = str(m_name).strip()
        if not code_to_method:
            return empty

        raw_df = self._fetch_edb_batches(list(code_to_method.keys()), start_date, end_date)
        if raw_df.empty or "index_name" not in raw_df.columns:
            return empty

        df = raw_df.copy()
        df["edb_code"] = df["id"].astype(str).str.strip()
        df = df[df["edb_code"].isin(code_to_method.keys())].copy()
        if df.empty:
            return empty

        # Parse unique edb_code -> (province, city) once instead of row-by-row regex
        meta_map: dict[str, tuple[str, str]] = {}
        for cid, first_name in df.groupby("edb_code")["index_name"].first().items():
            prov, city = parse_city_index_name(first_name)
            if prov and city:
                meta_map[str(cid)] = (prov, city)

        df = df[df["edb_code"].isin(meta_map.keys())].copy()
        if df.empty:
            return empty

        df["province"] = df["edb_code"].map(lambda c: meta_map[c][0])
        df["city"] = df["edb_code"].map(lambda c: meta_map[c][1])
        df["method"] = df["edb_code"].map(code_to_method)
        df["date"] = pd.to_datetime(df["time"], errors="coerce").dt.strftime("%Y-%m-%d")
        df["spread_bp"] = pd.to_numeric(df["value"], errors="coerce")
        df["source"] = "ifind_edb"
        df = df.dropna(subset=["date", "province", "city", "method", "spread_bp"])
        if df.empty:
            return empty

        return (
            df[CITY_COLUMNS]
            .drop_duplicates(subset=["date", "province", "city", "method"], keep="last")
            .sort_values(["date", "method", "province", "city"])
            .reset_index(drop=True)
        )

    def fetch(
        self,
        curve_keys: Sequence[str],
        start_date: str,
        end_date: str,
        allowed_tenors: Iterable[str] | None = None,
    ) -> pd.DataFrame:
        if not self.enabled:
            return empty_yield_frame()

        code_map = self._build_code_map(curve_keys, allowed_tenors)
        if not code_map:
            return empty_yield_frame()

        raw_df = self._fetch_edb_batches(list(code_map.keys()), start_date, end_date)
        if raw_df.empty:
            return empty_yield_frame()

        mapped = raw_df["id"].astype(str).map(code_map)
        valid_mask = mapped.notna()
        if not valid_mask.any():
            return empty_yield_frame()

        df = raw_df.loc[valid_mask].copy()
        pairs = mapped.loc[valid_mask].tolist()
        df["curve_key"] = [p[0] for p in pairs]
        df["tenor"] = [p[1] for p in pairs]
        df["date"] = df["time"]
        df["yield_pct"] = df["value"]
        df["source"] = self.name
        return standardize_yield_frame(df[["date", "curve_key", "tenor", "yield_pct", "source"]], allowed_tenors=allowed_tenors)

    def fetch_funding_rates(
        self,
        rate_keys: Sequence[str] | None,
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        """Fetch daily funding benchmark rates (e.g. DR007, R007) via iFinD EDB."""
        empty = pd.DataFrame({
            "date": pd.Series(dtype="object"),
            "rate_key": pd.Series(dtype="object"),
            "rate_pct": pd.Series(dtype="float64"),
            "source": pd.Series(dtype="object"),
        })
        if not self.enabled:
            return empty

        funding_cfg = self.config.get("funding_rates", {}) or {}
        targets = list(rate_keys) if rate_keys is not None else list(funding_cfg.keys())
        code_to_key: dict[str, str] = {}
        for rk in targets:
            meta = funding_cfg.get(rk, {})
            code = str(meta.get("ifind_edb", "")).strip()
            if code:
                code_to_key[code] = rk
        if not code_to_key:
            return empty

        raw_df = self._fetch_edb_batches(list(code_to_key.keys()), start_date, end_date)
        if raw_df.empty:
            return empty

        df = raw_df.copy()
        df["rate_key"] = df["id"].astype(str).map(code_to_key)
        df["date"] = pd.to_datetime(df["time"], errors="coerce").dt.strftime("%Y-%m-%d")
        df["rate_pct"] = pd.to_numeric(df["value"], errors="coerce")
        df["source"] = self.name
        df = df.dropna(subset=["date", "rate_key", "rate_pct"])
        if df.empty:
            return empty
        return (
            df[["date", "rate_key", "rate_pct", "source"]]
            .drop_duplicates(subset=["date", "rate_key"], keep="last")
            .sort_values(["date", "rate_key"])
            .reset_index(drop=True)
        )

    def _query_with_retry(self, ths_edb: Any, codes: str, start_date: str, end_date: str) -> Any:
        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            res = ths_edb(codes, "", start_date, end_date)
            err_code = getattr(res, "errorcode", None)
            if err_code == 0:
                return res
            last_err = RuntimeError(f"THS_EDB failed: errorcode={err_code}, errmsg={getattr(res, 'errmsg', '')}")
            if attempt + 1 < self.max_retries:
                time.sleep(self.backoff_base ** attempt)
        raise last_err or RuntimeError("THS_EDB failed")

    def cross_check_against(
        self,
        reference_df: pd.DataFrame,
        curve_key: str = "CGB",
        days: int | None = None,
    ) -> dict[str, Any]:
        """Compare recent overlapping observations between iFinD EDB and another source."""
        if not self.enabled or not self.ifind_cfg.get("cross_check_cgb", True):
            return {"status": "skipped"}

        if curve_key not in self.configured_curves([curve_key]):
            return {"status": "skipped", "reason": f"no_edb_codes_for_{curve_key}"}

        sub = reference_df[reference_df["curve_key"] == curve_key].copy()
        if sub.empty:
            return {"status": "skipped", "reason": "reference_empty"}

        n_days = int(days or self.ifind_cfg.get("cross_check_days", 5))
        recent_dates = sorted(sub["date"].unique())[-n_days:]
        start_dt, end_dt = recent_dates[0], recent_dates[-1]

        ifind_df = self.fetch([curve_key], start_dt, end_dt)
        if ifind_df.empty:
            return {"status": "empty", "start_date": start_dt, "end_date": end_dt}

        merged = pd.merge(
            sub[sub["date"].isin(recent_dates)],
            ifind_df,
            on=["date", "curve_key", "tenor"],
            suffixes=("_ref", "_ifind"),
        )
        if merged.empty:
            return {"status": "no_overlap", "start_date": start_dt, "end_date": end_dt}

        diff_bp = (merged["yield_pct_ref"] - merged["yield_pct_ifind"]).abs() * 100.0
        return {
            "status": "ok",
            "curve_key": curve_key,
            "start_date": start_dt,
            "end_date": end_dt,
            "matched_points": int(len(merged)),
            "max_diff_bp": round(float(diff_bp.max()), 4),
            "mean_diff_bp": round(float(diff_bp.mean()), 4),
        }

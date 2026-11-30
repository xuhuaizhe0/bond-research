"""Data adapters and incremental update manager for China bond yield curves."""

from .akshare_adapter import AkShareAdapter
from .base import BaseYieldAdapter, STANDARD_COLUMNS, normalize_curve_name, normalize_tenor, standardize_yield_frame
from .chinabond_adapter import ChinaBondAdapter
from .ifind_adapter import IFinDAdapter, load_ifind_credentials
from .macro_adapter import MACRO_COLUMNS, MacroDriverAdapter
from .manager import YieldDataManager
from .manual_adapter import ManualImportAdapter
from .regional_adapter import PROVINCES_31, REGIONAL_COLUMNS, RegionalSpreadAdapter, normalize_province

__all__ = [
    "AkShareAdapter",
    "BaseYieldAdapter",
    "ChinaBondAdapter",
    "IFinDAdapter",
    "MACRO_COLUMNS",
    "MacroDriverAdapter",
    "ManualImportAdapter",
    "PROVINCES_31",
    "REGIONAL_COLUMNS",
    "RegionalSpreadAdapter",
    "STANDARD_COLUMNS",
    "YieldDataManager",
    "load_ifind_credentials",
    "normalize_curve_name",
    "normalize_province",
    "normalize_tenor",
    "standardize_yield_frame",
]

"""Region descriptors for BlueStacks App Player installations on Windows."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class BlueStacksRegion:
    """Registry and config identity of one BlueStacks distribution."""

    region_code: str
    suffix: str
    config_id: str
    default_display_name: str
    registry_key: str


INTL_REGION = BlueStacksRegion(
    region_code="",
    suffix="",
    config_id="bluestacks_nxt",
    default_display_name="BlueStacks App Player",
    registry_key=r"SOFTWARE\BlueStacks_nxt",
)
CN_REGION = BlueStacksRegion(
    region_code="cn",
    suffix="_cn",
    config_id="bluestacks_nxt_cn",
    default_display_name="BlueStacks",
    registry_key=r"SOFTWARE\BlueStacks_nxt_cn",
)
REGIONS: Tuple[BlueStacksRegion, ...] = (INTL_REGION, CN_REGION)
_REGION_ALIASES: Dict[str, BlueStacksRegion] = {
    "": INTL_REGION,
    "intl": INTL_REGION,
    "bluestacks_nxt": INTL_REGION,
    "cn": CN_REGION,
    "bluestacks_nxt_cn": CN_REGION,
}


def get_region(region: Any = "") -> BlueStacksRegion:
    """Normalize a region selector to a region descriptor.

    Accepts ``""``, ``"intl"``, or ``"bluestacks_nxt"`` for the international
    install and ``"cn"`` or ``"bluestacks_nxt_cn"`` for the China install. A
    region descriptor is returned unchanged and ``None`` selects the default.
    """
    if isinstance(region, BlueStacksRegion):
        return region
    if region is None:
        return INTL_REGION
    if isinstance(region, str):
        key = region.strip().lower()
        if key in _REGION_ALIASES:
            return _REGION_ALIASES[key]
    raise ValueError(f"Unsupported BlueStacks region: {region!r}")

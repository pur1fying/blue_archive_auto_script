"""Classic Windows emulator stop entry point backed by the provider packages."""

from __future__ import annotations

from . import bluestacks, ldplayer, mumu

_BLUESTACKS_REGIONS = {
    "bluestacks_nxt": "",
    "bluestacks_nxt_cn": "cn",
}


def _bluestacks_display_name(multi_instance, region: str):
    """Return the explicit display name or the region default when omitted."""
    if multi_instance is None or multi_instance == "":
        return bluestacks.get_region(region).default_display_name
    return multi_instance


def stop_simulator_classic(simulator_type, multi_instance=None):
    """Stop one emulator instance through its provider package lifecycle API.

    BlueStacks display names default to the region default. LDPlayer uses the
    package version selection rules, so an ambiguous registration raises
    ``LDPlayerVersionError``. Unknown simulator types are ignored and the
    function always returns None.
    """
    if simulator_type in _BLUESTACKS_REGIONS:
        region = _BLUESTACKS_REGIONS[simulator_type]
        display_name = _bluestacks_display_name(multi_instance, region)
        bluestacks.stop_instance(display_name, region)
    elif simulator_type in ("mumu", "mumu_global"):
        if multi_instance is None:
            multi_instance = 0
        mumu.MuMuInstance(simulator_type, multi_instance).stop()
    elif simulator_type == "leidian":
        if multi_instance is None:
            multi_instance = 0
        ldplayer.stop(multi_instance)

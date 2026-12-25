"""Classic Windows emulator start entry point backed by the provider packages."""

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


def start_simulator_classic(simulator_type: str, multi_instance=None, return_status=False):
    """Start one emulator instance through its provider package lifecycle API.

    BlueStacks display names default to the region default. MuMu and LDPlayer
    return ``[status, address]`` when ``return_status`` is true. LDPlayer uses
    the package version selection rules, so an ambiguous registration raises
    ``LDPlayerVersionError``. Unknown simulator types return None.
    """
    if simulator_type in _BLUESTACKS_REGIONS:
        region = _BLUESTACKS_REGIONS[simulator_type]
        display_name = _bluestacks_display_name(multi_instance, region)
        address = bluestacks.start_instance(display_name, region)
        if return_status:
            return [bluestacks.get_launch_status(display_name, region), address]
        return address

    if simulator_type in ("mumu", "mumu_global"):
        if multi_instance is None:
            multi_instance = 0
        instance = mumu.MuMuInstance(simulator_type, multi_instance)
        address = instance.start()
        if return_status:
            return [instance.status(), address]
        return address

    if simulator_type == "leidian":
        if multi_instance is None:
            multi_instance = 0
        address = ldplayer.start(multi_instance)
        if return_status:
            return [
                ldplayer.get_launch_status(multi_instance),
                ldplayer.adb_address(multi_instance),
            ]
        return address

    return None

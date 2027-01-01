"""Pure parent/child switch rules for cafe invitation tickets (plan v1.8.1).

This module intentionally has no BAAS runtime dependency: every function works
on plain JSON-like dicts/lists and returns deep copies of its inputs.
"""

from __future__ import annotations

import copy
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

MASTER_KEY = "cafe_reward_use_invitation_ticket"
HAS_NO2_KEY = "cafe_reward_has_no2_cafe"
SUB_EVENTS = ("no1_cafe_invite", "no2_cafe_invite")
MARKER_NAME = "cafe_invite_link_v16.migrated"


def is_baas_config_pair(config: Any, events: Any) -> bool:
    """Return True only for real BAAS config/event documents."""
    config_ok = isinstance(config, dict) and MASTER_KEY in config
    events_ok = isinstance(events, list) and any(
        isinstance(item, dict) and item.get("func_name") in SUB_EVENTS for item in events
    )
    return config_ok or events_ok


def _events_by_name(events: Any) -> Dict[str, dict]:
    result: Dict[str, dict] = {}
    if isinstance(events, list):
        for item in events:
            if isinstance(item, dict) and "func_name" in item:
                result.setdefault(item["func_name"], item)
    return result


def switch_state(document: Any) -> tuple:
    """Return the linked switch values held by a config or event document."""
    if isinstance(document, dict):
        return bool(document.get(MASTER_KEY, False)), bool(document.get(HAS_NO2_KEY, False))
    by_name = _events_by_name(document)
    return tuple(bool(by_name.get(name, {}).get("enabled", False)) for name in SUB_EVENTS)


def _available(name: str, has_no2: bool) -> bool:
    return has_no2 or name != "no2_cafe_invite"


def _set_event_enabled(events: list, name: str, enabled: bool) -> bool:
    for item in events:
        if isinstance(item, dict) and item.get("func_name") == name:
            old = bool(item.get("enabled", False))
            if old == bool(enabled):
                return False
            item["enabled"] = bool(enabled)
            return True
    return False


def _next_daily_reset_epoch(event: dict, now: float) -> Optional[int]:
    """Strictly future next daily_reset epoch using the scheduler's UTC semantics."""
    resets = event.get("daily_reset") or []
    if not resets:
        return None
    day = datetime.fromtimestamp(now, tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0)
    base = day.timestamp()
    best = None
    for reset in resets:
        if not isinstance(reset, (list, tuple)) or len(reset) != 3:
            continue
        h, m, s = reset
        ts = base + h * 3600 + m * 60 + s
        if ts <= now:
            ts += 86400
        if best is None or ts < best:
            best = ts
    return int(best) if best is not None else None


def _reset_sub_ticks(events: list, names, now: float) -> Dict[str, int]:
    """Reset next_tick of enabled subtasks to their own next UTC daily_reset."""
    by_name = _events_by_name(events)
    ticks: Dict[str, int] = {}
    for name in names:
        event = by_name.get(name)
        if event is None or not bool(event.get("enabled", False)):
            continue
        epoch = _next_daily_reset_epoch(event, now)
        if epoch is not None:
            event["next_tick"] = epoch
            ticks[name] = epoch
    return ticks


def _enforce_no2(events: list, has_no2: bool) -> bool:
    if has_no2:
        return False
    return _set_event_enabled(events, "no2_cafe_invite", False)


def _apply_master_rule(events: list, master: bool, has_no2: bool,
                       before_by: Dict[str, dict], now: float) -> Dict[str, int]:
    newly_enabled = []
    for name in SUB_EVENTS:
        if not _available(name, has_no2):
            continue
        was_enabled = bool(before_by.get(name, {}).get("enabled", False))
        if _set_event_enabled(events, name, master) and master and not was_enabled:
            newly_enabled.append(name)
    return _reset_sub_ticks(events, newly_enabled, now)


def legacy_migrate_pair(config: dict, events: list, now: Optional[float] = None,
                        has_no2: Optional[bool] = None) -> Tuple[dict, list, Dict[str, int]]:
    """One-time migration from the legacy actual invitation behaviour.

    Returns ``(config_new, events_new, reset_ticks)`` where ``reset_ticks`` maps
    newly enabled subtask names to their next UTC daily_reset epoch (> now).
    """
    now = time.time() if now is None else now
    cfg = copy.deepcopy(config)
    evs = copy.deepcopy(events)
    has_no2 = bool(cfg.get(HAS_NO2_KEY, False)) if has_no2 is None else bool(has_no2)
    old_master = bool(cfg.get(MASTER_KEY, False))
    by_name = _events_by_name(evs)
    old_no1 = bool(by_name.get("no1_cafe_invite", {}).get("enabled", False))
    old_no2 = bool(by_name.get("no2_cafe_invite", {}).get("enabled", False))

    if has_no2:
        if old_master or (old_no1 and old_no2):
            new_master, new_no1, new_no2 = True, True, True
        elif old_no1:
            new_master, new_no1, new_no2 = True, True, False
        elif old_no2:
            new_master, new_no1, new_no2 = True, False, True
        else:
            new_master, new_no1, new_no2 = False, False, False
    else:
        new_master = old_master or old_no1
        new_no1 = new_master
        new_no2 = False

    cfg[MASTER_KEY] = bool(new_master)
    for name, target in (("no1_cafe_invite", new_no1), ("no2_cafe_invite", new_no2)):
        _set_event_enabled(evs, name, target)
    # Legacy tasks change semantics even when already enabled: align all
    # enabled subtasks to their own next UTC daily_reset (> now).
    enabled_subs = [name for name in SUB_EVENTS if _available(name, has_no2)
                    and bool(_events_by_name(evs).get(name, {}).get("enabled", False))]
    reset_ticks = _reset_sub_ticks(evs, enabled_subs, now)
    return cfg, evs, reset_ticks


def sync_after_config_patch(before_config: dict, after_config: dict, events: list,
                            has_no2: bool, now: Optional[float] = None) -> list:
    """Cascade a master-switch patch onto the paired event subtasks."""
    now = time.time() if now is None else now
    evs = copy.deepcopy(events)
    _enforce_no2(evs, has_no2)
    before_master = bool(before_config.get(MASTER_KEY, False))
    after_master = bool(after_config.get(MASTER_KEY, False))
    if before_master != after_master:
        _apply_master_rule(evs, after_master, has_no2, _events_by_name(events), now)
    return evs


def sync_after_event_patch(before_events: list, after_events: list, config: dict,
                           has_no2: bool, now: Optional[float] = None) -> Tuple[dict, list]:
    """Derive the master switch from an event subtask patch."""
    now = time.time() if now is None else now
    cfg = copy.deepcopy(config)
    evs = copy.deepcopy(after_events)
    _enforce_no2(evs, has_no2)
    before_by = _events_by_name(before_events)
    after_by = _events_by_name(evs)
    off_to_on = []
    on_to_off = False
    for name in SUB_EVENTS:
        if not _available(name, has_no2):
            continue
        was = bool(before_by.get(name, {}).get("enabled", False))
        now_on = bool(after_by.get(name, {}).get("enabled", False))
        if not was and now_on:
            off_to_on.append(name)
        elif was and not now_on:
            on_to_off = True
    if off_to_on:
        cfg[MASTER_KEY] = True
    elif on_to_off and not any(
        bool(after_by.get(name, {}).get("enabled", False))
        for name in SUB_EVENTS if _available(name, has_no2)
    ):
        cfg[MASTER_KEY] = False
    _reset_sub_ticks(evs, off_to_on, now)
    return cfg, evs


def sync_external_change(before_config: dict, before_events: list,
                         after_config: dict, after_events: list,
                         has_no2: bool, migrated: bool,
                         now: Optional[float] = None) -> Tuple[dict, list]:
    """Incremental linkage for external JSON edits / watcher scans.

    Without the migration marker no migration, marker write or linkage happens;
    scheduler-only next_tick edits are treated as a no-op once migrated.
    """
    now = time.time() if now is None else now
    cfg = copy.deepcopy(after_config)
    evs = copy.deepcopy(after_events)
    if not migrated:
        return cfg, evs
    _enforce_no2(evs, has_no2)
    before_by = _events_by_name(before_events)
    after_by = _events_by_name(evs)
    before_master = bool(before_config.get(MASTER_KEY, False))
    after_master = bool(after_config.get(MASTER_KEY, False))
    off_to_on = []
    on_to_off = False
    for name in SUB_EVENTS:
        if not _available(name, has_no2):
            continue
        was = bool(before_by.get(name, {}).get("enabled", False))
        now_on = bool(after_by.get(name, {}).get("enabled", False))
        if not was and now_on:
            off_to_on.append(name)
        elif was and not now_on:
            on_to_off = True

    if before_master != after_master:
        _apply_master_rule(evs, after_master, has_no2, before_by, now)
    elif off_to_on or on_to_off:
        if off_to_on:
            cfg[MASTER_KEY] = True
        elif not any(
            bool(after_by.get(name, {}).get("enabled", False))
            for name in SUB_EVENTS if _available(name, has_no2)
        ):
            cfg[MASTER_KEY] = False
        _reset_sub_ticks(evs, off_to_on, now)
    return cfg, evs

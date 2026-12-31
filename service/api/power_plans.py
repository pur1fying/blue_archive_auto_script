"""Power-plan / monthly-card backend for the baas.scheduled-settings plugin.

Reads/writes the shared ConfigManager plans.json and the plugin state through
the plugin's own scheduled_settings module, so the UI panel, the plugin
actions and the Windows scheduled task all operate on the same data.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Dict

PLUGIN_ID = "baas.scheduled-settings"
_MOD = None


def _sched():
    global _MOD
    if _MOD is None:
        path = (Path(__file__).resolve().parents[2] / "service" / "plugins" / "bundled" / PLUGIN_ID / "scheduled_settings.py")
        spec = importlib.util.spec_from_file_location("baas_scheduled_settings_ui", str(path))
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        previous = sys.dont_write_bytecode
        sys.dont_write_bytecode = True  # never create __pycache__ inside the plugin package
        try:
            spec.loader.exec_module(module)
        finally:
            sys.dont_write_bytecode = previous
        _MOD = module
    return _MOD


def _package_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "service" / "plugins" / "bundled" / PLUGIN_ID


def _require_enabled(config_id: str) -> None:
    """Refuse writes while the plugin is disabled or its package is not trusted."""
    from service.plugins.manager import PluginManager

    sched = _sched()
    pj = sched.read_json(sched.CONFIG_ROOT / str(config_id) / "plugins.json", {}) or {}
    record = (pj.get("plugins") or {}).get(PLUGIN_ID) or {}
    if not isinstance(record, dict) or record.get("enabled") is not True:
        raise ValueError("插件「定时改调度」已禁用，无法修改配置")
    try:
        digest = PluginManager._digest(_package_dir())
    except Exception:
        digest = None
    if digest and record.get("trusted_digest") != digest:
        raise ValueError("插件包已变更且未被信任，请先在插件页重新信任")


def _read_template(sched, config_id: str) -> Dict[str, Any]:
    """Current profile values, used to prefill the '新建方案' dialog."""
    base = sched.CONFIG_ROOT / str(config_id)
    cfg = sched.read_json(base / "config.json", {}) or {}
    events = sched.read_json(base / "event.json", []) or []
    enabled = {}
    if isinstance(events, list):
        for ev in events:
            if isinstance(ev, dict) and ev.get("func_name"):
                enabled[ev["func_name"]] = bool(ev.get("enabled"))
    changes = {}
    for key in sched.PLAN_FIELDS:
        value = sched._config_value(cfg, key)
        if key in sched.PLAN_BOOL_KEYS:
            if isinstance(value, str):
                changes[key] = value.strip().lower() in ("1", "true", "yes", "on")
            else:
                changes[key] = bool(value)
        else:
            changes[key] = "" if value is None else str(value)
    evs = {key: bool(enabled.get(key, False)) for key in sched.PLAN_EVENT_KEYS}
    return {"changes": changes, "events": evs}


def _monthly_info(sched, config_id: str, state: Dict[str, Any]) -> Dict[str, Any]:
    pj = sched.read_json(sched.CONFIG_ROOT / str(config_id) / "plugins.json", {}) or {}
    record = (pj.get("plugins") or {}).get(PLUGIN_ID) or {}
    values = record.get("values") or {}
    expiry = str(values.get("month_card_expiry") or "").strip()
    enabled = bool(values.get("enable_monthly_switch", True))
    expected = sched.expected_monthly_state(expiry) if expiry else None
    next_switch = sched.monthly_next_switch(expiry) if expiry else None
    applied = state.get("monthly") or {}

    def _spec_view(key):
        try:
            spec = sched.monthly_spec(key, values)
        except Exception:
            return None
        return {
            "rewarded_times": spec["changes"]["rewarded_task_times"],
            "scrimmage_times": spec["changes"]["scrimmage_times"],
            "rewarded_enabled": spec["events"]["rewarded_task"],
            "scrimmage_enabled": spec["events"]["scrimmage"],
        }

    return {
        "expiry": expiry,
        "enabled": enabled,
        "expected_state": expected,
        "next_switch": next_switch.strftime("%Y-%m-%d %H:%M:%S") if next_switch else "",
        "on": _spec_view("on"),
        "off": _spec_view("off"),
        "state_applied": applied.get("state_applied") or "",
        "applied_at": applied.get("applied_at") or "",
        "applied_reason": applied.get("applied_reason") or "",
    }


def state(config_id: str) -> Dict[str, Any]:
    sched = _sched()
    sched.ensure_schedule_migration(config_id)
    doc = sched.load_plans_doc()
    st = sched.load_state(config_id)
    plans = []
    for item in doc.get("power_plans", []):
        changes = item.get("changes") or {}
        events = item.get("events") or {}
        plans.append({
            "id": item.get("id") or "",
            "name": item.get("name") or "",
            "summary": item.get("summary") or sched.power_plan_summary(changes, events),
            "changes": changes,
            "events": events,
            "updated": item.get("updated") or "",
            "created": item.get("created") or "",
        })
    applied = (doc.get("power_applied") or {}).get(str(config_id)) or {}
    task = st.get("task") if isinstance(st.get("task"), dict) else {}
    scheduled = []
    for entry in st.get("scheduled_plans") or []:
        if not isinstance(entry, dict):
            continue
        scheduled.append({
            "id": entry.get("id") or "",
            "name": entry.get("name") or "",
            "at": entry.get("at") or "",
            "created": entry.get("created") or "",
        })
    scheduled.sort(key=lambda x: str(x.get("at") or ""))
    return {
        "plans": plans,
        "applied": applied,
        "scheduled": scheduled,
        "history": [x for x in (st.get("history") or []) if isinstance(x, dict)][:12],
        "monthly": _monthly_info(sched, config_id, st),
        "task": {"installed": bool(task), "interval_minutes": task.get("interval_minutes") or 0,
                 "output": task.get("output") or ""},
        "template": _read_template(sched, config_id),
        "plans_file": str(sched.PLANS_FILE),
        "fields": list(sched.PLAN_FIELDS),
        "bool_keys": list(sched.PLAN_BOOL_KEYS),
        "event_keys": list(sched.PLAN_EVENT_KEYS),
        "labels": {**sched.PLAN_FIELD_LABELS, **sched.PLAN_EVENT_LABELS},
    }


def save(payload: Dict[str, Any]) -> Dict[str, Any]:
    sched = _sched()
    item = sched.upsert_power_plan(payload or {})
    verb = "已新建" if item.get("created_new") else "已更新"
    return {"plan": item, "message": "%s体力方案「%s」" % (verb, item["name"])}


def delete(payload: Dict[str, Any]) -> Dict[str, Any]:
    sched = _sched()
    name = str(payload.get("name") or "").strip()
    sched.delete_power_plan_by_name(name)
    return {"message": "已删除体力方案「%s」" % name}


def apply(config_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    _require_enabled(config_id)
    sched = _sched()
    name = str(payload.get("name") or "").strip()
    result = sched.apply_power_plan(config_id, name, reason="手动-立即应用")
    changed = result.get("changed") or []
    message = "已应用体力方案「%s」" % (result.get("plan") or name)
    message += ("：" + "、".join(changed)) if changed else "（这些值本来就是对的）"
    if result.get("notes"):
        message += "；" + "；".join(result["notes"])
    summary = "、".join(changed) or "无改动"
    if result.get("notes"):
        summary += "；" + "；".join(result["notes"])
    sched.add_history(config_id, {"kind": "plan", "name": name, "trigger": "手动-立即应用", "result": summary})
    return {"message": message, "changed": changed, "notes": result.get("notes") or [], "plan": result.get("plan")}


def monthly_apply(config_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    _require_enabled(config_id)
    sched = _sched()
    which = str(payload.get("state") or "").strip()
    if which not in ("on", "off"):
        raise ValueError("state 只能是 on / off")
    res = sched.apply_monthly(config_id, which, reason="手动-%s" % ("有月卡" if which == "on" else "无月卡"))
    changed = res.get("changed") or []
    message = "已按「%s」改" % ("有月卡" if which == "on" else "无月卡")
    message += ("：" + "、".join(changed)) if changed else "（这些值本来就是对的）"
    if res.get("notes"):
        message += "；" + "；".join(res["notes"])
    return {"message": message, "changed": changed, "notes": res.get("notes") or []}


def schedule_add(config_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    _require_enabled(config_id)
    sched = _sched()
    entry = sched.schedule_add(config_id, payload.get("name"), payload.get("at"))
    return {"entry": entry, "message": "已排定「%s」→ %s" % (entry["name"], entry["at"])}


def schedule_cancel(config_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    _require_enabled(config_id)
    sched = _sched()
    sched.schedule_cancel(config_id, str(payload.get("id") or ""))
    return {"message": "已取消这条排定"}


def schedule_run(config_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    _require_enabled(config_id)
    sched = _sched()
    res = sched.schedule_run(config_id, str(payload.get("id") or ""))
    changed = res.get("changed") or []
    message = "已立即执行这条排定"
    message += ("：" + "、".join(changed)) if changed else "（这些值本来就是对的）"
    if res.get("notes"):
        message += "；" + "；".join(res["notes"])
    return {"message": message, "changed": changed, "notes": res.get("notes") or []}

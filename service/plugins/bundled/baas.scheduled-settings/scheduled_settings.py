"""Scheduled settings for BAAS (monthly card window / power plans).

Shared by the plugin compute entry points (main.py, imported by the plugin host)
and the standalone CLI used by the scheduled task:

    python scheduled_settings.py --due [--dry-run] [--config-id <id>]

Stdlib only, so any Python 3.8+ interpreter works for the scheduled task.
State files live in <BAAS root>/scheduled_settings/<config_id>.json and are
written by the plugin actions (settings snapshot + last applied state).

Works both as a bundled package (service/plugins/bundled/<id>/) and as a user
package (plugins/<id>/): the BAAS root is located by walking up from this file.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, time as dtime, timezone
from pathlib import Path

def _find_baas_root(start):
    """Walk up from this file to the repository root (holds main.service.py)."""
    for candidate in (start, *start.parents):
        if (candidate / "main.service.py").is_file() or (candidate / "service" / "plugins").is_dir():
            return candidate
    return start.parents[1]


PLUGIN_DIR = Path(__file__).resolve().parent
BAAS_ROOT = _find_baas_root(PLUGIN_DIR)
CONFIG_ROOT = BAAS_ROOT / "config"
STATE_DIR = BAAS_ROOT / "scheduled_settings"
LOG_FILE = STATE_DIR / "apply.log"
PLANS_FILE = STATE_DIR / "plans.json"
TASK_NAME = "BAAS_ScheduledSettings"
MONTHLY_HOUR = 4
BACKUP_KEEP = 50

MONTHLY_ON = {
    "changes": {"rewarded_task_times": "5,5,5", "scrimmage_times": "5,5,5"},
    "events": {"rewarded_task": True, "scrimmage": True},
}
MONTHLY_OFF = {
    "changes": {"rewarded_task_times": "2,2,2", "scrimmage_times": "2,2,2"},
    "events": {"rewarded_task": True, "scrimmage": False},
}

# Customisable monthly on/off values (defaults = the previous fixed values).
MONTHLY_TIMES_RE = re.compile(r"^\d+(?:,\d+){2}$")
MONTHLY_SETTING_DEFAULTS = {
    "monthly_on_rewarded_times": "5,5,5",
    "monthly_on_scrimmage_times": "5,5,5",
    "monthly_on_rewarded_enabled": True,
    "monthly_on_scrimmage_enabled": True,
    "monthly_off_rewarded_times": "2,2,2",
    "monthly_off_scrimmage_times": "2,2,2",
    "monthly_off_rewarded_enabled": True,
    "monthly_off_scrimmage_enabled": False,
}


def monthly_settings_from_values(values):
    """Extract the 8 monthly customisation settings from plugin values, applying defaults."""
    values = values if isinstance(values, dict) else {}
    out = {}
    for key, default in MONTHLY_SETTING_DEFAULTS.items():
        if isinstance(default, bool):
            sentinel = object()
            raw = values.get(key, sentinel)
            out[key] = default if raw is sentinel or raw is None else bool(raw)
        else:
            raw = str(values.get(key) or "").strip()
            out[key] = raw or default
    return out


def monthly_spec(state_key, settings=None):
    """Build the apply_changes spec for 'on'/'off' monthly state using custom settings."""
    if state_key not in ("on", "off"):
        raise ValueError("state 只能是 on / off")
    base = MONTHLY_ON if state_key == "on" else MONTHLY_OFF
    merged = dict(MONTHLY_SETTING_DEFAULTS)
    if isinstance(settings, dict):
        merged.update(monthly_settings_from_values(settings))
    pref = "monthly_%s_" % state_key
    times = {}
    for field, label in (("rewarded", "悬赏通缉"), ("scrimmage", "学院交流会")):
        val = str(merged.get(pref + field + "_times") or "").strip()
        if not MONTHLY_TIMES_RE.match(val):
            raise ValueError("%s%s次数格式应为 3 个逗号分隔的整数（如 5,5,5），当前为：%s" % (
                "有月卡" if state_key == "on" else "无月卡", label, val))
        times[field] = val
    return {
        "changes": {"rewarded_task_times": times["rewarded"], "scrimmage_times": times["scrimmage"]},
        "events": {
            "rewarded_task": bool(merged.get(pref + "rewarded_enabled", base["events"]["rewarded_task"])),
            "scrimmage": bool(merged.get(pref + "scrimmage_enabled", base["events"]["scrimmage"])),
        },
    }

# Keys this plugin may write (matches the ConfigManager plan fields it applies).
BOOL_KEYS = {"cafe_reward_collect_hour_reward"}
WRITABLE = BOOL_KEYS | {
    "rewarded_task_times",
    "scrimmage_times",
    "special_task_times",
    "mainlinePriority",
    "hardPriority",
    "activity_sweep_task_number",
    "TacticalChallengeShopList[6]",
    "TacticalChallengeShopList[7]",
    "TacticalChallengeShopRefreshTime",
    "CommonShopRefreshTime",
}
_LIST_RE = re.compile(r"^([A-Za-z0-9_]+)\[(\d+)\]$")
PRIORITY_KEYS = {
    "mainlinePriority": ("unfinished_normal_tasks", True),
    "hardPriority": ("unfinished_hard_tasks", False),
}
SCHEDULE_FIELDS = ("enabled", "interval", "daily_reset")

# Power plan schema (same 8 fields / 4 event switches as the ConfigManager plans)
PLAN_FIELDS = (
    "cafe_reward_collect_hour_reward",
    "TacticalChallengeShopList[6]",
    "TacticalChallengeShopList[7]",
    "TacticalChallengeShopRefreshTime",
    "mainlinePriority",
    "hardPriority",
    "activity_sweep_task_number",
    "special_task_times",
)
PLAN_BOOL_KEYS = ("cafe_reward_collect_hour_reward", "TacticalChallengeShopList[6]", "TacticalChallengeShopList[7]")
PLAN_EVENT_KEYS = ("mail", "normal_task", "hard_task", "activity_sweep", "clear_special_task_power")
PLAN_FIELD_LABELS = {
    "cafe_reward_collect_hour_reward": "领取每小时咖啡厅奖励",
    "TacticalChallengeShopList[6]": "竞技场商店买 30AP",
    "TacticalChallengeShopList[7]": "竞技场商店买 60AP",
    "TacticalChallengeShopRefreshTime": "竞技场商店买完刷新次数",
    "mainlinePriority": "普通关清体力",
    "hardPriority": "困难关清体力",
    "activity_sweep_task_number": "活动扫荡",
    "special_task_times": "每日特别委托",
}
PLAN_EVENT_LABELS = {
    "mail": "查收邮箱",
    "normal_task": "普通关清体力",
    "hard_task": "困难关清体力",
    "activity_sweep": "活动扫荡",
    "clear_special_task_power": "每日特别委托",
}

# Order used by the plan summary / form: get-AP items first, then each "field + task toggle" pair.
PLAN_GET_FIELDS = (
    "cafe_reward_collect_hour_reward",
    "TacticalChallengeShopList[6]",
    "TacticalChallengeShopList[7]",
    "TacticalChallengeShopRefreshTime",
)
PLAN_USE_PAIRS = (
    ("mainlinePriority", "normal_task"),
    ("hardPriority", "hard_task"),
    ("activity_sweep_task_number", "activity_sweep"),
    ("special_task_times", "clear_special_task_power"),
)


def now_local():
    return datetime.now()


def _stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def prune_baks(path, keep=BACKUP_KEEP):
    base = os.path.dirname(str(path))
    name = os.path.basename(str(path)) + ".bak_"
    try:
        items = [os.path.join(base, x) for x in os.listdir(base) if x.startswith(name)]
    except OSError:
        return
    items.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for item in items[keep:]:
        try:
            os.remove(item)
        except OSError:
            pass


def save_json(path, data, indent=2):
    """Atomic write + timestamped backup (keeps the most recent backups)."""
    path = str(path)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if os.path.isfile(path):
        try:
            shutil.copy2(path, "%s.bak_%s" % (path, _stamp()))
        except OSError:
            pass
    tmp = path + ".tmp_sched"
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=indent)
        handle.write("\n")
    os.replace(tmp, path)
    prune_baks(path)


def config_dir(config_id):
    path = CONFIG_ROOT / str(config_id)
    if not (path / "config.json").is_file():
        raise ValueError("配置目录不存在或缺少 config.json: %s" % path)
    return path


# --------------------------------------------------------------- monthly card window
def parse_monthly_expiry(value):
    """Parse month_card_expiry -> (date, switch time-of-day).

    Accepts legacy "YYYY-MM-DD" (time defaults to MONTHLY_HOUR:00:00) or an ISO
    datetime like "2027-01-23T04:00:00" (naive = local time; aware converted to local).
    """
    text = str(value or "").strip()
    if not text:
        return None
    try:
        day = datetime.strptime(text, "%Y-%m-%d").date()
        return day, dtime(MONTHLY_HOUR, 0, 0)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed.date(), parsed.time().replace(microsecond=0)


def monthly_switch_at(expire):
    """Datetime when the monthly card switches to 'off': day after expiry at its time-of-day."""
    parsed = parse_monthly_expiry(expire)
    if parsed is None:
        return None
    exp_day, at_time = parsed
    return datetime.combine(exp_day + timedelta(days=1), at_time)


def expected_monthly_state(expire_date, now=None):
    """'on' until the day after expire_date at the configured time (default 04:00:00), 'off' afterwards."""
    switch_at = monthly_switch_at(expire_date)
    if switch_at is None:
        return None
    now = now or now_local()
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)
    return "on" if now < switch_at else "off"


def monthly_next_switch(expire_date):
    return monthly_switch_at(expire_date)


# --------------------------------------------------------------- value coercion / event ticks
def _split_key(key):
    match = _LIST_RE.match(str(key))
    if match:
        return match.group(1), int(match.group(2))
    return str(key), None


def _coerce(key, value):
    if key in BOOL_KEYS:
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on", "开")
        return bool(value)
    base, idx = _split_key(key)
    if idx is not None:
        if isinstance(value, bool):
            return 1 if value else 0
        text = str(value).strip().lower()
        if text in ("1", "true", "yes", "on", "开"):
            return 1
        if text in ("0", "false", "no", "off", "关", ""):
            return 0
        return int(value)
    return str(value)


def _config_value(cfg, key):
    base, idx = _split_key(key)
    value = cfg.get(base)
    if idx is None:
        return value
    if isinstance(value, list) and 0 <= idx < len(value):
        return value[idx]
    return None


def _set_config_value(cfg, key, value):
    base, idx = _split_key(key)
    if idx is None:
        cfg[base] = value
        return
    arr = cfg.get(base)
    if not isinstance(arr, list):
        arr = []
    while len(arr) <= idx:
        arr.append(0)
    arr[idx] = value
    cfg[base] = arr


def _parse_priority_string(text):
    out = []
    for chunk in str(text or "").replace("，", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.split("-")
        if len(parts) != 3:
            raise ValueError("「%s」不是 区域-关卡-次数 的格式（例：29-1-max）" % chunk)
        region, mission, count = int(parts[0]), int(parts[1]), parts[2]
        count = "max" if count.lower() == "max" else int(count)
        out.append([region, mission, count])
    if not out:
        raise ValueError("优先级是空的")
    return out


def _next_time_utc(hour, minute, second=0, now=None):
    t = now or datetime.now(timezone.utc)
    day = 0
    if (t.hour > hour or (t.hour == hour and t.minute > minute) or
            (t.hour == hour and t.minute == minute and t.second > second)):
        day = 1
    moment = t.replace(hour=hour, minute=minute, second=second, microsecond=0) + timedelta(days=day)
    return moment.timestamp()


def compute_schedule_tick(event, now=None):
    """Next tick after enabling an event: nearest daily_reset (UTC) or now+interval."""
    now = time.time() if now is None else now
    interval = event.get("interval", 0) or 0
    utc_now = datetime.fromtimestamp(now, timezone.utc)
    base = None
    for row in event.get("daily_reset") or []:
        try:
            tick = _next_time_utc(int(row[0]), int(row[1]), int(row[2]), utc_now)
        except (TypeError, ValueError, IndexError):
            continue
        base = tick if base is None else min(base, tick)
    if interval > 0:
        cand = [now + interval]
        if base is not None:
            cand.append(base)
        return int(min(cand))
    if base is not None:
        return int(base)
    return int(now + 86400)


def apply_changes(config_id, changes, events=None, reason=""):
    """Write config keys (+ optional event enabled flags) to one profile."""
    cdir = config_dir(config_id)
    cfg_path = cdir / "config.json"
    cfg = read_json(cfg_path)
    if not isinstance(cfg, dict):
        raise ValueError("config.json 读取失败")
    changed, notes, skipped = [], [], []
    mutated = False
    for key, raw in (changes or {}).items():
        if key not in WRITABLE:
            skipped.append(key)
            continue
        new_value = _coerce(key, raw)
        if _config_value(cfg, key) == new_value:
            continue
        _set_config_value(cfg, key, new_value)
        mutated = True
        changed.append("%s=%s" % (key, "开" if key in BOOL_KEYS and new_value else new_value))
    for key in list((changes or {}).keys()):
        if key not in PRIORITY_KEYS or key in skipped:
            continue
        field = PRIORITY_KEYS[key][0]
        try:
            tasks = _parse_priority_string(cfg.get(key))
            if cfg.get(field) != tasks:
                cfg[field] = tasks
                mutated = True
                notes.append("扫荡队列 %s=%s" % (field, tasks))
        except (TypeError, ValueError) as exc:
            notes.append("扫荡队列没重算（%s）" % exc)
    if mutated:
        save_json(cfg_path, cfg, indent=4)

    if events:
        ev_path = cdir / "event.json"
        data = read_json(ev_path)
        if not isinstance(data, list):
            notes.append("event.json 格式异常，事件开关未改")
        else:
            index = {e.get("func_name"): e for e in data if isinstance(e, dict)}
            ev_changed = []
            for func_name, enabled in events.items():
                ev = index.get(func_name)
                if ev is None or enabled is None:
                    continue
                before = json.dumps(ev, ensure_ascii=False, sort_keys=True)
                was_enabled = bool(ev.get("enabled"))
                ev["enabled"] = bool(enabled)
                if ev["enabled"] and not was_enabled:
                    # Only re-arm events that were off: an already enabled event keeps its
                    # pending tick, which may be due right now and still needs to run today.
                    ev["next_tick"] = compute_schedule_tick(ev)
                elif ev["enabled"] and not isinstance(ev.get("next_tick"), (int, float)):
                    ev["next_tick"] = compute_schedule_tick(ev)
                if json.dumps(ev, ensure_ascii=False, sort_keys=True) != before:
                    ev_changed.append("%s=%s" % (func_name, "开" if ev["enabled"] else "关"))
            if ev_changed:
                save_json(ev_path, data, indent=2)
                changed.extend(ev_changed)
    return {"changed": changed, "notes": notes, "skipped": skipped, "reason": reason}


# --------------------------------------------------------------- power plans
def load_power_plans():
    data = read_json(PLANS_FILE, {}) or {}
    plans = data.get("power_plans")
    return plans if isinstance(plans, list) else []


def find_power_plan(name):
    name = str(name or "").strip()
    if not name:
        return None
    for plan in load_power_plans():
        if str(plan.get("name")) == name:
            return plan
    return None


def apply_power_plan(config_id, name, reason="体力方案"):
    plan = find_power_plan(name)
    if plan is None:
        raise ValueError("找不到体力方案「%s」（plans.json）" % name)
    result = apply_changes(config_id, plan.get("changes") or {}, plan.get("events") or {}, reason)
    result["plan"] = plan.get("name")
    try:
        doc = load_plans_doc()
        doc["power_applied"][str(config_id)] = {
            "plan_id": plan.get("id") or "",
            "plan_name": plan.get("name") or "",
            "at": now_local().strftime("%Y-%m-%d %H:%M:%S"),
        }
        save_plans_doc(doc)
    except Exception:
        pass
    return result


def load_plans_doc():
    data = read_json(PLANS_FILE, {}) or {}
    if not isinstance(data, dict):
        data = {}
    for key, default in (("monthly", {}), ("power_plans", []), ("power_applied", {})):
        if not isinstance(data.get(key), type(default)):
            data[key] = default
    return data


def save_plans_doc(data):
    save_json(PLANS_FILE, data, indent=2)


def _new_plan_id():
    return "p%d" % int(time.time() * 1000)


def power_plan_summary(changes, events):
    """Human summary ordered the same way as the edit form (get AP, then field+toggle pairs)."""
    changes = changes or {}
    events = events or {}
    parts = []
    if "mail" in events:
        parts.append("「查收邮箱」%s" % ("开" if events.get("mail") else "关"))
    for key in PLAN_GET_FIELDS:
        if key in changes:
            val = changes[key]
            if key in PLAN_BOOL_KEYS:
                val = "开" if str(val) in ("1", "true", "True") else "关"
            parts.append("%s=%s" % (PLAN_FIELD_LABELS.get(key, key), val))
    prefixes = {"mainlinePriority": "刷 ", "hardPriority": "刷 ",
                "activity_sweep_task_number": "关卡 ", "special_task_times": "次数 "}
    for field_key, event_key in PLAN_USE_PAIRS:
        bits = []
        if field_key in changes:
            bits.append(prefixes.get(field_key, "") + str(changes[field_key]))
        if event_key in events:
            bits.append("任务%s" % ("开" if events[event_key] else "关"))
        if bits:
            parts.append("%s：%s" % (PLAN_EVENT_LABELS.get(event_key, event_key), "，".join(bits)))
    return " + ".join(parts)


def upsert_power_plan(payload):
    """Create or update a power plan (by name) in ConfigManager's plans.json."""
    payload = payload or {}
    name = str(payload.get("name") or "").strip()[:40]
    if not name:
        raise ValueError("方案名不能为空")
    changes = {}
    for key in PLAN_FIELDS:
        if key not in payload or payload.get(key) is None:
            continue
        raw = payload.get(key)
        if key in PLAN_BOOL_KEYS:
            if isinstance(raw, str):
                val = raw.strip().lower() in ("1", "true", "yes", "on", "开")
            else:
                val = bool(raw)
            changes[key] = "1" if val else "0"
            continue
        text = str(raw).strip()
        if not text:
            continue
        if key in ("mainlinePriority", "hardPriority"):
            _parse_priority_string(text)  # validates "区域-关卡-次数" format
        if key == "TacticalChallengeShopRefreshTime" or key == "activity_sweep_task_number":
            if not re.match(r"^\d+$", text):
                raise ValueError("%s 必须是数字：%s" % (PLAN_FIELD_LABELS[key], text))
        if key == "special_task_times":
            if not re.match(r"^\d+,\s*\d+$", text):
                raise ValueError("每日特别委托次数应为「1,1」这种格式：%s" % text)
        changes[key] = text
    events = {}
    for key in PLAN_EVENT_KEYS:
        if key in payload and payload.get(key) is not None:
            events[key] = bool(payload.get(key))
    if not changes and not events:
        raise ValueError("方案里至少要有一项设置")

    doc = load_plans_doc()
    now = now_local().strftime("%Y-%m-%d %H:%M:%S")
    original = str(payload.get("original_name") or "").strip()
    existing = None
    if original:
        for item in doc["power_plans"]:
            if str(item.get("name")) == original:
                existing = item
                break
    if existing is not None:
        if str(existing.get("name")) != name:
            for item in doc["power_plans"]:
                if item is not existing and str(item.get("name")) == name:
                    raise ValueError("已有同名方案「%s」" % name)
            existing["name"] = name
    else:
        for item in doc["power_plans"]:
            if str(item.get("name")) == name:
                existing = item
                break
    if existing is not None:
        existing["changes"] = changes
        existing["events"] = events
        existing["summary"] = power_plan_summary(changes, events)
        existing["updated"] = now
        existing.setdefault("created", now)
        item = existing
        created_new = False
    else:
        item = {"id": _new_plan_id(), "name": name, "changes": changes, "events": events,
                "summary": power_plan_summary(changes, events), "updated": now, "created": now}
        doc["power_plans"].append(item)
        created_new = True
    save_plans_doc(doc)
    result = dict(item)
    result["created_new"] = created_new
    return result


def delete_power_plan_by_name(name):
    name = str(name or "").strip()
    if not name:
        raise ValueError("方案名不能为空")
    doc = load_plans_doc()
    before = len(doc["power_plans"])
    doc["power_plans"] = [x for x in doc["power_plans"] if str(x.get("name")) != name]
    if len(doc["power_plans"]) == before:
        raise ValueError("找不到体力方案「%s」" % name)
    save_plans_doc(doc)
    return True


# --------------------------------------------------------------- state files
def state_path(config_id):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return STATE_DIR / ("%s.json" % config_id)


def load_state(config_id):
    data = read_json(state_path(config_id), {}) or {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("schema", 1)
    data.setdefault("config_id", str(config_id))
    data.setdefault("settings", {})
    data.setdefault("monthly", {})
    if not isinstance(data.get("scheduled_plans"), list):
        data["scheduled_plans"] = []
    if not isinstance(data.get("history"), list):
        data["history"] = []
    return data


def save_state(config_id, state):
    state["updated_at"] = now_local().strftime("%Y-%m-%d %H:%M:%S")
    save_json(state_path(config_id), state, indent=2)


def write_log(line):
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as handle:
            handle.write("[%s] %s\n" % (now_local().strftime("%Y-%m-%d %H:%M:%S"), line))
    except OSError:
        pass


def sync_settings(config_id, settings):
    """Persist the host-provided plugin settings snapshot for the task runner."""
    state = load_state(config_id)
    snapshot = {
        "month_card_expiry": str(settings.get("month_card_expiry") or "").strip(),
        "enable_monthly_switch": bool(settings.get("enable_monthly_switch", True)),
    }
    snapshot.update(monthly_settings_from_values(settings))
    state["settings"] = snapshot
    save_state(config_id, state)
    return state


# --------------------------------------------------------------- apply actions
def apply_monthly(config_id, state_key, reason="手动", force=True, settings=None):
    if state_key not in ("on", "off"):
        raise ValueError("state 只能是 on / off")
    if settings is None:
        settings = _settings_from_plugins_json(config_id) or {}
    spec = monthly_spec(state_key, settings)
    res = apply_changes(config_id, spec["changes"], spec["events"], reason)
    state = load_state(config_id)
    state.setdefault("monthly", {})
    state["monthly"].update({
        "state_applied": state_key,
        "applied_at": now_local().strftime("%Y-%m-%d %H:%M:%S"),
        "applied_reason": reason,
    })
    save_state(config_id, state)
    add_history(config_id, {
        "kind": "monthly",
        "name": "有月卡" if state_key == "on" else "无月卡",
        "trigger": reason,
        "result": "、".join(res["changed"]) or "无改动",
    })
    return res


def parse_instant(value):
    """Parse an ISO-8601 instant from the host date-time field (may end with Z)."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def add_history(config_id, entry):
    """Keep the newest history entries (execution records shown in the panel)."""
    state = load_state(config_id)
    item = {"when": now_local().strftime("%Y-%m-%d %H:%M:%S")}
    item.update(entry or {})
    history = [x for x in (state.get("history") or []) if isinstance(x, dict)]
    history.insert(0, item)
    state["history"] = history[:30]
    save_state(config_id, state)


def _plan_snapshot(name):
    plan = find_power_plan(name)
    if plan is None:
        return None
    return {"changes": dict(plan.get("changes") or {}), "events": dict(plan.get("events") or {})}


def ensure_schedule_migration(config_id):
    """One-time move of the legacy single pending plan (plugin settings) into the queue."""
    state = load_state(config_id)
    if state.get("schedule_migrated"):
        return state
    pj = read_json(CONFIG_ROOT / str(config_id) / "plugins.json", {}) or {}
    record = (pj.get("plugins") or {}).get(PLUGIN_ID) or {}
    values = record.get("values") or {}
    name = str(values.get("pending_plan_name") or "").strip()
    at = str(values.get("pending_plan_at") or "").strip()
    entries = list(state.get("scheduled_plans") or [])
    if name and at and parse_instant(at) is not None:
        snapshot = _plan_snapshot(name) or {"changes": {}, "events": {}}
        entries.append({
            "id": "s%d" % int(time.time() * 1000),
            "name": name,
            "at": at,
            "created": now_local().strftime("%Y-%m-%d %H:%M:%S"),
            "changes": snapshot["changes"],
            "events": snapshot["events"],
        })
    state["scheduled_plans"] = entries
    state["schedule_migrated"] = True
    save_state(config_id, state)
    return state


def schedule_add(config_id, name, at_iso):
    name = str(name or "").strip()
    if not name:
        raise ValueError("方案名不能为空")
    snapshot = _plan_snapshot(name)
    if snapshot is None:
        raise ValueError("找不到体力方案「%s」" % name)
    when = parse_instant(at_iso)
    if when is None:
        raise ValueError("计划时间无效")
    entry = {
        "id": "s%d" % int(time.time() * 1000),
        "name": name,
        "at": str(at_iso).strip(),
        "created": now_local().strftime("%Y-%m-%d %H:%M:%S"),
        "changes": snapshot["changes"],
        "events": snapshot["events"],
    }
    state = load_state(config_id)
    allowed = [x for x in (state.get("scheduled_plans") or []) if isinstance(x, dict)]
    allowed.append(entry)
    state["scheduled_plans"] = allowed
    save_state(config_id, state)
    return entry


def schedule_cancel(config_id, entry_id):
    state = load_state(config_id)
    items = [x for x in (state.get("scheduled_plans") or []) if isinstance(x, dict)]
    left = [x for x in items if x.get("id") != entry_id]
    if len(left) == len(items):
        raise ValueError("找不到这条计划")
    state["scheduled_plans"] = left
    save_state(config_id, state)
    return True


def schedule_run(config_id, entry_id):
    """Execute one scheduled entry right now (snapshot values), then drop it from the queue."""
    state = load_state(config_id)
    entry = None
    for x in state.get("scheduled_plans") or []:
        if isinstance(x, dict) and x.get("id") == entry_id:
            entry = x
            break
    if entry is None:
        raise ValueError("找不到这条计划")
    res = apply_changes(config_id, entry.get("changes") or {}, entry.get("events") or {}, "计划-立即执行")
    state = load_state(config_id)
    state["scheduled_plans"] = [x for x in (state.get("scheduled_plans") or []) if not (isinstance(x, dict) and x.get("id") == entry_id)]
    save_state(config_id, state)
    summary = "、".join(res["changed"]) or "无改动"
    if res.get("notes"):
        summary += "；" + "；".join(res["notes"])
    add_history(config_id, {"kind": "plan", "name": entry.get("name"), "trigger": "计划-立即执行",
                            "plan_at": entry.get("at"), "result": summary})
    return res


def apply_scheduled(config_id, settings, *, now=None, dry_run=False):
    """Apply what is due: monthly-card switch + due entries of the scheduled plan queue."""
    results = []
    monthly = settings.get("month_card_expiry", "")
    state = load_state(config_id)
    if settings.get("enable_monthly_switch", True) and monthly:
        want = expected_monthly_state(monthly, now)
        have = state.get("monthly", {}).get("state_applied")
        if want and want != have:
            if dry_run:
                results.append("dry-run: 月卡→%s" % want)
            else:
                res = apply_monthly(config_id, want, reason="到期日自动切换", settings=settings)
                results.append("月卡→%s: %s" % (want, "、".join(res["changed"]) or "无改动"))
                for note in res["notes"]:
                    results.append("  note: " + note)

    cur = now or datetime.now().astimezone()
    if cur.tzinfo is None:
        cur = cur.astimezone()
    state = load_state(config_id)
    entries = [x for x in (state.get("scheduled_plans") or []) if isinstance(x, dict)]
    # Apply overdue entries in scheduled-time order, not in queue order: when several
    # plans were missed, the latest scheduled time must win the final config values.
    ordered = sorted(entries, key=lambda x: (
        parse_instant(x.get("at")) is None,
        parse_instant(x.get("at")) or cur,
        str(x.get("created") or ""),
        str(x.get("id") or ""),
    ))
    remaining = []
    removed = False
    for entry in ordered:
        at = parse_instant(entry.get("at"))
        if at is None or at > cur:
            remaining.append(entry)
            continue
        if dry_run:
            results.append("dry-run: 计划体力方案→%s（%s）" % (entry.get("name"), entry.get("at")))
            remaining.append(entry)
            continue
        res = apply_changes(config_id, entry.get("changes") or {}, entry.get("events") or {}, "设置更换时间")
        removed = True
        results.append("计划体力方案→%s（%s）: %s" % (
            entry.get("name"), entry.get("at"), "、".join(res["changed"]) or "无改动"))
        for note in res["notes"]:
            results.append("  note: " + note)
        summary = "、".join(res["changed"]) or "无改动"
        if res.get("notes"):
            summary += "；" + "；".join(res["notes"])
        add_history(config_id, {"kind": "plan", "name": entry.get("name"), "trigger": "计划到点",
                                "plan_at": entry.get("at"), "result": summary})
    if removed and not dry_run:
        state = load_state(config_id)
        state["scheduled_plans"] = remaining
        save_state(config_id, state)
    return results


# --------------------------------------------------------------- Windows scheduled task
_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$python = '@@PYTHON@@'
$script = '@@SCRIPT@@'
$name = '@@NAME@@'
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + $script + '" --due') -WorkingDirectory '@@WORKDIR@@'
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes @@INTERVAL@@)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
$t = Get-ScheduledTask -TaskName $name
$info = Get-ScheduledTaskInfo -TaskName $name
Write-Output ("TASK=" + $t.TaskName + ";STATE=" + $t.State + ";NEXT=" + $info.NextRunTime)
"""


def _powershell_exe():
    """Resolve powershell.exe without PATH: plugin workers run with a minimal environment."""
    if os.name != "nt":
        return "powershell"
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    candidate = os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if os.path.isfile(candidate):
        return candidate
    return shutil.which("powershell") or candidate


def install_windows_task(interval_minutes=5, python_exe=None):
    python_exe = python_exe or sys.executable
    # Use pythonw.exe for the scheduled task: python.exe is a console app and would flash every run.
    if os.name == "nt" and os.path.basename(python_exe).lower() == "python.exe":
        _pyw = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
        if os.path.isfile(_pyw):
            python_exe = _pyw
    script = str(Path(__file__).resolve())
    script_ps = Path(tempfile.gettempdir()) / "baas_scheduled_settings_install.ps1"
    text = (_PS_SCRIPT
            .replace("@@PYTHON@@", python_exe.replace("'", "''"))
            .replace("@@SCRIPT@@", script.replace("'", "''"))
            .replace("@@NAME@@", TASK_NAME)
            .replace("@@WORKDIR@@", str(BAAS_ROOT).replace("'", "''"))
            .replace("@@INTERVAL@@", str(int(interval_minutes))))
    script_ps.write_text(text, encoding="utf-8-sig")
    try:
        proc = subprocess.run(
            [_powershell_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_ps)],
            capture_output=True, text=True, timeout=60,
        )
    finally:
        try:
            script_ps.unlink()
        except OSError:
            pass
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        raise RuntimeError("写入计划任务失败：%s" % (err or out or "returncode=%s" % proc.returncode))
    return {"python": python_exe, "script": script, "interval_minutes": interval_minutes, "output": out}


# --------------------------------------------------------------- cross-platform scheduler
CRON_MARK_BEGIN = "# baas-scheduled-settings begin"
CRON_MARK_END = "# baas-scheduled-settings end"
SYSTEMD_UNIT = "baas-scheduled-settings"
LAUNCHD_LABEL = "com.baas.scheduled-settings"


def _due_command(python_exe, script):
    return '"%s" "%s" --due' % (python_exe, script)


def install_cron_task(interval_minutes=5, python_exe=None):
    """Linux cron: keep one marked block in the user's crontab (interval in minutes)."""
    if shutil.which("crontab") is None:
        raise RuntimeError("未找到 crontab 命令")
    python_exe = python_exe or sys.executable
    script = str(Path(__file__).resolve())
    minutes = max(1, int(interval_minutes))
    when = "* * * * *" if minutes == 1 else "*/%d * * * *" % minutes
    line = "%s cd \"%s\" && %s >> \"%s\" 2>&1 # baas-scheduled-settings" % (
        when, BAAS_ROOT, _due_command(python_exe, script), LOG_FILE)
    try:
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=30)
        existing = cur.stdout if cur.returncode == 0 else ""
        kept = []
        skip = False
        for raw in existing.splitlines():
            stripped = raw.strip()
            if stripped == CRON_MARK_BEGIN:
                skip = True
                continue
            if stripped == CRON_MARK_END:
                skip = False
                continue
            if skip or "baas-scheduled-settings" in stripped:
                continue
            kept.append(raw)
        content = "\n".join(kept + [CRON_MARK_BEGIN, line, CRON_MARK_END]).strip("\n") + "\n"
        tmp = Path(tempfile.gettempdir()) / "baas_scheduled_settings.crontab"
        tmp.write_text(content, encoding="utf-8")
        try:
            proc = subprocess.run(["crontab", str(tmp)], capture_output=True, text=True, timeout=30)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
    except FileNotFoundError:
        raise RuntimeError("未找到 crontab 命令")
    if proc.returncode != 0:
        raise RuntimeError("写入 crontab 失败：%s" % ((proc.stderr or proc.stdout or "").strip() or proc.returncode))
    return {"platform": sys.platform, "scheduler": "cron", "interval_minutes": minutes,
            "python": python_exe, "script": script, "cron_line": line, "output": line}


def install_systemd_user_task(interval_minutes=5, python_exe=None):
    """Linux fallback: user-level systemd service + timer under ~/.config/systemd/user."""
    if shutil.which("systemctl") is None:
        raise RuntimeError("未找到 systemctl 命令")
    python_exe = python_exe or sys.executable
    script = str(Path(__file__).resolve())
    minutes = max(1, int(interval_minutes))
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    service = unit_dir / (SYSTEMD_UNIT + ".service")
    timer = unit_dir / (SYSTEMD_UNIT + ".timer")
    service.write_text(
        "[Unit]\nDescription=BAAS scheduled settings due check\n\n"
        "[Service]\nType=oneshot\nWorkingDirectory=%s\nExecStart=%s\n" % (
            BAAS_ROOT, _due_command(python_exe, script)),
        encoding="utf-8",
    )
    timer.write_text(
        "[Unit]\nDescription=BAAS scheduled settings timer\n\n"
        "[Timer]\nOnBootSec=1min\nOnUnitActiveSec=%dmin\nAccuracySec=30s\n\n"
        "[Install]\nWantedBy=timers.target\n" % minutes,
        encoding="utf-8",
    )
    subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, text=True, timeout=60)
    proc = subprocess.run(["systemctl", "--user", "enable", "--now", SYSTEMD_UNIT + ".timer"],
                          capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError("启用 systemd --user timer 失败（可能没有 systemd 会话）：%s" % (
            (proc.stderr or proc.stdout or "").strip() or proc.returncode))
    out = "systemd user timer %s.timer enabled (every %d min)" % (SYSTEMD_UNIT, minutes)
    return {"platform": "linux", "scheduler": "systemd-user-timer", "interval_minutes": minutes,
            "python": python_exe, "script": script, "service": str(service), "timer": str(timer), "output": out}


def install_linux_task(interval_minutes=5, python_exe=None):
    """Linux: prefer cron when available, otherwise fall back to a systemd --user timer."""
    errors = []
    if shutil.which("crontab") is not None:
        try:
            return install_cron_task(interval_minutes, python_exe)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    if shutil.which("systemctl") is not None:
        try:
            return install_systemd_user_task(interval_minutes, python_exe)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    python_exe = python_exe or sys.executable
    script = str(Path(__file__).resolve())
    hint = "请手动把这条加入 crontab -e：*/%d * * * * cd \"%s\" && %s >> \"%s\" 2>&1" % (
        max(1, int(interval_minutes)), BAAS_ROOT, _due_command(python_exe, script), LOG_FILE)
    raise RuntimeError("无法注册 Linux 定时任务（%s）。%s" % ("；".join(errors) or "cron/systemd 都不可用", hint))


def _xml_escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def install_launchd_task(interval_minutes=5, python_exe=None):
    """macOS launchd user agent (~/Library/LaunchAgents)."""
    if shutil.which("launchctl") is None:
        raise RuntimeError("未找到 launchctl 命令")
    python_exe = python_exe or sys.executable
    script = str(Path(__file__).resolve())
    minutes = max(1, int(interval_minutes))
    agent_dir = Path.home() / "Library" / "LaunchAgents"
    agent_dir.mkdir(parents=True, exist_ok=True)
    plist_path = agent_dir / (LAUNCHD_LABEL + ".plist")
    plist = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>%s</string>
  <key>ProgramArguments</key>
  <array>
    <string>%s</string>
    <string>%s</string>
    <string>--due</string>
  </array>
  <key>WorkingDirectory</key><string>%s</string>
  <key>StartInterval</key><integer>%d</integer>
  <key>StandardOutPath</key><string>%s</string>
  <key>StandardErrorPath</key><string>%s</string>
</dict>
</plist>
""" % tuple(_xml_escape(x) for x in (LAUNCHD_LABEL, python_exe, script, BAAS_ROOT, minutes * 60, LOG_FILE, LOG_FILE))
    plist_path.write_text(plist, encoding="utf-8")
    subprocess.run(["launchctl", "unload", str(plist_path)], capture_output=True, text=True, timeout=30)
    proc = subprocess.run(["launchctl", "load", "-w", str(plist_path)], capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError("launchctl load 失败：%s" % ((proc.stderr or proc.stdout or "").strip() or proc.returncode))
    return {"platform": "darwin", "scheduler": "launchd", "interval_minutes": minutes,
            "python": python_exe, "script": script, "plist": str(plist_path),
            "output": "launchd %s loaded (every %d min)" % (LAUNCHD_LABEL, minutes)}


def install_scheduled_task(interval_minutes=5, python_exe=None):
    """Register the due-check runner with the native scheduler of the current OS."""
    if os.name == "nt":
        info = install_windows_task(interval_minutes, python_exe)
        info.update({"platform": "windows", "scheduler": "windows-task-scheduler", "task_name": TASK_NAME})
        return info
    if sys.platform == "darwin":
        return install_launchd_task(interval_minutes, python_exe)
    return install_linux_task(interval_minutes, python_exe)


# --------------------------------------------------------------- scheduled entry point
PLUGIN_ID = "baas.scheduled-settings"


def _settings_from_plugins_json(config_id):
    """Read the host-saved plugin settings (config/<id>/plugins.json)."""
    data = read_json(CONFIG_ROOT / str(config_id) / "plugins.json", {}) or {}
    record = (data.get("plugins") or {}).get(PLUGIN_ID)
    if not isinstance(record, dict) or record.get("enabled") is not True:
        return None
    values = record.get("values") or {}
    if not isinstance(values, dict):
        return None
    out = {
        "month_card_expiry": str(values.get("month_card_expiry") or "").strip(),
        "enable_monthly_switch": bool(values.get("enable_monthly_switch", True)),
    }
    out.update(monthly_settings_from_values(values))
    return out


def run_due(now=None, dry_run=False, only_config_id=None):
    results = []
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    config_ids = []
    try:
        config_ids = sorted(p.name for p in CONFIG_ROOT.iterdir() if p.is_dir())
    except OSError:
        config_ids = []
    if not config_ids:
        config_ids = sorted(p.stem for p in STATE_DIR.glob("*.json"))
    for config_id in config_ids:
        if only_config_id and config_id != only_config_id:
            continue
        try:
            settings = _settings_from_plugins_json(config_id)
        except Exception:
            settings = None
        if not settings:
            continue
        try:
            ensure_schedule_migration(config_id)
            lines = apply_scheduled(config_id, settings, now=now, dry_run=dry_run)
        except Exception as exc:  # keep going for other profiles
            lines = ["ERROR: %s" % exc]
        if lines:
            results.append({"config_id": config_id, "lines": lines})
            for line in lines:
                write_log("%s: %s" % (config_id, line))
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description="BAAS_Tauri scheduled settings runner")
    parser.add_argument("--due", action="store_true", help="apply due scheduled changes once")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--config-id")
    args = parser.parse_args(argv)
    if not args.due:
        parser.print_help()
        return 2
    results = run_due(dry_run=args.dry_run, only_config_id=args.config_id)
    for item in results:
        print(item["config_id"] + ": " + " | ".join(item["lines"]))
    if not results:
        print("nothing due")
    return 0


if __name__ == "__main__":
    sys.exit(main())

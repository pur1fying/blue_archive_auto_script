"""Compute entry points for the baas.scheduled-settings plugin.

Each action is a plain function(context, inputs) returning JSON-serialisable
data. The host runs this in a disposable worker process; the real work lives in
scheduled_settings.py (shared with the Windows scheduled-task CLI).

The main UI (月卡时间段 / 待执行计划 / 体力方案 / 执行记录) is driven by the
host's power_plan_* commands -> service/api/power_plans.py, which imports
scheduled_settings.py too. Actions below are the utility buttons only.
"""
from __future__ import annotations

import sys

try:  # imported as part of the plugin package by the BAAS_Tauri worker
    from . import scheduled_settings as core
except ImportError:  # pragma: no cover - standalone import for quick tests
    import scheduled_settings as core


def _settings(context):
    return dict((context or {}).get("settings") or {})


def _fail(exc):
    return {"ok": False, "summary": str(exc), "error": str(exc)}


def install_task(context, inputs):
    """Create/update the native scheduled task (Windows Task Scheduler / cron / systemd user timer / launchd)."""
    try:
        config_id = str((context or {}).get("config_id") or "").strip()
        state = core.sync_settings(config_id, _settings(context)) if config_id else None
        info = core.install_scheduled_task(5, python_exe=sys.executable)
        if state is not None:
            state["task"] = info
            core.save_state(config_id, state)
        return {"ok": True, "summary": "已写入定时任务（%s，每 %s 分钟）：%s" % (
            info.get("scheduler") or info.get("platform") or "scheduler",
            info["interval_minutes"], info.get("output", "")), **info}
    except Exception as exc:
        return _fail(exc)


def check_due(context, inputs):
    """Run the same due check the scheduled task runs."""
    try:
        config_id = str((context or {}).get("config_id") or "").strip()
        if config_id:
            core.sync_settings(config_id, _settings(context))
        results = core.run_due()
        lines = ["%s: %s" % (item["config_id"], "；".join(item["lines"])) for item in results]
        return {"ok": True, "summary": "；".join(lines) or "当前没有到期的切换", "results": results}
    except Exception as exc:
        return _fail(exc)

"""Runtime config coercion and server-reset daily config refresh helpers."""

import copy
import time
from dataclasses import fields
from datetime import datetime


def _is_float(text: str) -> bool:
    """Return True if ``text`` parses as a floating-point number."""
    try:
        float(text)
        return True
    except ValueError:
        return False


def sync_create_priority(baas) -> None:
    """Keep craft priority lists aligned with the static defaults for the active server."""
    for phase in range(1, 4):
        key = f'createPriority_phase{phase}'
        current_priority = baas.config_set.get(key)
        default_priority = baas.static_config.create_default_priority[baas.config_set.server_mode][f'phase{phase}']
        merged = [item for item in current_priority if item in default_priority]
        merged.extend(item for item in default_priority if item not in merged)
        baas.config_set.set(key, merged)


def init_runtime_config(baas) -> bool:
    """Build ``baas.config`` with normalized create priorities and numeric string coercion."""
    try:
        sync_create_priority(baas)
        baas.config = copy.deepcopy(baas.config_set.config)
        for field in fields(baas.config):
            value = getattr(baas.config, field.name)
            # Telegram IDs are strings; signed/large IDs must not become lossy floats.
            if type(value) is not str or field.name == 'push_telegram_chat_id':
                continue
            if value.isdigit():
                setattr(baas.config, field.name, int(value))
            elif _is_float(value):
                setattr(baas.config, field.name, float(value))
        return True
    except Exception as exc:
        baas.logger.error('Config initialization failed')
        baas.logger.error(str(exc))
        return False


def _refresh_sweep_tasks(baas, source_attr: str, target_attr: str, is_normal: bool) -> None:
    """Re-parse configured mainline or hard sweep priorities into unfinished task queues."""
    from module.explore_tasks.sweep_task import read_task

    raw_tasks = getattr(baas.config, source_attr)
    if isinstance(raw_tasks, str):
        raw_tasks = raw_tasks.split(',')
    parsed = []
    for entry in raw_tasks:
        try:
            parsed.append(read_task(entry, is_normal))
        except Exception as exc:
            baas.logger.error(str(exc))
    setattr(baas.config, target_attr, parsed)
    baas.config_set.set(target_attr, parsed)


def daily_config_refresh(baas) -> None:
    """Reset daily craft and sweep queues when crossing the server's daily reset hour."""
    now = datetime.now()
    last_refresh = datetime.fromtimestamp(baas.config.last_refresh_config_time)
    daily_reset = 4 - (baas.server in ('JP', 'Global'))
    same_reset_day = (
        now.year == last_refresh.year
        and now.month == last_refresh.month
        and now.day == last_refresh.day
        and ((now.hour < daily_reset) == (last_refresh.hour < daily_reset))
    )
    if same_reset_day:
        return

    now_ts = time.time()
    baas.config.last_refresh_config_time = now_ts
    baas.config_set.set('last_refresh_config_time', now_ts)

    baas.config.alreadyCreateTime = 0
    baas.config_set.set('alreadyCreateTime', 0)
    baas.config_set.config.alreadyCreateTime = 0

    _refresh_sweep_tasks(baas, 'mainlinePriority', 'unfinished_normal_tasks', True)
    _refresh_sweep_tasks(baas, 'hardPriority', 'unfinished_hard_tasks', False)
    baas.logger.info('daily config refreshed')

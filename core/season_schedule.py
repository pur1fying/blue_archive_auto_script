"""Shared cross-season timestamp parsing, scheduling, and state-persistence helpers.

Used by seasonal tasks (e.g. Total Assault and Final Restriction Release) so
timezone normalization, cross-year rollover, last-day detection, wakeup timing,
and structured Logger.section/Logger.kv formatting stay consistent.
"""
from datetime import datetime, timedelta, timezone
import math
import re

SERVER_TZ_HOURS = {
    "CN": 8,
    "JP": 9,
    "Global": None,
}
# Daily reset occurs at 04:00 UTC+8 on CN and 04:00 UTC+9 (19:00 UTC) on JP/Global.
SERVER_RESET_TZ_HOURS = {
    "CN": 8,
    "JP": 9,
    "Global": 9,
}

DEFAULT_CROSS_YEAR_THRESHOLD = timedelta(days=7)
DEFAULT_SAME_DAY_RETRY_DELTA = timedelta(hours=1)
DEFAULT_MAX_NEXT_SEASON_WAIT = timedelta(days=60)
_BANNER_WIDTH = 48
_KV_KEY_WIDTH = 20


def log_section(baas, title: str) -> None:
    """Emit a fixed-width centered section banner via Logger.section (with fallback)."""
    logger = baas.logger
    section_fn = getattr(logger, "section", None)
    if callable(section_fn):
        section_fn(title)
    else:
        logger.info(f" {title} ".center(_BANNER_WIDTH, "-"))


def log_kv(baas, key: str, value, level: str = "info") -> None:
    """Emit a 20-char left-aligned key-value line at info/warning/error level."""
    logger = baas.logger
    if level == "info":
        kv_fn = getattr(logger, "kv", None)
        if callable(kv_fn):
            kv_fn(key, value)
            return
    width = getattr(logger, "KV_KEY_WIDTH", _KV_KEY_WIDTH)
    msg = f"{key:<{width}} : {value}"
    getattr(logger, level, logger.info)(msg)


def format_duration(seconds: int) -> str:
    """Format a positive duration in seconds into a compact human-readable label."""
    total = max(0, int(seconds))
    if total < 60:
        return f"{total}s"
    total_mins = (total + 30) // 60
    hours, mins = divmod(total_mins, 60)
    if hours >= 48:
        days, rem_hours = divmod(hours, 24)
        return f"{days}d {rem_hours}h" if rem_hours else f"{days}d"
    if hours > 0:
        return f"{hours}h {mins}m" if mins else f"{hours}h"
    return f"{mins}m"


def ensure_aware_now(now=None) -> datetime:
    """Return a timezone-aware datetime in the local timezone."""
    if now is None:
        return datetime.now().astimezone()
    if now.tzinfo is not None:
        return now
    return now.replace(tzinfo=datetime.now().astimezone().tzinfo)


def server_tz(server: str, local_tz=None):
    """Return the display timezone for a server (Global uses the client local timezone)."""
    hours = SERVER_TZ_HOURS.get(server)
    if hours is not None:
        return timezone(timedelta(hours=hours))
    return local_tz or datetime.now().astimezone().tzinfo


def safe_dt(year: int, month: int, day: int, hour: int = 0, minute: int = 0, tz=None, clamp_feb29: bool = False):
    """Construct a datetime safely, optionally clamping Feb 29 to Feb 28 in non-leap years."""
    try:
        return datetime(year, month, day, hour, minute, 0, tzinfo=tz)
    except ValueError:
        if clamp_feb29 and month == 2 and day == 29:
            return datetime(year, 2, 28, hour, minute, 0, tzinfo=tz)
        return None


def parse_mdhm(text: str):
    """Parse the first MM/DD HH:MM (or MM-DD HH:MM) token, returning ((m, d, hh, mm), end_pos) or None."""
    m = re.search(r"(\d{1,2})\s*[/-]\s*(\d{1,2})\s+(\d{1,2})\s*:\s*(\d{2})", text or "")
    if not m:
        return None
    parts = tuple(int(m.group(i)) for i in range(1, 5))
    valid = 1 <= parts[0] <= 12 and 1 <= parts[1] <= 31 and 0 <= parts[2] <= 23 and 0 <= parts[3] <= 59
    return (parts, m.end()) if valid else None


def parse_mdhm_all(text: str) -> list:
    """Extract all (month, day, hour, minute) tuples from a combined period string.

    Prefers exact 2-digit zero-padded matching first so dropped spaces between date and
    time (e.g. '11/2714:00' or '11-1110:00') parse reliably.
    """
    raw = text or ""
    matches = re.findall(r"(\d{2})\s*[/-]\s*(\d{2})\s*(\d{2})\s*:\s*(\d{2})", raw)
    if len(matches) < 2:
        matches = re.findall(r"(\d{1,2})\s*[/-]\s*(\d{1,2})\s+(\d{1,2})\s*:\s*(\d{2})", raw)
    parsed = []
    for grp in matches:
        parts = tuple(int(v) for v in grp)
        if 1 <= parts[0] <= 12 and 1 <= parts[1] <= 31 and 0 <= parts[2] <= 23 and 0 <= parts[3] <= 59:
            parsed.append(parts)
    return parsed


def parse_md(text: str):
    """Parse the first valid (month, day) token from MM/DD or MM-DD text, or None."""
    m = re.search(r"(\d{1,2})\s*[/-]\s*(\d{1,2})", text or "")
    if not m:
        return None
    month, day = int(m.group(1)), int(m.group(2))
    return (month, day) if safe_dt(2024, month, day) is not None else None


def resolve_season_period(start_parts, end_parts, server: str, now=None):
    """Resolve (sm, sd, shh, smm) and (em, ed, ehh, emm) into local-tz (start_dt, end_dt)."""
    now_aware = ensure_aware_now(now)
    local_tz = now_aware.tzinfo
    srv_tz = server_tz(server, local_tz)
    now_srv = now_aware.astimezone(srv_tz)
    y = now_srv.year

    s_dt = safe_dt(y, *start_parts, tz=srv_tz)
    e_dt = safe_dt(y, *end_parts, tz=srv_tz)
    if s_dt and e_dt and e_dt < s_dt:
        # Pick the closer of (y..y+1) and (y-1..y) so pre-start cross-year dates do not shift back.
        if (s_dt - now_srv) < (now_srv - e_dt):
            e_dt = safe_dt(y + 1, *end_parts, tz=srv_tz, clamp_feb29=True)
        else:
            s_dt = safe_dt(y - 1, *start_parts, tz=srv_tz, clamp_feb29=True)
    if not s_dt or not e_dt or e_dt <= s_dt:
        return None
    return (s_dt.astimezone(local_tz), e_dt.astimezone(local_tz))


def parse_season_period(start_text: str, end_text: str, server: str, now=None):
    """Parse two separate start/end OCR strings into local timezone-aware (start_dt, end_dt)."""
    s_hit, e_hit = parse_mdhm(start_text), parse_mdhm(end_text)
    if not s_hit or not e_hit:
        return None
    return resolve_season_period(s_hit[0], e_hit[0], server, now=now)


def parse_season_period_from_text(text: str, server: str, now=None):
    """Parse a single combined 'start ~ end' OCR string into local timezone-aware (start_dt, end_dt)."""
    hits = parse_mdhm_all(text)
    if len(hits) < 2:
        return None
    return resolve_season_period(hits[0], hits[1], server, now=now)


def is_last_season_day(end_dt, server: str, now=None, reset_hour: int = 4) -> bool:
    """Return True iff the next server daily reset is at or after end_dt."""
    if end_dt is None:
        return False
    now_aware = ensure_aware_now(now)
    srv_tz = server_tz(server, now_aware.tzinfo)
    end_aware = end_dt if end_dt.tzinfo is not None else end_dt.replace(tzinfo=srv_tz)
    reset_hours = SERVER_RESET_TZ_HOURS.get(server)
    reset_tz = timezone(timedelta(hours=reset_hours)) if reset_hours is not None else srv_tz
    now_reset = now_aware.astimezone(reset_tz)
    next_reset = now_reset.replace(hour=reset_hour, minute=0, second=0, microsecond=0)
    if next_reset <= now_reset:
        next_reset += timedelta(days=1)
    return next_reset >= end_aware.astimezone(reset_tz)


def resolve_next_season_open_dt(
    next_md,
    server: str,
    open_hour: int,
    now=None,
    cross_year_threshold: timedelta = DEFAULT_CROSS_YEAR_THRESHOLD,
    retry_delta: timedelta = DEFAULT_SAME_DAY_RETRY_DELTA,
    max_wait: timedelta = DEFAULT_MAX_NEXT_SEASON_WAIT,
):
    """Resolve a yearless (month, day) into local next-season opening datetime.

    Applies a 7-day cross-year threshold (rolling +1 year when past by more than the
    threshold, or retrying after retry_delta on opening day / extended maintenance)
    and rejects waits exceeding max_wait to guard against OCR misreads.
    """
    if next_md is None:
        return None
    try:
        month, day = int(next_md[0]), int(next_md[1])
    except (TypeError, ValueError, IndexError):
        return None
    if safe_dt(2024, month, day) is None:
        return None

    now_aware = ensure_aware_now(now)
    local_tz = now_aware.tzinfo
    srv_tz = server_tz(server, local_tz)
    now_srv = now_aware.astimezone(srv_tz)

    cand = safe_dt(now_srv.year, month, day, open_hour, 0, tz=srv_tz)
    if cand is None or (cand <= now_srv and (now_srv - cand) > cross_year_threshold):
        nxt = safe_dt(now_srv.year + 1, month, day, open_hour, 0, tz=srv_tz, clamp_feb29=True)
        if nxt is None or (max_wait is not None and (nxt - now_srv) > max_wait):
            return None
        return nxt.astimezone(local_tz)
    if cand <= now_srv:
        return (now_aware + retry_delta).astimezone(local_tz)
    prev = safe_dt(now_srv.year - 1, month, day, open_hour, 0, tz=srv_tz, clamp_feb29=True)
    if prev and timedelta(0) <= (now_srv - prev) <= cross_year_threshold:
        return (now_aware + retry_delta).astimezone(local_tz)
    if max_wait is not None and (cand - now_srv) > max_wait:
        return None
    return cand.astimezone(local_tz)


def schedule_next_wakeup(baas, target_dt, label: str, now=None, min_seconds: int = 60) -> int:
    """Set baas.next_time from target_dt (or 0 for default daily schedule) and log Next Wakeup."""
    if target_dt is None:
        baas.next_time = 0
        log_kv(baas, "Next Wakeup", f"Daily reset [{label}]")
        return 0
    now_aware = ensure_aware_now(now)
    target_aware = target_dt if target_dt.tzinfo is not None else target_dt.replace(tzinfo=now_aware.tzinfo)
    delay = max(min_seconds, math.ceil((target_aware - now_aware).total_seconds()))
    baas.next_time = delay
    local_target = target_aware.astimezone(now_aware.tzinfo)
    log_kv(baas, "Next Wakeup", f"{local_target.strftime('%Y-%m-%d %H:%M')} (+{format_duration(delay)}) [{label}]")
    return delay


def update_config_state(baas, key: str, defaults: dict = None, **updates) -> dict:
    """Merge updates into a persisted config dict and write back via config_set.set()."""
    cfg = getattr(baas, "config", None)
    raw = getattr(cfg, key, None) if cfg is not None else None
    base = dict(defaults) if defaults is not None else {}
    if isinstance(raw, dict):
        base.update(raw)
    if defaults is not None:
        base.update({k: v for k, v in updates.items() if k in defaults})
    else:
        base.update(updates)
    if cfg is not None:
        try:
            setattr(cfg, key, base)
        except Exception:
            pass
    cfg_set = getattr(baas, "config_set", None)
    if cfg_set is not None and hasattr(cfg_set, "set"):
        try:
            cfg_set.set(key, base)
        except Exception as e:
            log_kv(baas, "Config Persist", f"Failed to save {key}: {e}", level="warning")
    return base


def retry_samples(baas, attempts: int = 3):
    """Yield attempt indices, refreshing the screenshot before each retry."""
    for attempt in range(attempts):
        if attempt > 0:
            baas.update_screenshot_array()
        yield attempt


def retry_ocr_parse(baas, reader, parser, attempts: int = 3):
    """Run reader() + parser(raw) across up to attempts frames, returning (parsed_or_None, last_raw)."""
    last_raw = None
    for _ in retry_samples(baas, attempts):
        last_raw = reader()
        parsed = parser(last_raw)
        if parsed is not None:
            return parsed, last_raw
    return None, last_raw

"""Keep per-profile lesson counts and reward tiers tied to the same region names."""

LEVELS = ("primary", "normal", "advanced", "superior")

# The last CN layout shipped before profiles recorded names. Never infer this
# order from a prefix of the live catalog: new regions may appear in the middle.
LEGACY_CN_REGIONS = (
    "沙勒业务区", "沙勒生活区", "歌赫娜中央区", "阿拜多斯高等学院", "千禧年学习区",
    "崔尼蒂广场区", "红冬联邦学院", "百鬼夜行中心", "D.U.白鸟区", "山海经中央特区", "春叶原",
)


def lesson_catalog(regions, server):
    """Global clients share one ordering regardless of the OCR language."""
    return regions.get("Global_en-us" if server == "Global" else server, [])


def initialize_lesson_catalog(data, current):
    """Backfill known layouts only. A saved snapshot must survive any later change."""
    if not current or data.get("lesson_region_catalog") != []:
        return
    times = data["lesson_times"]
    tiers = data["lesson_each_region_object_priority"]
    if not isinstance(times, list) or not isinstance(tiers, list):
        return

    # The old CN default also had eleven tier rows but just six counts.
    old_size = len(LEGACY_CN_REGIONS)
    if data["server"] in ("官服", "B服") and (
        len(times) == old_size or (len(times) < old_size and len(tiers) == old_size)
    ):
        data["lesson_region_catalog"] = list(LEGACY_CN_REGIONS)
        return

    # The original default scheduled only the first six areas. Missing counts
    # did not consume tickets, so materialize them as zero, never one.
    if times in ([], [1] * 6) and all(row == list(LEVELS) for row in tiers):
        data["lesson_times"] = (times + [0] * len(current))[:len(current)]
        data["lesson_each_region_object_priority"] = [list(LEVELS) for _ in current]
    elif len(times) != len(current) or len(tiers) > len(current):
        return
    else:
        tiers.extend(list(LEVELS) for _ in range(len(current) - len(tiers)))
    data["lesson_region_catalog"] = list(current)


def lesson_needs_review(snapshot, times, tiers, current):
    """Reject stale or malformed positional settings before spending any tickets."""
    return (
        not current or snapshot != current
        or not isinstance(times, list) or len(times) != len(current)
        or not isinstance(tiers, list) or len(tiers) != len(current)
        or any(type(count) is not int or not 0 <= count <= 99 for count in times)
        or any(not isinstance(row, list) or any(level not in LEVELS for level in row) for row in tiers)
    )


def refresh_lesson_settings(baas) -> bool:
    """Read one saved revision, including confirmations made while the scheduler ran."""
    try:
        latest = baas.config_set.read_snapshot()
    except (OSError, ValueError, TypeError) as exc:
        baas.logger.warning(f"Skipping lessons: could not read the saved settings ({exc}).")
        return False
    if latest.server != baas.config.server or baas.config_set.get_server_mode(latest.server) != baas.server:
        baas.logger.warning("Skipping lessons: the profile server changed. Restart the scheduler first.")
        return False
    regions = baas.static_config.lesson_region_name
    current = lesson_catalog(regions, baas.server)
    if lesson_needs_review(latest.lesson_region_catalog, latest.lesson_times,
                           latest.lesson_each_region_object_priority, current):
        baas.logger.warning("Skipping lessons: review the region list in lesson settings before running.")
        return False
    if len(regions.get(baas.identifier, [])) != len(current):
        baas.logger.warning("Skipping lessons: the localized region list is incomplete.")
        return False
    for key in ("lesson_region_catalog", "lesson_times", "lesson_each_region_object_priority",
                "lesson_enableInviteFavorStudent", "lesson_favorStudent", "lesson_relationship_first",
                "purchase_lesson_ticket_times"):
        setattr(baas.config, key, getattr(latest, key))
    return True

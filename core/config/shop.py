"""Shop selection invariants shared by profile initialization and purchase tasks."""

SHOP_CONFIG_SPECS = (
    ("TacticalChallengeShopList", "TacticalChallengeShopCatalog", "tactical_challenge_shop_price_list"),
    ("CommonShopList", "CommonShopCatalog", "common_shop_price_list"),
)


def refresh_shop_settings(baas) -> bool:
    """Pick up a confirmation made after scheduler startup, only at a shop task boundary."""
    try:
        latest = baas.config_set.read_snapshot()
    except (OSError, ValueError, TypeError) as exc:
        baas.logger.warning(f"Skipping shop: could not read the saved purchase list ({exc}).")
        return False
    if latest.server != baas.config.server or baas.config_set.get_server_mode(latest.server) != baas.server:
        baas.logger.warning("Skipping shop: the profile server changed. Restart the scheduler first.")
        return False
    for list_key, catalog_key, _ in SHOP_CONFIG_SPECS:
        setattr(baas.config, list_key, getattr(latest, list_key))
        setattr(baas.config, catalog_key, getattr(latest, catalog_key))
    baas.config.CommonShopRefreshTime = latest.CommonShopRefreshTime
    baas.config.TacticalChallengeShopRefreshTime = latest.TacticalChallengeShopRefreshTime
    return True


def shop_needs_review(selection, snapshot, current) -> bool:
    """An empty selection is safe to resize. Never guess a selected item's new index."""
    if not isinstance(selection, list) or all(value == 0 for value in selection):
        return False
    return (
        not current
        or len(selection) != len(current)
        or any(type(value) not in (int, float) or value not in (0, 1) for value in selection)
        or (isinstance(snapshot, list) and len(snapshot) > 0 and snapshot != current)
    )

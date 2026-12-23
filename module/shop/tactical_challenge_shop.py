import time

from core import picture
from core.config.shop import refresh_shop_settings
from module.shop.shop_utils import buy, can_buy, get_purchase_state, goto_shop_by_name, refresh_count, to_common_shop


def implement(self) -> bool:
    if not refresh_shop_settings(self):
        return True
    buy_list = self.config.TacticalChallengeShopList
    price = self.static_config.tactical_challenge_shop_price_list.get(self.server)
    if not can_buy(self, "tactical challenge shop", buy_list, self.config.TacticalChallengeShopCatalog, price):
        return True
    self.to_main_page()
    to_common_shop(self, True)
    shop_name_idx = {
        "CN": 5,
        "Global": 5,
        "JP": 6
    }
    goto_shop_by_name(self, shop_name_idx[self.server])
    tactical_challenge_assets = get_tactical_challenge_assets(self)
    asset_required = sum(row[1] for selected, row in zip(buy_list, price) if selected)
    refresh_time = refresh_count(self.config.TacticalChallengeShopRefreshTime)
    refresh_price = [10, 10, 10]
    for i in range(0, refresh_time + 1):
        self.logger.info("Assets Required : " + str(asset_required))
        if asset_required > tactical_challenge_assets:
            self.logger.info("Inadequate Assets For Buying.")
            return True
        if not buy(self, buy_list, shop_type="tactical_challenge_shop"):
            return True

        state = get_purchase_state(self)
        if state == "shop_purchase-available":
            self.logger.info("-- Purchase available --")
            img_possibles = {
                "shop_menu": (1163, 659),
            }
            img_ends = "shop_purchase-notice1"
            picture.co_detect(self, None, None, img_ends, img_possibles, True)
            img_possibles = {
                "shop_purchase-notice1": (754, 581),
            }
            rgb_ends = "reward_acquired"
            img_ends = "main_page_full-notice"
            picture.co_detect(self, rgb_ends, None, img_ends, img_possibles, True)
            to_shop_menu(self)
            tactical_challenge_assets = get_tactical_challenge_assets(self)
        elif state == "shop_purchase-unavailable":
            self.logger.info("-- Purchase Unavailable --")
            return True
        elif state == "shop_refresh-button-appear":
            self.logger.warning("Refresh Button Detected, assume item purchased previously.")
        self.latest_img_array = self.get_screenshot_array()
        if i != refresh_time:
            if tactical_challenge_assets >= refresh_price[i] + asset_required:
                self.logger.info("Refresh and purchase assets adequate.")
                if not to_refresh(self):
                    self.logger.info("refresh Times inadequate")
                    return True
                confirm_refresh(self)
                tactical_challenge_assets = wait_refresh_complete(
                    self,
                    tactical_challenge_assets,
                    refresh_price[i]
                )
                if tactical_challenge_assets is None:
                    return True
    return True


def confirm_refresh(self):
    img_possibles = {
        "shop_refresh-notice": (767, 468),
    }
    img_ends = "shop_menu"
    picture.co_detect(self, None, None, img_ends, img_possibles, True)


def wait_refresh_complete(self, previous_assets, refresh_cost, timeout=10):
    expected_assets = previous_assets - refresh_cost
    latest_assets = previous_assets
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        self.update_screenshot_array()
        latest_assets = get_tactical_challenge_assets(self)
        if latest_assets == expected_assets:
            self.logger.info(
                "Tactical challenge shop refresh completed. "
                f"Assets: {previous_assets} -> {latest_assets}"
            )
            return latest_assets

    self.logger.error(
        "Tactical challenge shop refresh did not complete in time. "
        f"Previous assets: {previous_assets}, expected assets: {expected_assets}, "
        f"last recognized assets: {latest_assets}"
    )
    return None


def to_shop_menu(self):
    rgb_possibles = {
        "reward_acquired": (640, 89),
    }
    img_possibles = {
        'main_page_full-notice': (887, 165),
        "main_page_insufficient-inventory-space": (910, 138),
    }
    img_ends = "shop_menu"
    picture.co_detect(self, None, rgb_possibles, img_ends, img_possibles, True)


def to_refresh(self):
    img_ends = [
        "shop_refresh-notice",
        "shop_refresh-unavailable-notice"
    ]
    img_possibles = {
        "shop_menu": (1160, 664)
    }
    img_pop_ups = {
        'main_page_full-notice': (887, 165),
        "main_page_insufficient-inventory-space": (910, 138),
    }
    res = picture.co_detect(self, None, None, img_ends, img_possibles, True, pop_ups_img_reactions=img_pop_ups)
    if res == "shop_refresh-notice":
        return True
    return False


def get_tactical_challenge_assets(self):
    ret = self.ocr.recognize_int(
        baas=self,
        region=(751, 68, 884, 98),
        log_info="Tactical Challenge Assets"
    )
    data = {
        "count": ret,
        "time": time.time()
    }
    self.config_set.set("tactical_challenge_coin", data)
    return ret



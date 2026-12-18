from core import picture
from core.config.shop import refresh_shop_settings
from module.shop.shop_utils import buy, can_buy, get_purchase_state, refresh_count, to_common_shop


def implement(self) -> bool:
    if not refresh_shop_settings(self):
        return True
    buy_list = self.config.CommonShopList
    price = self.static_config.common_shop_price_list.get(self.server)
    if not can_buy(self, "common shop", buy_list, self.config.CommonShopCatalog, price):
        return True
    self.to_main_page()
    to_common_shop(self, True)
    assets = {
        "creditpoints": self.get_creditpoints(),
        "pyroxene": self.get_pyroxene(),
    }
    asset_required = calculate_one_time_assets(self, buy_list, price)
    refresh_time = refresh_count(self.config.CommonShopRefreshTime)
    refresh_price = [40, 60, 80]
    for i in range(0, refresh_time + 1):
        if (asset_required["creditpoints"] > assets['creditpoints'] != -1 or
                asset_required["pyroxene"] > assets['pyroxene'] != -1):
            self.logger.info("INADEQUATE assets for BUYING")
            return True
        if not buy(self, buy_list):
            return True

        state = get_purchase_state(self)
        if state == "shop_purchase-available":
            self.logger.info("-- Purchase available --")
            img_possibles = {
                "shop_menu": (1163, 659),
            }
            img_ends = [
                "shop_purchase-notice1",
                "shop_purchase-notice2",
            ]
            picture.co_detect(self, None, None, img_ends, img_possibles, True)
            img_possibles = {
                "shop_purchase-notice1": (754, 581),
            }
            rgb_ends = "reward_acquired"
            img_ends = "main_page_full-notice"
            picture.co_detect(self, rgb_ends, None, img_ends, img_possibles, True)
            assets = calculate_left_assets(self, assets, asset_required)
            to_common_shop(self)
        elif state == "shop_purchase-unavailable":
            self.logger.info("Purchase Unavailable")
            return True
        elif state == "shop_refresh-button-appear":
            self.logger.warning("Refresh Button Detected, assume item purchased previously.")
        if i != refresh_time:
            if assets['pyroxene'] != -1 and assets['pyroxene'] > refresh_price[i]:
                self.logger.info("Refresh assets adequate")
                if not to_refresh(self):
                    self.logger.info("refresh Times inadequate")
                    return True
                assets = calculate_left_assets(self, assets, {"creditpoints": 0, "pyroxene": refresh_price[i]})
                self.click(767, 468, wait_over=True, duration=0.5)
                to_common_shop(self)

    return True



def calculate_left_assets(self, assets, asset_required):
    if assets['creditpoints'] != -1 and asset_required["creditpoints"] > 0:
        assets['creditpoints'] = assets['creditpoints'] - asset_required["creditpoints"]
        self.logger.info("left creditpoints : " + str(assets['creditpoints']))
    if assets['pyroxene'] != -1 and asset_required["pyroxene"] > 0:
        assets['pyroxene'] = assets['pyroxene'] - asset_required["pyroxene"]
        self.logger.info("left pyroxene : " + str(assets['pyroxene']))
    return assets


def to_refresh(self):
    img_ends = [
        "shop_refresh-notice",
        "shop_refresh-unavailable-notice",
    ]
    img_possibles = {"shop_menu": (1160, 664)}
    if picture.co_detect(self, None, None, img_ends, img_possibles, True) == "shop_refresh_guide":
        return False
    return True


def calculate_one_time_assets(self, buy_list, price):
    res = {
        "creditpoints": 0,
        "pyroxene": 0,
    }
    for selected, (_, cost, currency) in zip(buy_list, price):
        if selected:
            res[currency] += cost
    if res["creditpoints"] > 0:
        self.logger.info("one time needed creditpoints : " + str(res["creditpoints"]))
    if res["pyroxene"] > 0:
        self.logger.info("one time needed pyroxene : " + str(res["pyroxene"]))
    return res

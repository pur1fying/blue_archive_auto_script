from core import picture
from core.picture import GAME_ONE_TIME_POP_UPS


FREE_AP_AVAILABLE = "main_page_purchase-pyroxenes-daily-free-purchasable"
FREE_AP_SOLD_OUT = "main_page_purchase-pyroxenes-daily-free-non-purchasable"


def implement(self):
    self.to_main_page()
    to_purchase_pyroxenes_menu(self)
    if self.server in ("JP", "Global"):
        to_daily_free_product(self)
    else:
        to_purchase_type(self, "package")
    if detect_free_power_availability(self):
        collect_daily_free_power(self)
    else:
        self.logger.info("Daily Free Power Already Collected.")

    return_to_main_page(self)
    return True


def collect_daily_free_power(self):
    self.logger.info("Collect Daily Free Power.")

    free_package_position = (385, 423) if self.server in ("JP", "Global") else (385, 479)
    confirm_position = (765, 594) if self.server == "Global" else (749, 571)
    img_possibles = {
        "main_page_purchase-pyroxenes-confirm-purchase-notice": confirm_position,
        FREE_AP_AVAILABLE: free_package_position,
    }
    img_ends = ["main_page_full-notice"]
    if self.server == "CN":
        # The CN template includes the remaining purchase count on the package card.
        img_ends.append(FREE_AP_SOLD_OUT)
    result = picture.co_detect(self, "reward_acquired", None, img_ends, img_possibles, skip_first_screenshot=True)
    if result == "reward_acquired":
        self.logger.info("Get 10 AP")
    elif result == FREE_AP_SOLD_OUT:
        self.logger.info("Daily Free Power package is sold out.")
    return result


def return_to_main_page(self):
    back_position = (52, 38) if self.server in ("JP", "Global") else (1011, 114)
    img_possibles = {
        "main_page_purchase-pyroxenes-menu": back_position,
        "main_page_full-notice": (887, 165)
    }
    rgb_possibles = {
        "reward_acquired": (640, 180)
    }
    rgb_ends = "main_page"
    picture.co_detect(self, rgb_ends, rgb_possibles, None, img_possibles, skip_first_screenshot=True)

def to_purchase_pyroxenes_menu(self):
    img_possibles = GAME_ONE_TIME_POP_UPS[self.server]
    rgb_possibles = {
        "main_page": (982, 28)
    }
    img_ends = "main_page_purchase-pyroxenes-menu"

    picture.co_detect(self, None, rgb_possibles, img_ends, img_possibles, skip_first_screenshot=True)


def to_daily_free_product(self):
    general_selected = [
        "main_page_purchase-pyroxenes-general-selected-2",
    ]
    if self.server == "JP":
        general_selected.insert(0, "main_page_purchase-pyroxenes-general-selected-1")
    picture.co_detect(
        self,
        None,
        None,
        general_selected,
        {"main_page_purchase-pyroxenes-menu": (130, 318)},
        skip_first_screenshot=True,
    )
    if self.server == "JP":
        return
    picture.co_detect(
        self,
        None,
        None,
        "main_page_purchase-pyroxenes-daily-selected",
        {feature: (885, 100) for feature in general_selected},
        skip_first_screenshot=True,
    )

def to_purchase_type(self, tp):
    # position when " limited " exist
    p_1 = {
        "limited": (488, 186),
        "pyroxenes": (750, 186),
        "package": (1000, 186)
    }
    p_1 = p_1[tp]
    # position when " limited " not exist
    p_2 = {
        "pyroxenes": (590, 186),
        "package": (996, 186)
    }
    p_2 = p_2[tp]
    img_ends = {
        "limited": [
            "main_page_purchase-pyroxenes-limited-selected"
        ],
        "pyroxenes": [
            "main_page_purchase-pyroxenes-pyroxenes-selected-1",
            "main_page_purchase-pyroxenes-pyroxenes-selected-2"
        ],
        "package": [
            "main_page_purchase-pyroxenes-package-selected-1",
            "main_page_purchase-pyroxenes-package-selected-2",
            "main_page_purchase-pyroxenes-package-selected-3"
        ]
    }
    img_ends = img_ends[tp]
    img_possibles = {
        "main_page_purchase-pyroxenes-limited-selected": p_1,
        "main_page_purchase-pyroxenes-pyroxenes-selected-1": p_1,
        "main_page_purchase-pyroxenes-package-selected-1":p_1,
        "main_page_purchase-pyroxenes-pyroxenes-selected-2": p_2,
        "main_page_purchase-pyroxenes-package-selected-2": p_2,
        "main_page_purchase-pyroxenes-guide-selected-2": p_2
    }
    for img_end in img_ends:
        img_possibles.pop(img_end, None)
    picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot=True)

def detect_free_power_availability(self):
    img_ends = [FREE_AP_AVAILABLE, FREE_AP_SOLD_OUT]
    ret = picture.co_detect(self, None, None, img_ends, None, skip_first_screenshot=True)
    return ret == FREE_AP_AVAILABLE

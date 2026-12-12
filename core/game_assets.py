"""OCR readers for top-bar in-game resources (AP, Pyroxene, Credit Points)."""

import time

AP_REGIONS = {
    True: {
        'CN': (485, 23, 586, 54),
        'Global': (536, 26, 619, 44),
        'JP': (536, 26, 619, 44),
    },
    False: {
        'CN': (530, 10, 642, 40),
        'Global': (502, 13, 612, 33),
        'JP': (502, 13, 612, 33),
    },
}

PYROXENE_REGIONS = {
    True: {
        'CN': (871, 25, 967, 52),
        'Global': (871, 25, 967, 52),
        'JP': (897, 26, 1008, 44),
    },
    False: {
        'CN': (965, 10, 1070, 40),
        'Global': (961, 10, 1072, 40),
        'JP': (932, 13, 1069, 33),
    },
}

CREDIT_POINTS_REGIONS = {
    True: {
        'CN': (671, 20, 819, 52),
        'Global': (671, 20, 819, 52),
        'JP': (700, 26, 847, 44),
    },
    False: {
        'CN': (745, 10, 912, 40),
        'Global': (741, 10, 912, 40),
        'JP': (714, 13, 859, 33),
    },
}


def get_ap(baas, is_main_page=False) -> int:
    """Read current/max AP via OCR and persist valid readings to config."""
    region = AP_REGIONS[bool(is_main_page)][baas.server]
    ocr_res = baas.ocr.get_region_res(baas, region, 'en-us', 'AP', '0123456789/')
    try:
        count_text, maximum_text = ocr_res.split('/')
        count = int(count_text)
        maximum = int(maximum_text)
        if 0 <= count <= 999 and 0 < maximum <= 999:
            baas.config_set.set('ap', {'count': count, 'max': maximum, 'time': time.time()})
            return count
    except ValueError:
        pass
    baas.logger.warning('Failed to get AP.')
    return 999


def _read_currency_asset(baas, regions, label: str, config_key: str, is_main_page=False) -> int:
    """Read a comma-formatted integer currency via OCR and persist it to config."""
    region = regions[bool(is_main_page)][baas.server]
    ocr_res = baas.ocr.get_region_res(baas, region, 'en-us', label, '0123456789,', 0.2)
    digits = ''.join(ch for ch in ocr_res if ch.isdigit())
    value = int(digits) if digits else 0
    baas.config_set.set(config_key, {'count': value, 'time': time.time()})
    return value


def get_pyroxene(baas, is_main_page=False) -> int:
    """Read current Pyroxene count via OCR and persist it to config."""
    return _read_currency_asset(baas, PYROXENE_REGIONS, 'Pyroxene', 'pyroxene', is_main_page)


def get_creditpoints(baas, is_main_page=False) -> int:
    """Read current Credit Points via OCR and persist it to config."""
    return _read_currency_asset(baas, CREDIT_POINTS_REGIONS, 'Credit Points', 'creditpoints', is_main_page)

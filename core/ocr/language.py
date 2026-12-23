"""Game client OCR language detection across PC and Android platforms."""

import json
import os

from core import utils

SUPPORTED_GLOBAL_LANGUAGES = {
    'Kr': 'ko-kr',
    'En': 'en-us',
    'Tw': 'zh-tw',
}


def _read_device_option_language(path: str) -> str:
    """Parse the Global server ``DeviceOption`` JSON file and return its OCR language."""
    with open(path, 'r', encoding='utf-8') as f:
        game_lan = json.load(f)['Language']
    if game_lan in SUPPORTED_GLOBAL_LANGUAGES:
        return SUPPORTED_GLOBAL_LANGUAGES[game_lan]
    raise Exception('Global Server Invalid Language : ' + game_lan + '.')


def _detect_host_language() -> str:
    """Read the Global Steam client's local ``DeviceOption`` language."""
    path = os.path.join(
        os.getenv('LOCALAPPDATA'), '..', 'LocalLow', 'Nexon Games', 'Blue Archive', 'DeviceOption'
    )
    if not os.path.exists(path):
        raise Exception('Local DeviceOption not found : ' + path)
    return _read_device_option_language(path)


def _detect_global_adb_language(baas) -> str:
    """Pull ``DeviceOption`` over ADB for a desktop-managed Android Global client."""
    basic_path = baas.u2._adb_device.shell('echo $EXTERNAL_STORAGE').strip()
    src = '/'.join([basic_path, 'Android', 'data', baas.package_name, 'files', 'DeviceOption'])
    dst = os.path.basename(baas.config_set.config_dir) + '_DeviceOption.json'
    if os.path.exists(dst):
        os.remove(dst)
    sync = baas.u2._adb_device.sync
    src_file_info = sync.stat(src)
    if src_file_info.mode & 32768 == 0:
        raise Exception('Global Server DeviceOption File not exist.')
    sync.pull_file(src, dst)
    return _read_device_option_language(dst)


def detect_ocr_language(baas) -> None:
    """Populate ``baas.ocr_language`` based on platform, runtime, and game server."""
    if baas.server == 'CN' and baas.is_android_device:
        baas.ocr_language = 'zh-cn'
    elif baas.server == 'JP':
        baas.ocr_language = 'ja-jp'
    elif baas.server == 'Global':
        if not baas.is_android_device:
            baas.ocr_language = _detect_host_language()
        elif utils.is_android_runtime():
            language = os.getenv('BAAS_ANDROID_GLOBAL_OCR_LANGUAGE', 'en-us')
            baas.logger.warning(
                'Android embedded mode cannot pull DeviceOption through adb; use ' + language
            )
            baas.ocr_language = language
        else:
            baas.ocr_language = _detect_global_adb_language(baas)
    else:
        baas.ocr_language = None
    baas.logger.kv('OCR Language', baas.ocr_language)

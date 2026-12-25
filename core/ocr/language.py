"""Game client OCR language detection across PC and Android platforms."""

import json
import os
import shlex

from core import utils

SUPPORTED_GLOBAL_LANGUAGES = {
    'Kr': 'ko-kr',
    'En': 'en-us',
    'Tw': 'zh-tw',
}


def _device_option_language(options: dict) -> str:
    """Map the game's language code to a supported OCR model and template set."""
    code = options.get('Language') if isinstance(options, dict) else None
    if isinstance(code, str) and code in SUPPORTED_GLOBAL_LANGUAGES:
        return SUPPORTED_GLOBAL_LANGUAGES[code]
    raise ValueError('Missing or unsupported Global DeviceOption language')


def _read_device_option_language(path: str) -> str:
    with open(path, 'r', encoding='utf-8') as f:
        return _device_option_language(json.load(f))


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


def _detect_embedded_global_language(baas) -> str:
    """Use the profile override or read DeviceOption through the APK's local bridge."""
    language = getattr(baas.config, 'android_global_ocr_language', 'auto')
    if language in SUPPORTED_GLOBAL_LANGUAGES.values():
        return language
    override = os.getenv('BAAS_ANDROID_GLOBAL_OCR_LANGUAGE', '').strip().lower()
    if override in SUPPORTED_GLOBAL_LANGUAGES.values():
        return override

    path = f'/sdcard/Android/data/{baas.package_name}/files/DeviceOption'
    try:
        output, status = baas.u2.shell('cat ' + shlex.quote(path), timeout=5)
        if status != 0 or not isinstance(output, str):
            raise OSError('DeviceOption read failed')
        return _device_option_language(json.loads(output.lstrip('\ufeff')))
    except (OSError, RuntimeError, ValueError) as exc:
        # Never log the game's settings or the shell response.
        baas.logger.warning(
            f'Cannot detect Global language from DeviceOption ({type(exc).__name__}). '
            'Using en-us. Check the Global game language in Scripts (android_global_ocr_language).'
        )
        return 'en-us'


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
            baas.ocr_language = _detect_embedded_global_language(baas)
        else:
            baas.ocr_language = _detect_global_adb_language(baas)
    else:
        baas.ocr_language = None
    baas.logger.kv('OCR Language', baas.ocr_language)

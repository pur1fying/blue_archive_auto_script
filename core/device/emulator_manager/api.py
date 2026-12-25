"""Dispatch emulator manager calls to the current platform backend."""

import importlib
import platform

_BACKENDS = {
    "Windows": ".windows",
    "Linux": ".linux",
    "Darwin": ".darwin",
}
_backend_name = _BACKENDS.get(platform.system(), ".linux")
_backend = importlib.import_module(_backend_name, __package__)

autosearch = _backend.autosearch
mumu_api_backend = _backend.mumu_api_backend
start_simulator_classic = _backend.start_simulator_classic
stop_simulator_classic = _backend.stop_simulator_classic
process_api = _backend.process_api

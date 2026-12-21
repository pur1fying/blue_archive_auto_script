"""Windows emulator manager backend."""

from .auto_scan_simulator import auto_search_adb_address as autosearch
from .mumu_manager_api import mumu_control_api_backend as mumu_api_backend
from . import process_api
from .start_simulator import start_simulator_classic
from .stop_simulator import stop_simulator_classic

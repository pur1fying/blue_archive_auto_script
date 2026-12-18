"""Start a pre-Darwin backend without editing its installed Python files."""

import importlib.util
from pathlib import Path
import runpy
import sys


def main():
    entry = Path(sys.argv.pop(1)).resolve()
    sys.path.insert(0, str(entry.parent))
    from service.transport import shm_native

    # Packaged legacy launchers get a sibling adapter from the Rust updater.
    # Developers invoking this file directly use the repository's native peer.
    source = Path(__file__).resolve().with_name("shm_macos.py")
    if not source.is_file():
        source = source.parents[2] / "service/transport/shm_macos.py"
    name = "service.transport.shm_macos"
    spec = importlib.util.spec_from_file_location(name, source)
    adapter = importlib.util.module_from_spec(spec)
    sys.modules[name] = adapter
    spec.loader.exec_module(adapter)
    shm_native.SharedMemorySession = adapter.MacSharedMemorySession
    sys.argv[0] = str(entry)
    runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main()

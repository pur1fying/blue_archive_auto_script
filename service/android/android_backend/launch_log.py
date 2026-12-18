"""The service side of the app's per-launch log (see src-tauri/src/launch_log.rs)."""
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time

MAX_BYTES = 100_000_000
HEADROOM = 2_000_000
_NAME = re.compile(r"baas-[0-9]{8}-[0-9]{6}-[0-9]{3}-[a-f0-9]{8}\.log")


def _newest(data, limit):
    if len(data) <= limit:
        return data
    cut = len(data) - limit
    newline = data.find(b"\n", cut - 1, len(data) - 1)
    if newline >= 0:
        return data[newline + 1:]
    while cut < len(data) and data[cut] & 0xC0 == 0x80:
        cut += 1
    return data[cut:]


def _append(path, data, limit=MAX_BYTES, headroom=HEADROOM):
    replace_all = len(data) > limit
    data = _newest(data, limit)
    length = path.stat().st_size
    if not replace_all and length + len(data) <= limit:
        with path.open("ab") as output:
            output.write(data)
        return

    # Compact in bounded memory, leaving the original intact on IO failure.
    keep = 0 if replace_all else limit - len(data) - headroom
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            if keep > 0:
                with path.open("rb") as source:
                    source.seek(length - keep - 1)
                    while True:
                        part = source.readline(65536)
                        if not part or part.endswith(b"\n"):
                            break
                    shutil.copyfileobj(source, output, 65536)
            output.write(data)
            output.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class LaunchLog:
    def __init__(self, files_dir, format_offset):
        self.root = Path(files_dir) / "logs"
        self.format_offset = format_offset
        self.active = None
        self.pending = ""
        self.lock = threading.Lock()

    # Called under the shared stdout/stderr sink lock. A print commonly emits
    # its final newline separately. Keep Rust and Python lines atomic.
    def output(self, text):
        text = self.pending + text
        end = max(text.rfind("\n"), text.rfind("\r")) + 1
        self.pending = text[end:]
        if end:
            self.append(text[:end])
        if len(self.pending) >= 65536:
            self.flush_output()

    def flush_output(self):
        if self.pending:
            self.append(self.pending)
            self.pending = ""

    def append(self, text):
        if not text:
            return
        try:
            import fcntl
            # The service can outlive the UI process. Resolve the marker on
            # every write instead of holding a stale handle after UI relaunch.
            with self.lock, (self.root / ".launch-log.lock").open("a+b") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                name = (self.root / ".active-launch").read_text(encoding="ascii")
                if not _NAME.fullmatch(name):
                    return
                if name != self.active:
                    # Anchor the monotonic clock once per UI launch, including
                    # when the backend restarts or outlives the original UI.
                    start = datetime.strptime(name[5:24], "%Y%m%d-%H%M%S-%f").replace(tzinfo=timezone.utc)
                    self.started_ns = time.monotonic_ns() - (time.time_ns() - round(start.timestamp() * 1000) * 1_000_000)
                    self.active = name
                path = self.root / "launches" / name
                if not path.is_symlink() and path.is_file():
                    stamp = self.format_offset((time.monotonic_ns() - self.started_ns) // 1_000_000)
                    lines = "".join(f"{stamp} {line}\n" for line in text.splitlines() if line)
                    if lines:
                        _append(path, lines.encode("utf-8", errors="replace"))
        except (ImportError, OSError, ValueError, OverflowError):
            # A full disk must not take down the task pump or log recursively.
            return

    def record(self, target, level, message):
        self.append(f"[{target}] [{level}] {message}")

    def attach(self, manager):
        """Capture each normalized task once, even without a WebView subscriber."""
        original = manager._normalize_record
        if getattr(original, "_launch_log", False):
            return

        def normalize(instance, record, scope):
            entry = original(instance, record, scope)
            self.record(entry["scope"], entry["level"], entry["message"])
            return entry

        normalize._launch_log = True
        manager._normalize_record = normalize
        logging.getLogger().addHandler(_ExtraDiagnostics(self))


class _ExtraDiagnostics(logging.Handler):
    """The existing Rich handler already forwards INFO and above to stdout."""

    def __init__(self, archive):
        super().__init__()
        self.archive = archive

    def emit(self, record):
        if record.levelno < logging.INFO or record.exc_info or record.stack_info:
            try:
                self.archive.record(record.name, record.levelname, self.format(record))
            except Exception:
                self.handleError(record)

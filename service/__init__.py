from pathlib import Path as _Path

# Resolve the old service.android_* names lazily, without importing OCR, device
# drivers or Git libraries on desktop startup. The real service tree is last
# when an older APK prepends its transport overlay.
__path__.append(str(_Path(__path__[-1]) / "android" / "compat"))


def set_log_format():
    import logging
    from datetime import datetime
    from pathlib import Path
    from rich.console import Console
    from rich.markup import escape

    from .system_logging import configure_system_logging

    console = Console()

    levels_label = {
        logging.INFO: ("[INFO]", "#2d8cf0"),
        logging.WARNING: ("[WARN]", "#ff9900"),
        logging.ERROR: ("[ERRO]", "#ed3f14"),
        logging.CRITICAL: ("[CRIT]", "#7c3aed"),
    }

    class RichFormatter(logging.Formatter):
        def format(self, record):
            label, color = levels_label.get(record.levelno, ("INFO", "cyan"))
            time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            msg = escape(record.getMessage())
            level_tag = f"[{color} bold]{label}[/]"
            time_tag = f"[dim]{time_str}[/dim]"
            if record.levelno != logging.INFO:
                msg = f"[{color} bold]{msg}[/]"
            return f"{time_tag}  {level_tag}  {msg}"

    # ----------- Handler 直接输出到 console.print -----------
    class RichHandler(logging.Handler):
        def emit(self, record):
            try:
                msg = self.format(record)
                console.print(msg, soft_wrap=True)
            except Exception:
                self.handleError(record)

    # ----------- 使用 ----------
    handler = RichHandler()
    handler.setFormatter(RichFormatter())
    handler.setLevel(logging.INFO)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.handlers = [handler]
    configure_system_logging(Path.cwd())

    logging.getLogger("watchfiles").setLevel(logging.ERROR)
    logging.getLogger("watchfiles.main").setLevel(logging.ERROR)


import warnings

# Suppress warning from adbutils
warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API",
    category=UserWarning
)

from .injection import prepare_service_imports

prepare_service_imports()

from .app import app, context

__all__ = ['app', 'context', 'set_log_format']

from __future__ import annotations

import datetime
import json
import logging
from pathlib import Path
from typing import Iterable, Union

from service.injection import prepare_service_imports

prepare_service_imports()

from core.config import default_config
from core.config.cafe_invite_switches import (
    HAS_NO2_KEY,
    MARKER_NAME,
    MASTER_KEY,
    is_baas_config_pair,
    legacy_migrate_pair,
)
from core.config.config_set import ConfigSet
from core.config.json_file import write_json_atomic
from core.config.lesson import initialize_lesson_catalog, lesson_catalog
from core.config.shop import SHOP_CONFIG_SPECS, shop_needs_review
from .paths import ensure_safe_config_id, resolve_config_dir

logger = logging.getLogger(__name__)


class ConfigInitializer:
    """Create and migrate BAAS config files under one project root."""

    def __init__(self, project_root: Union[Path, str] = ".") -> None:
        self.project_root = Path(project_root)
        self.config_root = self.project_root / "config"
        self.error_log = self.project_root / "error.log"

    def check_config(self, config_ids: Union[str, Iterable[str]], server=None, name=None) -> None:
        self.config_root.mkdir(exist_ok=True)
        self.check_static_config()
        ids = [config_ids] if isinstance(config_ids, str) else list(config_ids)
        for raw_id in ids:
            config_id = ensure_safe_config_id(raw_id)
            config_dir = resolve_config_dir(self.config_root, config_id)
            config_dir.mkdir(exist_ok=True)
            self.delete_deprecated_config("display.json", config_id)
            self.check_and_update_user_config(config_id, server=server, name=name)
            config = ConfigSet(config_dir=config_id)
            config.update_create_quantity_entry()
            self.check_event_config(config_id, config)
            self.check_cafe_invite_link(config_id)
            self.check_switch_config(config_id)

    def check_cafe_invite_link(self, config_id: str) -> None:
        """One-time legacy migration for the cafe invitation switch tree.

        Watched config directories start before `_ensure_config`, so migration
        belongs here. The marker is written atomically first: if that fails,
        abort without touching config/event so the legacy migration is never
        repeated on an already normalized profile.
        """
        config_dir = resolve_config_dir(self.config_root, config_id)
        config_path = config_dir / "config.json"
        event_path = config_dir / "event.json"
        if not config_path.exists() or not event_path.exists():
            return
        try:
            config = json.loads(config_path.read_text(encoding="utf-8-sig"))
            events = json.loads(event_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.error("Cafe invite link: cannot read %s: %s", config_id, exc)
            self._write_error(f"cafe invite link read failed\n{exc}\n{config_id}")
            return
        if not is_baas_config_pair(config, events):
            return

        marker_path = config_dir / MARKER_NAME
        has_no2 = bool(config.get(HAS_NO2_KEY, False))
        if not marker_path.exists():
            marker = {"version": "v16", "migrated_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat()}
            try:
                write_json_atomic(marker_path, marker, indent=2)
            except Exception as exc:  # noqa: BLE001 - abort migration on marker failure
                logger.error("Cafe invite link: marker write failed for %s: %s", config_id, exc)
                self._write_error(f"cafe invite link marker write failed\n{exc}\n{config_id}")
                return
            config_new, events_new, reset_ticks = legacy_migrate_pair(
                config, events, has_no2=has_no2)
            self._write_with_style(config_path, config_new)
            self._write_with_style(event_path, events_new)
            if reset_ticks:
                logger.info("Cafe invite link: migrated %s; next_tick reset %s", config_id, reset_ticks)
            return

        # Already migrated: only enforce has_no2/no2 legality, never re-migrate.
        config_new = config
        events_new = events
        changed_config = False
        changed_events = False
        if not has_no2:
            for item in events_new:
                if isinstance(item, dict) and item.get("func_name") == "no2_cafe_invite" \
                        and bool(item.get("enabled", False)):
                    item["enabled"] = False
                    changed_events = True
            no1_on = next((bool(item.get("enabled", False)) for item in events_new
                           if isinstance(item, dict) and item.get("func_name") == "no1_cafe_invite"), False)
            if not no1_on and bool(config_new.get(MASTER_KEY, False)):
                config_new[MASTER_KEY] = False
                changed_config = True
        if changed_config:
            self._write_with_style(config_path, config_new)
        if changed_events:
            self._write_with_style(event_path, events_new)

    def check_switch_config(self, config_id: str = "default_config") -> None:
        path = resolve_config_dir(self.config_root, config_id) / "switch.json"
        path.write_text(default_config.SWITCH_DEFAULT_CONFIG, encoding="utf-8")

    def check_event_config(self, config_id: str = "default_config", user_config=None) -> None:
        path = resolve_config_dir(self.config_root, config_id) / "event.json"
        default_event_config = json.loads(default_config.EVENT_DEFAULT_CONFIG)
        server = user_config.server_mode
        enable_state = user_config.config.new_event_enable_state
        if server != "CN":
            for item in default_event_config:
                for reset in item["daily_reset"]:
                    reset[0] = reset[0] - 1
        if not path.exists():
            self._write_error(f"path not exist\n{config_id}")
            self._write_json(path, default_event_config, indent=2)
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for index, default_item in enumerate(default_event_config):
                existing = next((item for item in data if item["func_name"] == default_item["func_name"]), None)
                if existing is None:
                    temp = default_item
                    if enable_state == "on":
                        temp["enabled"] = True
                    elif enable_state == "off":
                        temp["enabled"] = False
                    data.insert(index, temp)
                    continue
                if not isinstance(existing, dict):
                    raise TypeError("expected dict but found {} for existing".format(type(existing)))
                for reset_index, reset in enumerate(existing["daily_reset"]):
                    if len(reset) != 3:
                        existing["daily_reset"][reset_index] = [0, 0, 0]
                self._merge_missing_keys(default_item, existing)
            self._write_json(path, data, indent=2)
        except Exception as exc:  # noqa: BLE001 - preserve recovery behavior
            self._write_error(f"{exc}\n{config_id}")
            self._write_json(path, default_event_config, indent=2)

    def delete_deprecated_config(self, file_name, config_id: Union[str, None] = None) -> None:
        names = [file_name] if isinstance(file_name, str) else list(file_name)
        base = self.config_root if config_id is None else resolve_config_dir(self.config_root, config_id)
        for name in names:
            target = (base / name).resolve()
            if target.exists() and target.parent == base.resolve():
                target.unlink()

    def check_static_config(self) -> None:
        path = self.config_root / "static.json"
        try:
            path.write_text(default_config.STATIC_DEFAULT_CONFIG, encoding="utf-8")
        except Exception:  # noqa: BLE001 - preserve recovery behavior
            if path.exists():
                path.unlink()
            path.write_text(default_config.STATIC_DEFAULT_CONFIG, encoding="utf-8")

    def check_and_update_user_config(self, config_id: str = "default_config", server=None, name=None) -> None:
        path = resolve_config_dir(self.config_root, config_id) / "config.json"
        if not path.exists():
            path.write_text(default_config.DEFAULT_CONFIG, encoding="utf-8")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            data = self.update_config_reserve_old(data, json.loads(default_config.DEFAULT_CONFIG))
            if name is not None:
                data["name"] = name
            if server is not None:
                data["server"] = server
            self._sync_catalog_snapshots(config_id, data)
            self._write_json(path, data, indent=2)
        except Exception:  # noqa: BLE001 - preserve recovery behavior
            if path.exists():
                path.unlink()
            recovered = json.loads(default_config.DEFAULT_CONFIG)
            if name is not None:
                recovered["name"] = name
            if server is not None:
                recovered["server"] = server
            self._sync_catalog_snapshots(config_id, recovered)
            self._write_json(path, recovered, indent=2)

    @staticmethod
    def _sync_catalog_snapshots(config_id: str, data: dict) -> None:
        static_data = json.loads(default_config.STATIC_DEFAULT_CONFIG)
        server_mode = ConfigSet.get_server_mode(data.get("server"))
        initialize_lesson_catalog(data, lesson_catalog(static_data.get("lesson_region_name", {}), server_mode))
        ConfigInitializer._sync_shop_catalog_snapshots(config_id, data, static_data)

    @staticmethod
    def _sync_shop_catalog_snapshots(config_id: str, data: dict, static_data=None) -> None:
        """Record or preserve per-profile shop catalog snapshots without dropping user selections."""
        server_mode = ConfigSet.get_server_mode(data.get("server"))
        if server_mode is None:
            return
        if static_data is None:
            static_data = json.loads(default_config.STATIC_DEFAULT_CONFIG)
        for list_key, catalog_key, price_key in SHOP_CONFIG_SPECS:
            catalog_by_server = static_data.get(price_key, {})
            if server_mode not in catalog_by_server:
                continue
            current_catalog = catalog_by_server[server_mode]
            expected_len = len(current_catalog)
            selection = data.get(list_key)
            snapshot = data.get(catalog_key)
            if shop_needs_review(selection, snapshot, current_catalog):
                if not isinstance(snapshot, list):
                    data[catalog_key] = []
                logger.warning(
                    "Profile %s %s differs from %s catalog (selection=%d, snapshot=%d, current=%d); "
                    "preserving snapshot and selection for migration.",
                    config_id, list_key, server_mode, len(selection), len(data[catalog_key]), expected_len,
                )
                continue

            # Only an empty selection can be resized. Backfill compatible legacy profiles in place.
            if not isinstance(selection, list) or not any(selection):
                data[list_key] = [0] * expected_len
            data[catalog_key] = current_catalog

    @staticmethod
    def update_config_reserve_old(config_old: dict, config_new: dict) -> dict:
        for key in config_new:
            if key not in config_old:
                config_old[key] = config_new[key]
        for key in list(config_old):
            if key not in config_new:
                del config_old[key]
        return config_old

    @staticmethod
    def check_single_event(new_event: dict, old_event: dict) -> dict:
        return ConfigInitializer._merge_missing_keys(new_event, old_event)

    @staticmethod
    def _merge_missing_keys(new_data: dict, old_data: dict) -> dict:
        for key in new_data:
            if key not in old_data:
                old_data[key] = new_data[key]
        return old_data

    def _write_error(self, message: str) -> None:
        self.error_log.write_text(
            f"{message}\n{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n",
            encoding="utf-8",
        )

    @staticmethod
    def _detect_write_style(path: Path):
        """Preserve an existing file's encoding, indentation and newline style."""
        raw = path.read_bytes()
        encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        text = raw.decode(encoding)
        newline = "\r\n" if "\r\n" in text else "\n"
        indents = [len(line) - len(line.lstrip(" ")) for line in text.splitlines()
                   if line.startswith(" ") and line.strip()]
        positive = sorted({i for i in indents if i > 0})
        return encoding, (positive[0] if positive else 2), newline

    @classmethod
    def _write_with_style(cls, path: Path, data) -> None:
        encoding, indent, newline = cls._detect_write_style(path)
        write_json_atomic(path, data, indent=indent, encoding=encoding, newline=newline)

    @classmethod
    def _write_json(cls, path: Path, data, *, indent: int) -> None:
        if path.exists():
            cls._write_with_style(path, data)
        else:
            write_json_atomic(path, data, indent=indent)

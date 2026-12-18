from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

from watchfiles import Change, awatch

from core.config.json_file import write_json_atomic
from core.utils import is_android_runtime
from deploy.installer.const import normalize_update_channel
from service.types import PatchOperation, SyncPushPayload
from service.android_modes import ANDROID_LOCAL_METHOD
from service.update import read_setup_toml, write_setup_toml
from service.update.setup_schema import legacy_repo_url, migrate_to_current_schema
from service.utils.broadcast import BroadcastChannel
from service.utils.diff import PatchConflictError, apply_patch, diff_documents
from service.utils.timestamps import file_mtime_ms, unix_timestamp_ms
from .resources import ResourceKey, ResourcePathResolver


@dataclass
class ResourceSnapshot:
    data: Any
    timestamp: float


class ConfigManager:
    """Manages persisted configuration resources with diff support."""

    def __init__(self, project_root: Path, loop: Union[asyncio.AbstractEventLoop, None] = None) -> None:
        self._root = project_root
        self._config_root = self._root / "config"
        self._paths = ResourcePathResolver(project_root)
        self._lock: Optional[asyncio.Lock] = None
        self._snapshots: Dict[ResourceKey, ResourceSnapshot] = {}
        self._mtimes: Dict[ResourceKey, float] = {}
        self._update_bus = BroadcastChannel(loop)
        self._loop = loop
        self._known_config_ids: set[str] = set()
        self._gui_full: Union[Dict[str, Any], None] = None
        self._setup_toml: Union[Dict[str, Any], None] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Attach the event loop used for async broadcast delivery.

        Args:
            loop: Running asyncio event loop owned by FastAPI lifespan.
        """
        self._loop = loop
        self._update_bus.set_loop(loop)

    def _async_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    # ------------------------------------------------------------------
    # basic filesystem helpers
    # ------------------------------------------------------------------
    def _file_path(self, resource: str, resource_id: Optional[str]) -> Path:
        return self._paths.file_path(resource, resource_id)

    def list_config_ids(self) -> List[str]:
        """List config ids that have both `config.json` and `event.json`.

        Returns:
            Sorted config directory names under the project config root.
        """
        ids: List[str] = []
        if not self._config_root.exists():
            return ids
        for child in self._config_root.iterdir():
            if not child.is_dir():
                continue
            config_file = child / "config.json"
            event_file = child / "event.json"
            if config_file.exists() and event_file.exists():
                ids.append(child.name)
        return sorted(ids)

    async def get_config_list(self) -> ResourceSnapshot:
        """Return the current config id list as a snapshot.

        Returns:
            ResourceSnapshot whose data is a list of config ids and whose timestamp is current time.
        """
        async with self._async_lock():
            ids = self.list_config_ids()
            return ResourceSnapshot(copy.deepcopy(ids), unix_timestamp_ms())

    # ------------------------------------------------------------------
    # snapshot helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _project_gui(full_gui: Dict[str, Any]) -> Dict[str, Any]:
        main_window = full_gui.get("MainWindow", {})
        fluent = full_gui.get("QFluentWidgets", {})
        return {
            "MainWindow"    : {
                "Language": main_window.get("Language"),
                "DpiScale": main_window.get("DpiScale"),
            },
            "QFluentWidgets": {
                "ThemeMode": fluent.get("ThemeMode"),
            },
        }

    @staticmethod
    def _project_setup_toml(full_setup_toml: Dict[str, Any]) -> Dict[str, Any]:
        current = migrate_to_current_schema(full_setup_toml)
        config_general = current.get("general", {})
        return {
            "transport"   : config_general.get("transport", "websocket"),
            "channel"     : config_general.get("channel", "stable"),
            "updateMethod": config_general.get("get_remote_sha_method") or "github",
            "repoUrl"     : legacy_repo_url(current),
            "shaMethod"   : config_general.get("get_remote_sha_method"),
            "mirrorcCdk"  : config_general.get("mirrorc_cdk"),
            "gitBackend"  : config_general.get("git_backend", "auto"),
        }

    @staticmethod
    def _normalize_android_config(data: Any) -> Any:
        if not is_android_runtime():
            return data
        if not isinstance(data, dict):
            return data
        normalized = copy.deepcopy(data)
        normalized["control_method"] = ANDROID_LOCAL_METHOD
        normalized["screenshot_method"] = ANDROID_LOCAL_METHOD
        return normalized

    @staticmethod
    def gen_event_formation_attr(data: dict) -> Union[dict, None]:
        result = {}
        BASE_DIR: str = "src/explore_task_data/activities"
        for server_mode in ["CN", "JP", "Global"]:
            current_event = data["current_game_activity"][server_mode]
            if current_event is None:
                result[server_mode] = None
                continue

            file_path = os.path.join(BASE_DIR, f"{current_event}.json")

            if not os.path.exists(file_path):
                result[server_mode] = None
                return None

            with open(file_path, "r", encoding="utf-8") as f:
                stage_data = json.load(f)

            ret = dict(activity_name=current_event, story=dict(), mission=dict(), challenge=dict())
            en2cn = {
                "story"    : "故事",
                "mission"  : "任务",
                "challenge": "挑战",
            }

            for key, value in stage_data.items():
                # 直接三大类的列表结构
                if key in ("story", "mission", "challenge"):
                    for i, v in enumerate(value, start=1):
                        ret[key][f"{en2cn[key]}{i}"] = v
                    continue

                # 其他带编号结构
                tp = None
                if key.startswith("story"):
                    tp = "story"
                elif key.startswith("mission"):
                    tp = "mission"
                elif key.startswith("challenge"):
                    tp = "challenge"
                if tp is None:
                    continue

                pos = key.find("_")
                if pos == -1:
                    continue

                number = key[len(tp):pos]
                name = f"{en2cn[tp]}{number}"
                if "sss" in key:
                    name += "三星"
                if "task" in key:
                    name += "成就任务"

                # 队伍信息
                team = ""
                for s in value.get("start", []):
                    temp = s[0]
                    if temp:
                        team += temp + " "
                if team.endswith(" "):
                    team = team[:-1]
                ret[tp][name] = team
            result[server_mode] = ret
        return result

    def _merge_setup_toml(self, projection: Dict[str, Any]) -> Dict[str, Any]:
        if self._setup_toml is None:
            self._setup_toml = {}
        if self._setup_toml is None:
            raise ValueError("_setup_toml is definitely not None")
        merged = migrate_to_current_schema(copy.deepcopy(self._setup_toml))
        merged.setdefault("general", {})

        shaMethod: Optional[str] = projection.get("shaMethod", None)
        updateMethod: Optional[str] = projection.get("updateMethod", None)
        mirrorcCdk: Optional[str] = projection.get("mirrorcCdk", None)
        gitBackend: Optional[str] = projection.get("gitBackend", None)
        channel: Optional[str] = projection.get("channel", None)
        transport: Optional[str] = projection.get("transport", None)
        if transport is not None:
            if transport not in ("websocket", "pipe", "shm"):
                raise ValueError(f"Unsupported backend transport: {transport}")
            merged["general"]["transport"] = transport
            merged["general"]["transport_version"] = 1
        if channel is not None:
            normalized_channel = normalize_update_channel(channel)
            merged["general"]["channel"] = normalized_channel
        if shaMethod is not None:
            merged["general"]["get_remote_sha_method"] = shaMethod
        if updateMethod is not None:
            merged["general"]["get_remote_sha_method"] = updateMethod
        if mirrorcCdk is not None:
            merged["general"]["mirrorc_cdk"] = mirrorcCdk
        if gitBackend is not None:
            merged["general"]["git_backend"] = gitBackend

        self._setup_toml = merged
        return merged

    def _merge_gui(self, projection: Dict[str, Any]) -> Dict[str, Any]:
        if self._gui_full is None:
            self._gui_full = {}
        if self._gui_full is None:
            raise ValueError("_gui_full is definitely not None")
        merged = copy.deepcopy(self._gui_full)
        merged.setdefault("MainWindow", {})
        merged.setdefault("QFluentWidgets", {})
        main_window = projection.get("MainWindow", {})
        if "Language" in main_window:
            merged["MainWindow"]["Language"] = main_window.get("Language")
        if "DpiScale" in main_window:
            merged["MainWindow"]["DpiScale"] = main_window.get("DpiScale")
        fluent = projection.get("QFluentWidgets", {})
        if "ThemeMode" in fluent:
            merged["QFluentWidgets"]["ThemeMode"] = fluent.get("ThemeMode")
        self._gui_full = merged
        return merged

    def _load_from_disk(self, resource: str, resource_id: Optional[str]) -> ResourceSnapshot:
        path = self._file_path(resource, resource_id)
        data = None
        if resource == "setup_toml":
            data, _ = read_setup_toml()
            timestamp = file_mtime_ms(path)
        else:
            with path.open("r", encoding="utf-8") as fp:
                timestamp = os.fstat(fp.fileno()).st_mtime * 1000
                data = json.load(fp)
        if resource == "gui":
            self._gui_full = data
            projection = self._project_gui(data)
            data_to_store = projection
        elif resource == "setup_toml":
            self._setup_toml = data
            projection = self._project_setup_toml(data)
            data_to_store = projection
        else:
            data_to_store = data

        if resource == "config":
            data_to_store = self._normalize_android_config(data_to_store)

        if resource == "static":
            event = self.gen_event_formation_attr(data_to_store)
            data_to_store["current_game_activity"] = event

        snapshot = ResourceSnapshot(data=data_to_store, timestamp=timestamp)
        self._snapshots[(resource, resource_id)] = snapshot
        self._mtimes[(resource, resource_id)] = timestamp
        return snapshot

    async def get_snapshot(self, resource: str, resource_id: Optional[str]) -> ResourceSnapshot:
        """Load or return a cached resource snapshot.

        Args:
            resource: Resource family, such as config, event, gui, static, or setup_toml.
            resource_id: Config id for config/event resources; otherwise None.

        Returns:
            Deep-copied ResourceSnapshot safe for callers to mutate.
        """
        key = (resource, resource_id)
        if resource in ("config", "event") and key in self._snapshots:
            await self._check_resource(resource, resource_id)
        async with self._async_lock():
            snapshot = self._snapshots.get(key)
            if snapshot is None:
                snapshot = await asyncio.to_thread(self._load_from_disk, resource, resource_id)
            return ResourceSnapshot(copy.deepcopy(snapshot.data), snapshot.timestamp)

    async def get_static_snapshot(self) -> ResourceSnapshot:
        """Return the static resource snapshot with computed activity metadata."""
        snapshot = await self.get_snapshot("static", None)

        return snapshot

    # ------------------------------------------------------------------
    # update operations
    # ------------------------------------------------------------------
    async def apply_patch(
        self,
        resource: str,
        resource_id: Optional[str],
        operations: Iterable[Union[PatchOperation, dict[str, Any]]],
        timestamp: float,
        origin: str = "backend",
    ) -> ResourceSnapshot:
        """Apply JSON Patch operations to a mutable resource and publish the change.

        Args:
            resource: Mutable resource family.
            resource_id: Config id for config/event resources; otherwise None.
            operations: PatchOperation instances or raw operation dictionaries.
            timestamp: Client snapshot timestamp used for conflict detection.
            origin: Source tag included in outbound sync pushes.

        Returns:
            Updated resource snapshot.

        Raises:
            PatchConflictError: If the patch is stale or cannot be applied.
        """
        key = (resource, resource_id)

        async with self._async_lock():
            snapshot = self._snapshots.get(key)
            if snapshot is None:
                snapshot = await asyncio.to_thread(self._load_from_disk, resource, resource_id)
            elif timestamp < snapshot.timestamp:
                raise PatchConflictError("Incoming patch is older than current snapshot")

            current_data = copy.deepcopy(snapshot.data)
            ops_payload = [op.model_dump() if isinstance(op, PatchOperation) else dict(op) for op in operations]
            updated = apply_patch(current_data, ops_payload)
            if resource == "config":
                updated = self._normalize_android_config(updated)

            if resource == "gui":
                if not isinstance(updated, dict):
                    raise PatchConflictError("GUI patch must result in a mapping document")
                full_gui = self._merge_gui(updated)
            elif resource == "setup_toml":
                if not isinstance(updated, dict):
                    raise PatchConflictError("Setup patch must result in a mapping document")
                full_setup_toml = self._merge_setup_toml(updated)
            else:
                full_gui = updated

            path = self._file_path(resource, resource_id)
            if resource == "gui":
                to_dump = full_gui
            elif resource == "setup_toml":
                to_dump = full_setup_toml
            else:
                to_dump = updated

            if resource == "setup_toml":
                await asyncio.to_thread(write_setup_toml, to_dump)
            else:
                await asyncio.to_thread(self._write_json, path, to_dump, resource)

            disk_mtime = file_mtime_ms(path)
            new_timestamp = max(timestamp, unix_timestamp_ms(), disk_mtime)
            new_snapshot = ResourceSnapshot(data=updated, timestamp=new_timestamp)
            self._snapshots[key] = new_snapshot
            self._mtimes[key] = disk_mtime

        payload = SyncPushPayload(
            resource=resource, resource_id=resource_id, timestamp=new_snapshot.timestamp, ops=[
                PatchOperation(**op) for op in ops_payload
            ], origin=origin,
        )
        await self._update_bus.publish(payload.model_dump())
        return ResourceSnapshot(copy.deepcopy(new_snapshot.data), new_snapshot.timestamp)

    @staticmethod
    def _write_json(path: Path, data: Any, resource: str) -> None:
        indent = 4 if resource in ("config", "gui") else 2
        write_json_atomic(path, data, indent=indent)

    async def subscribe_updates(self) -> asyncio.Queue:
        """Subscribe to filesystem/backend/frontend config update messages."""
        if self._loop is None:
            raise RuntimeError("ConfigManager event loop not configured")
        return self._update_bus.subscribe()

    def unsubscribe_updates(self, queue: asyncio.Queue) -> None:
        """Remove a queue previously returned by `subscribe_updates`."""
        self._update_bus.unsubscribe(queue)

    # ------------------------------------------------------------------
    # disk scanning
    # ------------------------------------------------------------------
    async def scan_once(self) -> None:
        """Scan known config resources once and publish add/remove/resource diffs."""
        current_ids = set(self.list_config_ids())
        previous_ids = set(self._known_config_ids)

        for added in current_ids - previous_ids:
            await self._notify_config_added(added)

        for removed in previous_ids - current_ids:
            await self._notify_config_removed(removed)

        self._known_config_ids = current_ids

        for config_id in current_ids:
            await self._check_resource("config", config_id)
            await self._check_resource("event", config_id)

        await self._check_resource("gui", None)

    async def _notify_config_added(self, config_id: str):
        payload = SyncPushPayload(
            resource="config",
            resource_id=config_id,
            timestamp=unix_timestamp_ms(),
            ops=[PatchOperation(op="add", path="", value={})],
            origin="filesystem",
        )
        await self._update_bus.publish(payload.model_dump())

    async def _notify_config_removed(self, config_id: str):
        payload = SyncPushPayload(
            resource="config",
            resource_id=config_id,
            timestamp=unix_timestamp_ms(),
            ops=[PatchOperation(op="remove", path="", value=None)],
            origin="filesystem",
        )
        # 清理缓存
        self._mtimes.pop(("config", config_id), None)
        self._mtimes.pop(("event", config_id), None)
        self._snapshots.pop(("config", config_id), None)
        self._snapshots.pop(("event", config_id), None)
        await self._update_bus.publish(payload.model_dump())

    async def _check_resource(self, resource: str, resource_id: Optional[str], *, changed: bool = False) -> None:
        key = (resource, resource_id)
        path = self._file_path(resource, resource_id)
        for attempt in range(3):
            try:
                async with self._async_lock():
                    mtime = file_mtime_ms(path)
                    previous = self._mtimes.get(key)
                    if not changed and previous is None:
                        self._mtimes[key] = mtime
                        return
                    if not changed and previous == mtime:
                        return
                    old_snapshot = self._snapshots.get(key)
                    fresh_snapshot = self._load_from_disk(resource, resource_id)
                    if old_snapshot is not None:
                        fresh_snapshot.timestamp = max(old_snapshot.timestamp, fresh_snapshot.timestamp)
                break
            except FileNotFoundError:
                return
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                if attempt == 2:
                    logging.warning("Cannot read %s, keeping the last snapshot: %s", path, exc)
                    return
                await asyncio.sleep(0.05 * (attempt + 1))
        if old_snapshot is None:
            ops = [{"op": "replace", "path": "", "value": fresh_snapshot.data}]
        else:
            ops = diff_documents(old_snapshot.data, fresh_snapshot.data)
        if not ops:
            return
        payload = SyncPushPayload(
            resource=resource,
            resource_id=resource_id,
            timestamp=fresh_snapshot.timestamp,
            ops=[PatchOperation(**op) for op in ops],
            origin="filesystem",
        )
        await self._update_bus.publish(payload.model_dump())

    async def watch_filesystem(self) -> None:
        """Watch config files and setup.toml, publishing resource-level changes."""
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
            self._update_bus.set_loop(self._loop)

        await self.scan_once()
        self._config_root.mkdir(exist_ok=True)
        setup_toml = self._root / "setup.toml"

        async def watch_config() -> None:
            async for changes in awatch(self._config_root, recursive=True):
                await self._handle_watch_batch(changes)

        async def watch_setup() -> None:
            # Follow the directory entry across replacements and first creation.
            # Do not recursively watch the entire project tree.
            async for changes in awatch(
                self._root, recursive=False,
                watch_filter=lambda _change, path: Path(path) == setup_toml,
            ):
                await self._handle_watch_batch(changes)

        watchers = [asyncio.create_task(watch_config()), asyncio.create_task(watch_setup())]
        try:
            await asyncio.gather(*watchers)
        finally:
            for watcher in watchers:
                watcher.cancel()
            await asyncio.gather(*watchers, return_exceptions=True)

    async def _handle_watch_batch(self, changes: Iterable[tuple[Change, str]]) -> None:
        watch_dirs = [
            self._config_root,
        ]

        watch_files = [
            self._root / "setup.toml",
        ]

        resource_changes: set[ResourceKey] = set()
        rescan_configs = False
        runtime_log_root = self._config_root / "logs"
        for change, raw_path in changes:
            path = Path(raw_path)

            if path == runtime_log_root or runtime_log_root in path.parents:
                continue

            in_watch_dir = any(path == d or d in path.parents for d in watch_dirs)
            in_watch_file = any(path == f for f in watch_files)

            if not (in_watch_dir or in_watch_file):
                continue

            try:
                rel_path = path.relative_to(self._root)
            except ValueError:
                rel_path = path

            logging.info(f"{change.name}: {rel_path.as_posix()}")

            if path.name == "setup.toml" and path.parent == self._root:
                resource_changes.add(("setup_toml", None))
                continue
            if path == self._config_root or self._config_root in path.parents:
                needs_rescan, resource_key = self._classify_config_change(change, path)
                rescan_configs = rescan_configs or needs_rescan
                if resource_key is not None:
                    resource_changes.add(resource_key)
        if rescan_configs:
            await self.scan_once()
        for resource, resource_id in resource_changes:
            await self._check_resource(resource, resource_id, changed=True)

    def _classify_config_change(
        self,
        change: Change,
        path: Path,
    ) -> tuple[bool, Optional[ResourceKey]]:
        try:
            relative_parts = path.relative_to(self._config_root).parts
        except ValueError:
            return False, None

        if not relative_parts:
            return True, None

        if len(relative_parts) == 1:
            name = relative_parts[0]
            if name == "gui.json":
                return False, ("gui", None)
            if name == "static.json":
                return False, ("static", None)
            if change != Change.modified:
                return True, None
            return False, None

        if len(relative_parts) == 2:
            config_id, filename = relative_parts
            if filename == "config.json":
                return change != Change.modified, ("config", config_id)
            if filename == "event.json":
                return change != Change.modified, ("event", config_id)
            if change != Change.modified:
                return True, None
            return False, None

        if change != Change.modified:
            return True, None
        return False, None

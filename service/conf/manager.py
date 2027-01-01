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

from core.config.cafe_invite_switches import (
    HAS_NO2_KEY,
    MARKER_NAME,
    switch_state,
    sync_after_config_patch,
    sync_after_event_patch,
    sync_external_change,
)
from core.config.json_file import write_json_atomic
from deploy.installer.const import normalize_update_channel
from service.conf.initializer import ConfigInitializer
from service.types import PatchOperation, SyncPushPayload
from service.android.config import is_reserved_profile, normalize_config as normalize_android_config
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
            if is_reserved_profile(child.name):
                continue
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
            data_to_store = normalize_android_config(data_to_store)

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
            if resource in ("config", "event") and resource_id is not None:
                await self._ensure_cafe_marker_locked(resource_id)
            snapshot = self._snapshots.get(key)
            if snapshot is None:
                snapshot = await asyncio.to_thread(self._load_from_disk, resource, resource_id)
            elif timestamp < snapshot.timestamp:
                raise PatchConflictError("Incoming patch is older than current snapshot")

            current_data = copy.deepcopy(snapshot.data)
            before_main = copy.deepcopy(current_data)
            ops_payload = [op.model_dump() if isinstance(op, PatchOperation) else dict(op) for op in operations]
            updated = apply_patch(current_data, ops_payload)
            if resource == "config":
                updated = normalize_android_config(updated)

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

            pair_data = None
            push_main = False
            if resource in ("config", "event") and resource_id is not None \
                    and self._marker_path(resource_id).exists():
                requested = updated
                updated, pair_data = self._link_cafe_switches_locked(
                    resource, resource_id, before_main, requested)
                push_main = updated != requested or switch_state(before_main) != switch_state(updated)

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
            echo_ts = max(snapshot.timestamp + 1, timestamp, unix_timestamp_ms(), disk_mtime)
            new_snapshot = ResourceSnapshot(data=updated, timestamp=echo_ts)
            self._snapshots[key] = new_snapshot
            self._mtimes[key] = disk_mtime
            authoritative_payload = None
            pair_payload = None
            if push_main:
                # Frontend ignores frontend-origin echoes; send an authoritative root
                # replacement with a strictly newer timestamp to correct local drift.
                # Unrelated edits skip it so they cannot overwrite newer local input.
                authoritative_ts = echo_ts + 1
                self._snapshots[key].timestamp = authoritative_ts
                authoritative_payload = SyncPushPayload(
                    resource=resource, resource_id=resource_id, timestamp=authoritative_ts,
                    ops=[PatchOperation(**op) for op in self._root_replace_ops(updated)],
                    origin="backend",
                )
            if pair_data is not None:
                pair_payload = await self._write_cafe_pair_locked(
                    resource, resource_id, pair_data, echo_ts)

        payload = SyncPushPayload(
            resource=resource, resource_id=resource_id, timestamp=echo_ts, ops=[
                PatchOperation(**op) for op in ops_payload
            ], origin=origin,
        )
        await self._update_bus.publish(payload.model_dump())
        if authoritative_payload is not None:
            await self._update_bus.publish(authoritative_payload.model_dump())
        if pair_payload is not None:
            await self._update_bus.publish(pair_payload.model_dump())
        return ResourceSnapshot(copy.deepcopy(new_snapshot.data), self._snapshots[key].timestamp)

    @staticmethod
    def _write_json(path: Path, data: Any, resource: str) -> None:
        indent = 4 if resource in ("config", "gui") else 2
        write_json_atomic(path, data, indent=indent)

    @staticmethod
    def _root_replace_ops(data: Any) -> List[dict[str, Any]]:
        """Full authoritative root replacement patch for a resource snapshot."""
        return [{"op": "replace", "path": "", "value": copy.deepcopy(data)}]

    def _marker_path(self, config_id: str) -> Path:
        return self._file_path("config", config_id).parent / MARKER_NAME

    def _pair_snapshot_locked(self, resource: str, resource_id: str) -> ResourceSnapshot:
        """Read the paired resource from disk inside the caller's lock (no recursion).

        The scheduler writes next_tick without this manager, so the cached copy can
        be older than the file until the watcher runs and must not be written back.
        """
        snapshot = self._load_from_disk(resource, resource_id)
        cached = self._snapshots.get((resource, resource_id))
        if cached is not None:
            snapshot.timestamp = max(cached.timestamp, snapshot.timestamp)
        return snapshot

    async def _ensure_cafe_marker_locked(self, config_id: str) -> None:
        """Run the one-time initializer migration before backend linkage."""
        marker_path = self._marker_path(config_id)
        if marker_path.exists():
            return
        try:
            await asyncio.to_thread(ConfigInitializer(self._root).check_cafe_invite_link, config_id)
        except Exception as exc:  # noqa: BLE001 - abort linkage if migration fails
            logging.error("Cafe invite link: migration failed for %s: %s", config_id, exc)
        if not marker_path.exists():
            logging.warning("Cafe invite link: marker missing for %s; skipping linkage.", config_id)
            return
        for resource in ("config", "event"):
            self._snapshots.pop((resource, config_id), None)

    def _link_cafe_switches_locked(self, resource: str, config_id: str,
                                   before_main: Any, after_main: Any) -> tuple[Any, Any]:
        """Apply the switch rules to a patch without writing anything.

        Returns the patched document to store and the new paired document, or
        None when the paired document does not change.
        """
        pair_data = self._pair_snapshot_locked(
            "event" if resource == "config" else "config", config_id).data
        config, events = (after_main, pair_data) if resource == "config" else (pair_data, after_main)
        if not isinstance(config, dict) or not isinstance(events, list):
            return after_main, None
        has_no2 = bool(config.get(HAS_NO2_KEY, False))
        if resource == "config":
            main_new = after_main
            pair_new = sync_after_config_patch(before_main, config, events, has_no2)
        else:
            pair_new, main_new = sync_after_event_patch(before_main, events, config, has_no2)
        return main_new, None if pair_new == pair_data else pair_new

    async def _write_cafe_pair_locked(self, resource: str, config_id: str, paired_new: Any,
                                      timestamp: float) -> SyncPushPayload:
        """Store the paired document inside `_async_lock` and build its push."""
        pair_resource = "event" if resource == "config" else "config"
        pair_snapshot = self._pair_snapshot_locked(pair_resource, config_id)
        pair_key = (pair_resource, config_id)
        pair_path = self._file_path(pair_resource, config_id)
        await asyncio.to_thread(self._write_json, pair_path, paired_new, pair_resource)
        disk_mtime = file_mtime_ms(pair_path)
        new_timestamp = max(pair_snapshot.timestamp + 1, timestamp,
                            unix_timestamp_ms(), disk_mtime)
        self._snapshots[pair_key] = ResourceSnapshot(data=paired_new, timestamp=new_timestamp)
        self._mtimes[pair_key] = disk_mtime
        ops = self._root_replace_ops(paired_new)
        return SyncPushPayload(
            resource=pair_resource, resource_id=config_id, timestamp=new_timestamp,
            ops=[PatchOperation(**op) for op in ops], origin="backend",
        )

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

    async def _sync_cafe_external_locked(self, resource: str, config_id: str,
                                         old_snapshot: Optional[ResourceSnapshot],
                                         fresh_snapshot: ResourceSnapshot):
        """Incremental linkage on external edits (marker-gated, lock already held)."""
        pair_resource = "event" if resource == "config" else "config"
        pair_snapshot = self._pair_snapshot_locked(pair_resource, config_id)
        if resource == "config":
            before_config = old_snapshot.data if old_snapshot else fresh_snapshot.data
            after_config = fresh_snapshot.data
            before_events = after_events = pair_snapshot.data
        else:
            before_events = old_snapshot.data if old_snapshot else fresh_snapshot.data
            after_events = fresh_snapshot.data
            before_config = after_config = pair_snapshot.data
        if not isinstance(after_config, dict) or not isinstance(after_events, list):
            return []
        has_no2 = bool(after_config.get(HAS_NO2_KEY, False))
        cfg_new, evs_new = sync_external_change(
            before_config, before_events, after_config, after_events,
            has_no2, migrated=True)
        payloads = []
        for side, new_data in (("config", cfg_new), ("event", evs_new)):
            current = fresh_snapshot.data if side == resource else pair_snapshot.data
            if new_data == current:
                continue
            side_path = self._file_path(side, config_id)
            await asyncio.to_thread(self._write_json, side_path, new_data, side)
            disk_mtime = file_mtime_ms(side_path)
            prev_ts = fresh_snapshot.timestamp if side == resource else pair_snapshot.timestamp
            new_ts = max(prev_ts + 1, unix_timestamp_ms(), disk_mtime)
            self._snapshots[(side, config_id)] = ResourceSnapshot(data=new_data, timestamp=new_ts)
            self._mtimes[(side, config_id)] = disk_mtime
            if side == resource:
                fresh_snapshot.data = new_data
                fresh_snapshot.timestamp = new_ts
            else:
                payloads.append(SyncPushPayload(
                    resource=side, resource_id=config_id, timestamp=new_ts,
                    ops=[PatchOperation(**op) for op in self._root_replace_ops(new_data)],
                    origin="backend",
                ))
        return payloads

    async def _check_resource(self, resource: str, resource_id: Optional[str], *, changed: bool = False) -> None:
        key = (resource, resource_id)
        path = self._file_path(resource, resource_id)
        extra_payloads = []
        main_payload = None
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
                        self._snapshots[key].timestamp = fresh_snapshot.timestamp
                    marker_exists = resource in ("config", "event") and resource_id is not None \
                        and self._marker_path(resource_id).exists()
                    if marker_exists:
                        extra_payloads = await self._sync_cafe_external_locked(
                            resource, resource_id, old_snapshot, fresh_snapshot)
                    if old_snapshot is None:
                        ops = self._root_replace_ops(fresh_snapshot.data)
                    else:
                        ops = diff_documents(old_snapshot.data, fresh_snapshot.data)
                        if ops and marker_exists:
                            ops = self._root_replace_ops(fresh_snapshot.data)
                        if ops:
                            # Frontend deduplicates pushes with ts <= local; enforce strict growth.
                            disk_mtime = file_mtime_ms(path)
                            fresh_snapshot.timestamp = max(
                                old_snapshot.timestamp + 1, fresh_snapshot.timestamp, disk_mtime)
                            self._snapshots[key].timestamp = fresh_snapshot.timestamp
                        else:
                            self._snapshots[key].timestamp = fresh_snapshot.timestamp
                    if ops:
                        main_payload = SyncPushPayload(
                            resource=resource,
                            resource_id=resource_id,
                            timestamp=fresh_snapshot.timestamp,
                            ops=[PatchOperation(**op) for op in ops],
                            origin="filesystem",
                        )
                break
            except FileNotFoundError:
                return
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                if attempt == 2:
                    logging.warning("Cannot read %s, keeping the last snapshot: %s", path, exc)
                    return
                await asyncio.sleep(0.05 * (attempt + 1))
        if main_payload is not None:
            await self._update_bus.publish(main_payload.model_dump())
        for payload in extra_payloads:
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

        if is_reserved_profile(relative_parts[0]):
            return False, None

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

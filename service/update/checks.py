from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Union, List, Tuple
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, Optional

import requests

from core.utils import is_android_runtime
from deploy.installer.const import GetShaMethod, get_remote_sha_methods_for_channel, normalize_update_channel
from deploy.installer.mirrorc_update.const import MirrorCErrorCode
from deploy.installer.mirrorc_update.mirrorc_updater import MirrorC_Updater

from service.android import updates as android_updates
from service.update.sources import _github_api_get_latest_sha, _git_wrapper_get_latest_sha
from service.update.repository import GitOperationHandler, update_repo_to_latest
from service.update.setup_io import read_setup_toml, write_setup_toml
from service.update.setup_schema import migrate_to_current_schema, setup_channel

RepositoryResult = Dict[str, Any]


@dataclass
class VersionInfo:
    """Normalized version data loaded from setup.toml."""

    version: Optional[str]
    source: str
    path: Path

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "source": self.source,
            "path": str(self.path),
        }


def _mirrorc_api_get_latest_sha(timeout: float, channel: str = "stable") -> Tuple[bool, str]:
    mirrorc_inst = MirrorC_Updater(app="BAAS_repo", current_version="", channel=channel)
    try:
        ret = mirrorc_inst.get_latest_version(cdk="", timeout=timeout)
        if ret.has_data and ret.latest_version_name:
            return True, ret.latest_version_name
        return False, ret.message
    except Exception as exc:  # pragma: no cover - external dependency
        return False, str(exc)


def repo_sha_test_configs(channel: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return normalized repository SHA test configs for a channel."""
    channel = normalize_update_channel(channel or _setup_channel()[0])
    return [
        {**config, "channel": channel, "order": index}
        for index, config in enumerate(get_remote_sha_methods_for_channel(channel))
    ]


def test_all_repo_sha(timeout: float = 3.0, channel: Optional[str] = None) -> List[RepositoryResult]:
    """Test every configured repository and return timing + SHA details."""
    results: List[RepositoryResult] = []
    for config in repo_sha_test_configs(channel):
        result = test_repo_sha(config, timeout)
        results.append(result)
    return results


def test_repo_sha(config: dict[str, Union[str, GetShaMethod]], timeout: float) -> dict[str, Any]:
    method = config["method"]
    start = time.perf_counter()
    if method == GetShaMethod.GITHUB_API:
        success, value = _github_api_get_latest_sha(config, timeout)
    elif method == GetShaMethod.MIRRORC_API:
        success, value = _mirrorc_api_get_latest_sha(timeout, str(config.get("channel") or _setup_channel()[0]))
    elif is_android_runtime():
        success, value = android_updates.http_get_latest_sha(config, timeout)
    else:
        success, value = _git_wrapper_get_latest_sha(config, timeout)
    elapsed = time.perf_counter() - start
    result: RepositoryResult = {
        "name": config.get("name"),
        "method": method.name,
        "duration": elapsed,
        "success": success,
        "value": value if success else None,
        "error": None if success else value,
        "order": int(config.get("order", 0)) if success else -1,
    }
    return result


def _format_expired_time(timestamp_value: Optional[float]) -> Tuple[Optional[float], Optional[str]]:
    if not timestamp_value:
        return None, None
    dt = datetime.fromtimestamp(timestamp_value, tz=timezone.utc)
    return timestamp_value, dt.isoformat()


def _setup_channel(setup_path: Optional[Path] = None) -> Tuple[str, Dict[str, Any], Path]:
    data, path = read_setup_toml(setup_path)
    channel = setup_channel(data)
    return channel, data, path


def validate_cdk(cdk: str, timeout: float = 3.0, channel: Optional[str] = None) -> Dict[str, Any]:
    """Validate a MirrorC CDK and return structured status information."""
    channel = normalize_update_channel(channel or _setup_channel()[0])
    if cdk != "":
        updater = MirrorC_Updater(app="BAAS_repo", current_version="", channel=channel)
        try:
            ret = updater.get_latest_version(cdk=cdk, timeout=timeout)
        except requests.RequestException as exc:
            data, path_setup_toml = read_setup_toml()
            data = migrate_to_current_schema(data)
            data["general"]["mirrorc_cdk"] = ""
            write_setup_toml(data, path_setup_toml)
            return {
                "success": False,
                "code": None,
                "message": str(exc),
                "latest_version": None,
                "expires_at": None,
                "expires_at_iso": None,
                "mirrorc_message": None,
            }
        except Exception as exc:  # pragma: no cover - unexpected error
            data, path_setup_toml = read_setup_toml()
            data = migrate_to_current_schema(data)
            data["general"]["mirrorc_cdk"] = ""
            write_setup_toml(data, path_setup_toml)
            return {
                "success": False,
                "code": None,
                "message": str(exc),
                "latest_version": None,
                "expires_at": None,
                "expires_at_iso": None,
                "mirrorc_message": None,
            }
    else:
        ret = SimpleNamespace(
            code=MirrorCErrorCode.KEY_INVALID.value,
            message="CDK invalid.",
            latest_version_name=None
        )

    code = ret.code
    expires_ts = getattr(ret, "cdk_expired_time", None)
    expires_ts, expires_iso = _format_expired_time(expires_ts)

    base_messages = {
        MirrorCErrorCode.SUCCESS.value: (
            "CDK valid. Expires at {}" if expires_iso else "CDK valid."
        ),
        MirrorCErrorCode.KEY_EXPIRED.value: "CDK expired.",
        MirrorCErrorCode.KEY_INVALID.value: "CDK invalid.",
        MirrorCErrorCode.RESOURCE_QUOTA_EXHAUSTED.value: "CDK quota exhausted for today.",
        MirrorCErrorCode.KEY_MISMATCHED.value: "CDK mismatched for requested resource.",
        MirrorCErrorCode.KEY_BLOCKED.value: "CDK blocked.",
    }
    message = base_messages.get(code, f"MirrorC returned code {code}.")

    data, path_setup_toml = read_setup_toml()
    data = migrate_to_current_schema(data)
    data["general"]["mirrorc_cdk"] = cdk if code == MirrorCErrorCode.SUCCESS.value else ""
    data["general"]["channel"] = channel
    write_setup_toml(data, path_setup_toml)

    return {
        "success": code == MirrorCErrorCode.SUCCESS.value,
        "code": code,
        "message": message,
        "mirrorc_message": getattr(ret, "message", None),
        "latest_version": getattr(ret, "latest_version_name", None),
        "expires_at": expires_ts,
        "expires_at_iso": expires_iso,
    }


def get_local_version(setup_path: Optional[Path] = None) -> Tuple["VersionInfo", Dict[str, Any], str]:
    data, path = read_setup_toml(setup_path)

    git_ops = GitOperationHandler(Path.cwd())

    try:
        version_value, _branch = git_ops.get_local_head_info()
        data = migrate_to_current_schema(data)
        data["general"]["current_baas_sha"] = version_value
        write_setup_toml(data, path)
    except Exception:
        data = migrate_to_current_schema(data)
        version_value = data["general"].get("current_baas_sha", "")
        _branch = "master"

    return VersionInfo(version=version_value, source="setup.toml", path=path), data, _branch


def _select_remote_record(
    local_version: Optional[str],
    results: List[RepositoryResult],
) -> Optional[RepositoryResult]:
    for record in results:
        value = record.get("value")
        if not record.get("success") or not value:
            continue
        if not local_version:
            return record
        if len(value) == len(local_version):
            return record
    return next((record for record in results if record.get("success") and record.get("value")), None)


def _load_migrated_setup(setup_path: Optional[Path] = None) -> Tuple[Dict[str, Any], Path]:
    data, path = read_setup_toml(setup_path)
    return migrate_to_current_schema(data), path


def check_for_update(timeout: float = 3.0) -> Dict[str, Any]:
    """
    Detect whether a newer version is available.

    The function compares the version retrieved from setup.toml with the first
    successful remote value (preferring matching formats) and returns a
    structured response that can be consumed by service endpoints.
    """
    try:
        is_android = is_android_runtime()
        if is_android:
            setup_toml, setup_path = _load_migrated_setup()
            local_version = setup_toml["general"].get("current_baas_sha", "")
            _branch = "master"
        else:
            local_info, setup_toml, _branch = get_local_version()
            setup_toml = migrate_to_current_schema(setup_toml)
            local_version = local_info.version
            setup_path = local_info.path

        channel = setup_channel(setup_toml)
        if setup_toml["general"].get("no_update", False):
            return {
                "local": local_version,
                "remote": local_version,
                "update_available": False,
                "skipped": True,
                "reason": "no_update",
                "channel": channel,
                "method": "github" if is_android else setup_toml["general"].get("get_remote_sha_method"),
            }

        if is_android:
            source = android_updates.github_archive_config(channel)
            success, remote_version = _github_api_get_latest_sha(source, timeout)
            if not success:
                remote_version = None
            selected_method = "github"
        else:
            setup_toml["general"]["channel"] = channel
            repo_methods = get_remote_sha_methods_for_channel(channel)
            method_name = setup_toml["general"].get("get_remote_sha_method", None)
            method_names = {method.get("name") for method in repo_methods}
            if method_name and method_name not in method_names:
                method_name = "github"
                setup_toml["general"]["get_remote_sha_method"] = method_name
                write_setup_toml(setup_toml, setup_path)
            if not method_name:
                repo_results = test_all_repo_sha(timeout=timeout, channel=channel)
                selected = _select_remote_record(local_version, repo_results)
                method_name = selected.get("name") if selected else "github"
                setup_toml["general"]["get_remote_sha_method"] = method_name
                write_setup_toml(setup_toml, setup_path)

            for ind, x in enumerate(repo_methods):
                x["channel"] = channel
                if "branch" in x:
                    repo_methods[ind]["branch"] = _branch

            method_config = next((x for x in repo_methods if x.get('name') == method_name), repo_methods[0])
            repo_result = test_repo_sha(method_config, timeout=timeout)
            if not repo_result.get("success"):
                fallback_results = []
                for candidate in repo_methods:
                    if candidate.get("name") == method_config.get("name"):
                        continue
                    candidate_result = test_repo_sha(candidate, timeout=timeout)
                    fallback_results.append(candidate_result)
                    if candidate_result.get("success") and candidate_result.get("value"):
                        method_config = candidate
                        repo_result = candidate_result
                        setup_toml["general"]["get_remote_sha_method"] = candidate.get("name")
                        write_setup_toml(setup_toml, setup_path)
                        break
                else:
                    selected = _select_remote_record(local_version, fallback_results)
                    if selected:
                        selected_name = selected.get("name")
                        method_config = next(
                            (x for x in repo_methods if x.get("name") == selected_name),
                            method_config,
                        )
                        repo_result = selected
            remote_version = repo_result.get("value") if repo_result else None
            selected_method = method_config.get("name")

        update_available = (
            bool(local_version)
            and bool(remote_version)
            and local_version != remote_version
        )

        result = {
            "local": local_version,
            "remote": remote_version,
            "update_available": update_available,
            "channel": channel,
            "method": selected_method,
        }
        if is_android:
            result["setup_path"] = str(setup_path)
        return result

    except:
        import traceback
        traceback.print_exc()
        return {}


def _is_android_runtime() -> bool:
    return is_android_runtime()


def update_to_latest_with_progress(
    setup_path: Union[Path, None] = None,
    progress: Optional[Callable[[str, Dict[str, Any]], None]] = None,
):
    def emit(stage: str, **payload: Any) -> None:
        if progress:
            progress(stage, payload)

    is_android = is_android_runtime()
    emit("read_setup" if is_android else "update_start")
    data, path = _load_migrated_setup(setup_path)
    if data["general"].get("no_update", False):
        emit("skipped", reason="no_update")
        return {"status": "skipped", "reason": "no_update"}
    if is_android:
        return android_updates.apply_archive_update(data, path, emit)
    update_repo_to_latest(data, path)
    emit("done")


def update_to_latest(setup_path: Union[Path, None] = None):
    return update_to_latest_with_progress(setup_path)

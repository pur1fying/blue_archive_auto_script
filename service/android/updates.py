"""Android archive download and installation."""

from __future__ import annotations

import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlparse

import requests

from deploy.installer.const import GetShaMethod, get_remote_sha_methods_for_channel
from service.update.setup_io import write_setup_toml
from service.update.setup_schema import setup_channel
from service.update.sources import _github_api_get_latest_sha, _git_wrapper_get_latest_sha


def _github_repo_from_url(url: str) -> Optional[Tuple[str, str]]:
    lower_url = url.lower()
    marker = "github.com/"
    marker_index = lower_url.find(marker)
    if marker_index >= 0:
        tail = url[marker_index + len(marker):]
    else:
        parsed = urlparse(url)
        if parsed.netloc.lower() != "githubfast.com":
            return None
        tail = parsed.path.lstrip("/")

    tail = tail.split("?", 1)[0].split("#", 1)[0].strip("/")
    parts = [part for part in tail.split("/") if part]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    return owner, repo


def _github_archive_url_for_config(config: Dict[str, Any]) -> Optional[str]:
    source_url = str(config.get("url") or "")
    repo_parts = _github_repo_from_url(source_url)
    if not repo_parts:
        owner = config.get("owner")
        repo = config.get("repo")
        if not owner or not repo:
            return None
        repo_parts = (str(owner), str(repo))

    owner, repo = repo_parts
    branch = str(config.get("branch") or "master")
    github_archive_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{branch}.zip"
    parsed = urlparse(source_url)
    host = parsed.netloc.lower()
    scheme = parsed.scheme or "https"

    if host in {"v4.gh-proxy.org", "v6.gh-proxy.org", "cdn.gh-proxy.org", "gh-proxy.org", "gh.sevencdn.com"}:
        return f"{scheme}://{host}/{github_archive_url}"
    if host == "githubfast.com":
        return f"{scheme}://{host}/{owner}/{repo}/archive/refs/heads/{branch}.zip"
    return f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{branch}"


def _probe_android_archive_url(archive_url: str, timeout: float) -> Tuple[bool, str]:
    connect_timeout = min(max(float(timeout), 1.0), 8.0)
    read_timeout = max(float(timeout), connect_timeout)
    headers = {
        "User-Agent": "BAAS-Android",
        "Range": "bytes=0-0",
    }
    try:
        with requests.get(
            archive_url,
            stream=True,
            timeout=(connect_timeout, read_timeout),
            headers=headers,
        ) as response:
            response.raise_for_status()
            for chunk in response.iter_content(chunk_size=1):
                if chunk:
                    break
        return True, ""
    except requests.RequestException as exc:
        return False, str(exc)


def http_get_latest_sha(config: Dict[str, Any], timeout: float) -> Tuple[bool, str]:
    repo_parts = _github_repo_from_url(str(config.get("url") or ""))
    archive_url = _github_archive_url_for_config(config)
    if not repo_parts or not archive_url:
        return _git_wrapper_get_latest_sha(config, timeout)

    ok, error = _probe_android_archive_url(archive_url, timeout)
    if not ok:
        return False, error

    owner, repo = repo_parts
    github_config = {
        "owner": owner,
        "repo": repo,
        "branch": str(config.get("branch") or "master"),
    }
    success, sha = _github_api_get_latest_sha(github_config, timeout)
    if not success:
        return False, f"Archive source reachable, but GitHub API SHA lookup failed: {sha}"
    return True, sha


def github_archive_config(channel: str) -> Dict[str, Any]:
    methods = get_remote_sha_methods_for_channel(channel)
    for method in methods:
        if method.get("method") == GetShaMethod.GITHUB_API:
            return method
    raise RuntimeError(f"No GitHub API update source configured for channel: {channel}")


def _android_archive_config(data: Dict[str, Any], channel: str) -> Dict[str, Any]:
    methods = get_remote_sha_methods_for_channel(channel)
    method_name = data.get("general", {}).get("get_remote_sha_method")
    if method_name:
        selected = next((method for method in methods if method.get("name") == method_name), None)
        if selected and _github_archive_url_for_config(selected):
            return selected
    return github_archive_config(channel)


def _copy_android_update_tree(source_root: Path, target_root: Path) -> None:
    keep_names = {
        "config",
        "log",
        "tmp",
        ".git",
        ".venv",
        ".env",
        "__pycache__",
        ".pytest_cache",
    }
    for item in source_root.iterdir():
        if item.name in keep_names:
            continue
        target = target_root / item.name
        if item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(item, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
        elif item.is_file() and item.name != "setup.toml":
            shutil.copy2(item, target)


def apply_archive_update(
    data: Dict[str, Any],
    path: Path,
    emit: Callable[..., None],
) -> Dict[str, Any]:
    channel = setup_channel(data)
    github_source = github_archive_config(channel)
    archive_source = _android_archive_config(data, channel)
    emit("fetch_sha", channel=channel, method=archive_source.get("name") or "github")
    ok, remote_sha = _github_api_get_latest_sha(github_source, 10.0)
    if not ok or not remote_sha:
        raise RuntimeError(f"Failed to fetch Android update SHA: {remote_sha}")
    emit("remote_sha", sha=remote_sha)

    archive_url = _github_archive_url_for_config(archive_source)
    if not archive_url:
        raise RuntimeError(f"Failed to resolve Android update archive URL for source: {archive_source.get('name')}")
    target_root = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="baas-android-update-") as tmp_dir:
        tmp = Path(tmp_dir)
        archive_path = tmp / "repo.zip"
        emit("download_start", url=archive_url)
        response = requests.get(archive_url, stream=True, timeout=60)
        response.raise_for_status()
        total_size = int(response.headers.get("content-length") or 0)
        downloaded = 0
        last_reported = 0
        with archive_path.open("wb") as fp:
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if chunk:
                    fp.write(chunk)
                    downloaded += len(chunk)
                    if downloaded - last_reported >= 1024 * 1024:
                        last_reported = downloaded
                        emit("download_progress", downloaded=downloaded, total=total_size)
        emit("download_done", downloaded=downloaded, total=total_size)
        emit("extract_start")
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(tmp)
        roots = [child for child in tmp.iterdir() if child.is_dir()]
        if not roots:
            raise RuntimeError("Downloaded Android update archive is empty")
        emit("copy_start", source=str(roots[0]), target=str(target_root))
        _copy_android_update_tree(roots[0], target_root)
        emit("copy_done")

    data["general"]["current_baas_sha"] = remote_sha
    data["general"]["channel"] = channel
    data["paths"]["baas_root_path"] = "."
    emit("write_setup", path=str(path))
    write_setup_toml(data, path)
    emit("done", sha=remote_sha)
    return {
        "status": "updated",
        "current": remote_sha,
        "restart_required": True,
        "method": archive_source.get("name") or "github-archive",
        "channel": channel,
    }

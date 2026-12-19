"""Shared remote revision lookups for desktop and Android."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import requests

from .repository import GitOperationHandler


def _github_api_get_latest_sha(config: Dict[str, Any], timeout: float) -> Tuple[bool, str]:
    owner = config["owner"]
    repo = config["repo"]
    branch = config["branch"]
    url = f"https://api.github.com/repos/{owner}/{repo}/branches/{branch}"
    try:
        response = requests.get(url, timeout=timeout)
        response.raise_for_status()
        response_json = response.json()
        sha_value = response_json.get("commit", {}).get("sha")
        if not sha_value:
            return False, "Commit SHA not found in GitHub response"
        return True, sha_value
    except requests.RequestException as exc:  # pragma: no cover - network errors
        return False, str(exc)


def _git_wrapper_get_latest_sha(config: Dict[str, Any], timeout: Optional[float] = None) -> Tuple[bool, str]:
    """Read a remote SHA with the shared pygit2 backend."""
    url = config["url"]
    branch = config["branch"]

    git_ops = GitOperationHandler(Path.cwd())

    try:
        sha = git_ops.get_remote_latest_sha(url, branch, timeout=timeout)
        return True, sha
    except Exception as exc:
        return False, str(exc)

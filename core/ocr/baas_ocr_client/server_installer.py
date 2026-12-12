import sys
import io
import shutil
import os
import platform
import time
import tempfile
import zipfile
from typing import Optional

import pygit2
import requests
from pygit2.enums import FileStatus, ResetMode
from deploy.installer.git_backend import (
    clone_repository, ensure_origin, fetch_and_reset_branch, install_staged_repository, remote_branch_sha,
)

# ================================
# Check stdio before Git libraries touch it; packaged window builds may leave
# these streams unset.

if sys.stdin is None:
    sys.stdin = io.TextIOWrapper(io.BytesIO())
    sys.stdout = io.TextIOWrapper(io.BytesIO())
# ================================

from core.exception import OcrInternalError

if sys.platform not in ["win32", "linux", "darwin"]:
    raise Exception("Ocr Unsupported platform " + sys.platform)

OCR_SERVER_PREBUILD_URL = "https://gitee.com/pur1fy/baas_-cpp_prebuild.git"
OCR_SERVER_PREBUILD_ARCHIVE_URLS = [
    "https://codeload.github.com/pur1fying/BAAS_Cpp_prebuild/zip/refs/heads/{branch}",
    "https://v4.gh-proxy.org/https://github.com/pur1fying/BAAS_Cpp_prebuild/archive/refs/heads/{branch}.zip",
    "https://v6.gh-proxy.org/https://github.com/pur1fying/BAAS_Cpp_prebuild/archive/refs/heads/{branch}.zip",
    "https://cdn.gh-proxy.org/https://github.com/pur1fying/BAAS_Cpp_prebuild/archive/refs/heads/{branch}.zip",
    "https://gh-proxy.org/https://github.com/pur1fying/BAAS_Cpp_prebuild/archive/refs/heads/{branch}.zip",
    "https://gh.sevencdn.com/https://github.com/pur1fying/BAAS_Cpp_prebuild/archive/refs/heads/{branch}.zip",
    "https://githubfast.com/pur1fying/BAAS_Cpp_prebuild/archive/refs/heads/{branch}.zip",
    "https://github.com/pur1fying/BAAS_Cpp_prebuild/archive/refs/heads/{branch}.zip",
]
OCR_SERVER_PREBUILD_API_URL = "https://api.github.com/repos/pur1fying/BAAS_Cpp_prebuild/branches/{branch}"

SERVER_INSTALLER_DIR_PATH = os.path.dirname(os.path.abspath(__file__))


def _android_ocr_branch() -> Optional[str]:
    if os.getenv("BAAS_ANDROID", "").lower() not in {"1", "true", "yes", "on"}:
        return None
    arch = platform.machine().lower()
    if arch in {"aarch64", "arm64"}:
        return "android-arm64-v8a"
    if arch in {"x86_64", "amd64"}:
        return "android-x86_64"
    raise Exception("Unsupported Android machine architecture " + arch)


branch_map = {
    "win32": {"amd64": "windows-x64"},
    "linux": {"x86_64": "linux-x64"},
    "darwin": {"arm64": "macos-arm64"},
}
TARGET_BRANCH = _android_ocr_branch()
if TARGET_BRANCH is None:
    arch_map = branch_map[sys.platform]
    arch = platform.machine().lower()
    if arch not in arch_map:
        raise Exception("Unsupported machine architecture " + arch)
    TARGET_BRANCH = arch_map[arch]
SERVER_BIN_DIR = os.path.join(SERVER_INSTALLER_DIR_PATH, "bin-android", TARGET_BRANCH) if TARGET_BRANCH.startswith(
    "android-"
) else os.path.join(SERVER_INSTALLER_DIR_PATH, "bin")
ANDROID_VERSION_FILE = os.path.join(SERVER_BIN_DIR, ".baas-ocr-prebuild-sha")

def _is_android_runtime() -> bool:
    return os.getenv("BAAS_ANDROID", "").lower() in {"1", "true", "yes", "on"}


def _android_library_abi_dir() -> str:
    if TARGET_BRANCH == "android-arm64-v8a":
        return "arm64-v8a"
    if TARGET_BRANCH == "android-x86_64":
        return "x86_64"
    raise OcrInternalError(f"Unsupported Android OCR branch: {TARGET_BRANCH}")


def _server_binary_path() -> str:
    if TARGET_BRANCH.startswith("android-"):
        return os.path.join(SERVER_BIN_DIR, "lib", _android_library_abi_dir(), "libBAAS_ocr_server.so")
    return os.path.join(SERVER_BIN_DIR, "BAAS_ocr_server.exe" if sys.platform == "win32" else "BAAS_ocr_server")


def _android_internal_runtime_root() -> str:
    internal_root = os.getenv("BAAS_ANDROID_INTERNAL_FILES_DIR", "").strip()
    if not internal_root:
        return ""
    return os.path.join(internal_root, "ocr-runtime", TARGET_BRANCH)


def _android_internal_binary_path() -> str:
    runtime_root = _android_internal_runtime_root()
    if not runtime_root:
        return ""
    return os.path.join(runtime_root, "lib", _android_library_abi_dir(), "libBAAS_ocr_server.so")


def _android_internal_version_file() -> str:
    runtime_root = _android_internal_runtime_root()
    if not runtime_root:
        return ""
    return os.path.join(runtime_root, ".baas-ocr-prebuild-sha")


def _read_android_installed_sha() -> str:
    try:
        with open(ANDROID_VERSION_FILE, "r", encoding="utf-8") as fp:
            return fp.read().strip()
    except OSError:
        return ""


def _read_android_internal_sha() -> str:
    version_file = _android_internal_version_file()
    if not version_file:
        return ""
    try:
        with open(version_file, "r", encoding="utf-8") as fp:
            return fp.read().strip()
    except OSError:
        return ""


def _get_android_remote_sha(branch: str) -> Optional[str]:
    try:
        response = requests.get(OCR_SERVER_PREBUILD_API_URL.format(branch=branch), timeout=15)
        response.raise_for_status()
        data = response.json()
        sha = data.get("commit", {}).get("sha")
        return str(sha) if sha else None
    except Exception:
        return None


def _download_android_archive(branch: str, archive_path: str, logger=None) -> str:
    last_error: Optional[Exception] = None
    for template in OCR_SERVER_PREBUILD_ARCHIVE_URLS:
        url = template.format(branch=branch)
        try:
            with requests.get(url, stream=True, timeout=(8, 90)) as response:
                response.raise_for_status()
                with open(archive_path, "wb") as fp:
                    for chunk in response.iter_content(chunk_size=1024 * 256):
                        if chunk:
                            fp.write(chunk)
            return url
        except Exception as exc:
            last_error = exc
            if logger is not None:
                logger.warning(f"Failed to download Android OCR prebuild from {url}: {exc}")
    raise OcrInternalError(f"Failed to download Android OCR prebuild archive: {last_error}")


def _find_android_archive_root(extract_root: str) -> str:
    library_name = "libBAAS_ocr_server.so"
    for current_root, _dirs, files in os.walk(extract_root):
        if library_name in files and os.path.basename(current_root) == _android_library_abi_dir():
            return os.path.dirname(os.path.dirname(current_root))
    candidates = [
        os.path.join(extract_root, name)
        for name in os.listdir(extract_root)
        if os.path.isdir(os.path.join(extract_root, name))
    ]
    if len(candidates) == 1:
        return candidates[0]
    raise OcrInternalError("Android OCR prebuild archive does not contain libBAAS_ocr_server.so")


def _install_android_prebuild(logger) -> None:
    if not TARGET_BRANCH.startswith("android-"):
        raise OcrInternalError(f"Invalid Android OCR branch: {TARGET_BRANCH}")

    remote_sha = _get_android_remote_sha(TARGET_BRANCH)
    local_sha = _read_android_installed_sha()
    server_binary_path = _server_binary_path()
    internal_sha = _read_android_internal_sha()
    internal_binary_path = _android_internal_binary_path()
    if remote_sha and internal_sha == remote_sha and os.path.exists(internal_binary_path):
        logger.info("Android Ocr Server runtime already available.")
        return
    if not remote_sha and internal_sha and os.path.exists(internal_binary_path):
        logger.warning("Android OCR remote SHA unavailable; using internal runtime prebuild.")
        return
    if remote_sha and local_sha == remote_sha and os.path.exists(server_binary_path):
        logger.info("Ocr Server No updates available.")
        return
    if not remote_sha and local_sha and os.path.exists(server_binary_path):
        logger.warning("Android OCR remote SHA unavailable; using installed prebuild.")
        return

    logger.info(f"Installing Android Ocr Server prebuild for {TARGET_BRANCH}.")
    with tempfile.TemporaryDirectory(prefix="baas-ocr-android-") as tmp:
        archive_path = os.path.join(tmp, "ocr-prebuild.zip")
        source_url = _download_android_archive(TARGET_BRANCH, archive_path, logger)
        extract_root = os.path.join(tmp, "extract")
        os.makedirs(extract_root, exist_ok=True)
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(extract_root)
        source_root = _find_android_archive_root(extract_root)
        if os.path.exists(SERVER_BIN_DIR):
            shutil.rmtree(SERVER_BIN_DIR, ignore_errors=True)
        shutil.copytree(source_root, SERVER_BIN_DIR)

    if os.path.exists(server_binary_path):
        os.chmod(server_binary_path, os.stat(server_binary_path).st_mode | 0o755)
    else:
        raise OcrInternalError("Android OCR prebuild did not install libBAAS_ocr_server.so")

    with open(ANDROID_VERSION_FILE, "w", encoding="utf-8") as fp:
        fp.write(remote_sha or source_url)
    logger.info("Ocr Server Install success.")


# Tracked-file changes that mean the working tree drifted from the recorded
# revision. Untracked runtime data (config/, output/) and ignored paths are
# not drift: the prebuild repository tracks only shipped files.
_TRACKED_DRIFT_FLAGS = (
    FileStatus.INDEX_MODIFIED,
    FileStatus.INDEX_DELETED,
    FileStatus.INDEX_RENAMED,
    FileStatus.INDEX_TYPECHANGE,
    FileStatus.WT_MODIFIED,
    FileStatus.WT_DELETED,
    FileStatus.WT_TYPECHANGE,
    FileStatus.WT_RENAMED,
    FileStatus.WT_UNREADABLE,
    FileStatus.CONFLICTED,
)
_TRACKED_DRIFT_MASK = 0
for _flag in _TRACKED_DRIFT_FLAGS:
    _TRACKED_DRIFT_MASK |= int(_flag)


def _has_tracked_drift(repo_path: str) -> bool:
    """Return True when tracked files differ from the recorded revision."""
    repo = pygit2.Repository(repo_path)
    try:
        status = repo.status()
    finally:
        repo.free()
    return any(int(entry) & _TRACKED_DRIFT_MASK for entry in status.values())


def _repair_if_drifted(manager, logger) -> bool:
    """Repair drifted tracked files locally; return True when repaired.

    The repair resets to the recorded revision, so it works without any
    network access. The prebuild repository tracks only shipped files, and
    the updater discards tracked local changes anyway.
    """
    if not _has_tracked_drift(manager.repo_path):
        return False
    logger.warning(
        "Installed OCR files differ from the recorded revision; repairing."
    )
    manager.repair_worktree()
    return True


class OcrRepoManager:
    """Manage the OCR prebuild repository exclusively through pygit2."""

    def __init__(self, repo_path: str, remote_url: str, branch: str, logger):
        self.repo_path = repo_path
        self.remote_url = remote_url
        self.branch = branch
        self.logger = logger
        self.git_dir = os.path.join(repo_path, ".git")

    def get_local_sha(self) -> str:
        repo = pygit2.Repository(self.repo_path)
        try:
            return str(repo.head.target)
        finally:
            repo.free()

    def get_remote_sha(self) -> Optional[str]:
        try:
            return remote_branch_sha(self.remote_url, self.branch)
        except Exception as exc:
            self.logger.error(f"pygit2 failed to get remote info: {exc}")
            return None

    def clone(self) -> None:
        for attempt in range(1, 4):
            try:
                parent = os.path.dirname(os.path.abspath(self.repo_path))
                os.makedirs(parent, exist_ok=True)
                self.logger.info(f"Cloning with pygit2 (Attempt {attempt})...")
                # Stage each attempt separately: a network failure must not
                # delete the working binary or untracked user configuration.
                with tempfile.TemporaryDirectory(prefix="baas-ocr-clone-", dir=parent) as temp_dir:
                    staged_path = os.path.join(temp_dir, "repo")
                    repo = clone_repository(self.remote_url, staged_path, branch=self.branch)
                    repo.free()
                    install_staged_repository(staged_path, self.repo_path)
                self.logger.info("Ocr Server Install success.")
                return
            except Exception as exc:
                self.logger.error(f"Failed to clone (Attempt {attempt}): {exc}")
                if attempt == 3:
                    raise OcrInternalError("Failed to install the BAAS_ocr_server. Please check your network") from exc
                time.sleep(1)

    def update(self) -> None:
        self.logger.info("Pulling updates from the remote repository...")
        repo = None
        try:
            repo = pygit2.Repository(self.repo_path)
            ensure_origin(repo, self.remote_url)
            fetch_and_reset_branch(repo, self.branch)
            self.logger.info("Ocr Server Update success (pygit2).")
        except Exception as exc:
            self.logger.error("Failed to update the BAAS_ocr_server.")
            raise OcrInternalError(f"Update failed: {exc}") from exc
        finally:
            if repo is not None:
                repo.free()

    def repair_worktree(self) -> None:
        """Reset the working tree back to the recorded revision.

        Used when the recorded SHA already matches the remote but tracked
        files drifted (for example after an interrupted update). No network
        access is needed.
        """
        self.logger.info("Repairing OCR files to the recorded revision...")
        repo = None
        try:
            repo = pygit2.Repository(self.repo_path)
            repo.reset(repo.head.target, ResetMode.HARD)
        except Exception as exc:
            self.logger.error("Failed to repair the BAAS_ocr_server files.")
            raise OcrInternalError(f"Repair failed: {exc}") from exc
        finally:
            if repo is not None:
                repo.free()


def check_git(logger):
    """
    Main entry point to check and update the OCR Server repo.
    """
    if _is_android_runtime():
        _install_android_prebuild(logger)
        return

    manager = OcrRepoManager(SERVER_BIN_DIR, OCR_SERVER_PREBUILD_URL, TARGET_BRANCH, logger)

    # 1. Ensure Repo Exists
    if not os.path.exists(manager.git_dir):
        manager.clone()
        return

    logger.info("Ocr Server Update check.")

    # 2. Validate Local Repo Integrity
    try:
        local_sha = manager.get_local_sha()
    except Exception:
        logger.warning("Git Repo corrupted, remove .git folder and reinstall.")
        shutil.rmtree(manager.git_dir, ignore_errors=True)
        manager.clone()
        return

    # 3. Check Remote
    try:
        remote_sha = manager.get_remote_sha()
    except Exception as e:
        raise OcrInternalError(f"Failed to fetch remote info: {e}")

    if not remote_sha:
        logger.warning(f"Remote branch '{TARGET_BRANCH}' not found.")
        # Tracked-file repair is local and does not need the remote.
        _repair_if_drifted(manager, logger)
        return

    logger.info(f"remote_sha: {remote_sha}")
    logger.info(f"local_sha : {local_sha}")

    # 4. Update if necessary
    if local_sha == remote_sha:
        # The recorded revision can match while the working tree drifted
        # (interrupted reset, partially written files). Repair instead of
        # skipping; see _repair_if_drifted for the policy.
        if not _repair_if_drifted(manager, logger):
            logger.info("Ocr Server No updates available.")
        return

    # Perform update using the same pygit2 backend as installation.
    manager.update()

    # Verify update
    try:
        new_local_sha = manager.get_local_sha()
        if new_local_sha != remote_sha:
            logger.warning("Failed to update the BAAS_ocr_server (SHA mismatch), please check your network.")
    except Exception:
        pass


def clone_repo(logger):
    """
    Wrapper for cloning the repo.
    """
    logger.info("Installing Ocr Server, please hang on...")
    if _is_android_runtime():
        _install_android_prebuild(logger)
        return

    manager = OcrRepoManager(SERVER_BIN_DIR, OCR_SERVER_PREBUILD_URL, TARGET_BRANCH, logger)
    manager.clone()

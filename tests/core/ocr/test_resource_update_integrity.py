"""Regression tests for OCR resource update integrity.

Issue #161 showed OCR resource files that never match the recorded Git
revision while every SHA-based check still reports "up to date". These
tests pin the two guarantees that prevent that state:

1. fetch_and_reset_branch restores the previous branch ref and HEAD when
   the hard reset fails, so a failed update can never leave HEAD claiming
   a revision the working tree does not contain.
2. check_git probes tracked-file drift when the recorded SHA matches and
   repairs the working tree instead of skipping forever.
"""

import importlib.util
import os
import sys
import tempfile
import unittest
from types import ModuleType
from unittest import mock

_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import pygit2
from pygit2.enums import ResetMode

from core.exception import OcrInternalError
from core.ocr.baas_ocr_client import server_installer
from deploy.installer.git_backend import fetch_and_reset_branch

PAYLOAD = "BAAS_ocr_server.exe"
V1_CONTENT = b"MZ-v1-payload"
V2_CONTENT = b"MZ-v2-payload-longer"


def _make_source(root):
    """A tiny two-commit repository mimicking a prebuild branch."""
    source = os.path.join(root, "source")
    os.makedirs(source)
    repo = pygit2.init_repository(source)
    sig = pygit2.Signature("baas test", "baas@example.invalid")
    payload = os.path.join(source, PAYLOAD)
    with open(payload, "wb") as handle:
        handle.write(V1_CONTENT)
    index = repo.index
    index.add(PAYLOAD)
    index.write()
    repo.create_commit("HEAD", sig, sig, "v1", index.write_tree(), [])
    branch = repo.head.name.rsplit("/", 1)[-1]
    v1 = str(repo.head.target)
    with open(payload, "wb") as handle:
        handle.write(V2_CONTENT)
    index = repo.index
    index.add(PAYLOAD)
    index.write()
    repo.create_commit("HEAD", sig, sig, "v2", index.write_tree(), [repo.head.target])
    v2 = str(repo.head.target)
    return source, branch, v1, v2


class _ResetFailingRepo:
    """Delegates to a real repository but fails the hard reset."""

    def __init__(self, repo, error):
        self._repo = repo
        self._error = error

    def __getattr__(self, name):
        return getattr(self._repo, name)

    def reset(self, *args, **kwargs):
        raise self._error


class _ReferencesProxy:
    """Delegates to a real References; fails creates matching a target."""

    def __init__(self, references, owner):
        self._references = references
        self._owner = owner

    def __getattr__(self, name):
        return getattr(self._references, name)

    def __getitem__(self, name):
        return self._references[name]

    def __contains__(self, name):
        return name in self._references

    def create(self, name, target, force=False):
        if str(target) == self._owner._rollback_target:
            raise RuntimeError("ref restore blocked")
        return self._references.create(name, target, force=force)

    def delete(self, name):
        return self._references.delete(name)


class _RollbackFailingRepo:
    """Delegates to a real repository; the reset fails and so does the ref restore."""

    def __init__(self, repo, error, rollback_target):
        self._repo = repo
        self._error = error
        self._rollback_target = str(rollback_target)
        self.references = _ReferencesProxy(repo.references, self)

    def __getattr__(self, name):
        return getattr(self._repo, name)

    def reset(self, *args, **kwargs):
        raise self._error


class _LoggerStub:
    def __init__(self):
        self.messages = []

    def info(self, message, *args, **kwargs):
        self.messages.append(("info", str(message)))

    def error(self, message, *args, **kwargs):
        self.messages.append(("error", str(message)))

    def warning(self, message, *args, **kwargs):
        self.messages.append(("warning", str(message)))

    def has(self, level, fragment):
        return any(
            entry[0] == level and fragment in entry[1] for entry in self.messages
        )


class AndroidArchiveInstallTests(unittest.TestCase):
    def test_archive_installer_works_with_reset_only_apk(self):
        enums = ModuleType("pygit2.enums")
        enums.ResetMode = ResetMode
        spec = importlib.util.spec_from_file_location("android_installer", server_installer.__file__)
        installer = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {"pygit2.enums": enums}), \
                mock.patch("core.utils._IS_ANDROID_RUNTIME", True), \
                mock.patch("core.ocr.baas_ocr_client.android_paths._android_machine", return_value="aarch64"):
            spec.loader.exec_module(installer)
            self.assertEqual(installer.TARGET_BRANCH, "android-arm64-v8a")
            logger = _LoggerStub()
            with mock.patch.object(installer, "_install_android_prebuild") as install:
                installer.check_git(logger)
                install.assert_called_once_with(logger)


class RepoFixtureMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._root = self._tmp.name
        self._source, self._branch, self._v1, self._v2 = _make_source(self._root)
        self._install = os.path.join(self._root, "install")
        repo = pygit2.clone_repository(self._source, self._install)
        # The installation sits at the older revision, like a real install
        # that is one prebuild release behind.
        installed_oid = repo.revparse_single(self._v1).id
        repo.reset(installed_oid, ResetMode.HARD)
        repo.free()

    def _payload_path(self, root=None):
        return os.path.join(root or self._install, PAYLOAD)

    def _read_payload(self, root=None):
        with open(self._payload_path(root), "rb") as handle:
            return handle.read()


class FetchAndResetIntegrityTests(RepoFixtureMixin, unittest.TestCase):
    def test_failed_reset_restores_previous_branch_and_head(self):
        install = pygit2.Repository(self._install)
        self.addCleanup(install.free)
        proxy = _ResetFailingRepo(
            install,
            RuntimeError(
                "could not remove 'BAAS_ocr_server.exe': 拒绝访问。"
            ),
        )
        with self.assertRaises(RuntimeError):
            fetch_and_reset_branch(proxy, self._branch)
        # HEAD and the branch stayed at the installed revision, so the next
        # update still sees a stale SHA and retries instead of skipping.
        self.assertEqual(str(install.head.target), self._v1)
        self.assertEqual(install.head.name, f"refs/heads/{self._branch}")
        self.assertFalse(install.head_is_detached)
        self.assertEqual(
            str(install.references[f"refs/heads/{self._branch}"].target), self._v1
        )
        self.assertEqual(self._read_payload(), V1_CONTENT)

    def test_successful_reset_advances_branch_and_worktree(self):
        install = pygit2.Repository(self._install)
        self.addCleanup(install.free)
        result = fetch_and_reset_branch(install, self._branch)
        self.assertEqual(result, self._v2)
        self.assertEqual(str(install.head.target), self._v2)
        self.assertEqual(
            str(install.references[f"refs/heads/{self._branch}"].target), self._v2
        )
        self.assertEqual(self._read_payload(), V2_CONTENT)

    def test_failed_reset_removes_newly_created_branch(self):
        # A channel switch creates the target branch locally; when the reset
        # fails afterwards the created branch must not be left behind.
        install = pygit2.Repository(self._install)
        self.addCleanup(install.free)
        install.references.create("refs/heads/other", install.head.target, force=True)
        install.set_head("refs/heads/other")
        install.references.delete(f"refs/heads/{self._branch}")
        proxy = _ResetFailingRepo(install, RuntimeError("locked"))
        with self.assertRaises(RuntimeError):
            fetch_and_reset_branch(proxy, self._branch)
        self.assertNotIn(f"refs/heads/{self._branch}", install.references)
        self.assertEqual(install.head.name, "refs/heads/other")

    def test_failed_reset_on_unborn_head_restores_state(self):
        # An initialized repository may still have an unborn HEAD (no
        # commits yet); the service update path accepts that state as a
        # valid repository. The HEAD snapshot must not raise there, and a
        # failed reset must still restore the original unborn state.
        install_dir = os.path.join(self._root, "unborn-install")
        os.makedirs(install_dir)
        repo = pygit2.init_repository(install_dir)
        self.addCleanup(repo.free)
        repo.remotes.create("origin", self._source)
        self.assertTrue(repo.head_is_unborn)
        original_head = repo.references["HEAD"].target
        proxy = _ResetFailingRepo(repo, RuntimeError("locked"))
        with self.assertRaises(RuntimeError):
            fetch_and_reset_branch(proxy, self._branch)
        self.assertTrue(repo.head_is_unborn)
        self.assertEqual(repo.references["HEAD"].target, original_head)
        self.assertNotIn(f"refs/heads/{self._branch}", repo.references)

    def test_successful_update_on_unborn_head(self):
        # The same valid-but-unborn state must still update normally.
        install_dir = os.path.join(self._root, "unborn-update")
        os.makedirs(install_dir)
        repo = pygit2.init_repository(install_dir)
        self.addCleanup(repo.free)
        repo.remotes.create("origin", self._source)
        result = fetch_and_reset_branch(repo, self._branch)
        self.assertEqual(result, self._v2)
        self.assertEqual(str(repo.head.target), self._v2)
        with open(os.path.join(install_dir, PAYLOAD), "rb") as handle:
            self.assertEqual(handle.read(), V2_CONTENT)

    def test_failed_reset_reports_rollback_failure(self):
        # When the rollback itself fails, the error must name it instead of
        # silently leaving the repository in an unknown state.
        install = pygit2.Repository(self._install)
        self.addCleanup(install.free)
        proxy = _RollbackFailingRepo(install, RuntimeError("locked"), self._v1)
        with self.assertRaises(RuntimeError) as ctx:
            fetch_and_reset_branch(proxy, self._branch)
        message = str(ctx.exception)
        self.assertIn("locked", message)
        self.assertIn("rollback failed", message)
        self.assertIn("may be inconsistent", message)
        self.assertIsInstance(ctx.exception.__cause__, RuntimeError)

    def test_partial_update_recovers_after_handle_release(self):
        # Three tracked files; the middle one is held open while the update
        # runs, so the hard reset fails partway (the first file is rewritten,
        # the locked one fails, the rest stay). After the handle is released
        # the retry must restore a consistent installation.
        source_dir = os.path.join(self._root, "multi-source")
        os.makedirs(source_dir)
        src = pygit2.init_repository(source_dir)
        sig = pygit2.Signature("baas test", "baas@example.invalid")
        names = ["a.txt", "b.txt", "c.txt"]

        def commit_all(suffix, message, parents):
            for name in names:
                with open(os.path.join(source_dir, name), "w") as handle:
                    handle.write(name + suffix)
            index = src.index
            for name in names:
                index.add(name)
            index.write()
            src.create_commit(
                "HEAD", sig, sig, message, index.write_tree(), parents
            )

        commit_all("-v1", "v1", [])
        v1 = str(src.head.target)
        branch = src.head.shorthand
        commit_all("-v2", "v2", [src.head.target])
        v2 = str(src.head.target)

        install_dir = os.path.join(self._root, "multi-install")
        install = pygit2.clone_repository(source_dir, install_dir)
        install.reset(pygit2.Oid(hex=v1), ResetMode.HARD)
        self.addCleanup(install.free)

        held = open(os.path.join(install_dir, "b.txt"), "rb")
        self.addCleanup(held.close)
        # pygit2 surfaces libgit2 file-lock failures as OSError.
        with self.assertRaises(OSError):
            fetch_and_reset_branch(install, branch)
        # The failed update rolled the refs back and left a partial tree.
        self.assertEqual(str(install.head.target), v1)
        self.assertEqual(install.head.shorthand, branch)
        for name, expected in (
            ("a.txt", "a.txt-v2"),
            ("b.txt", "b.txt-v1"),
            ("c.txt", "c.txt-v1"),
        ):
            with open(os.path.join(install_dir, name)) as handle:
                self.assertEqual(handle.read(), expected)

        held.close()
        result = fetch_and_reset_branch(install, branch)
        self.assertEqual(result, v2)
        self.assertEqual(str(install.head.target), v2)
        for name in names:
            with open(os.path.join(install_dir, name)) as handle:
                self.assertEqual(handle.read(), name + "-v2")


class TrackedDriftTests(RepoFixtureMixin, unittest.TestCase):
    def test_untracked_runtime_files_are_not_drift(self):
        os.makedirs(os.path.join(self._install, "config"), exist_ok=True)
        with open(
            os.path.join(self._install, "config", "global_setting.json"), "w"
        ) as handle:
            handle.write("{}")
        with open(os.path.join(self._install, "stray.txt"), "w") as handle:
            handle.write("x")
        self.assertFalse(server_installer._has_tracked_drift(self._install))

    def test_zero_filled_tracked_file_is_drift(self):
        # The Issue #161 shape: same length, all zero bytes.
        with open(self._payload_path(), "wb") as handle:
            handle.write(bytes(len(V1_CONTENT)))
        self.assertTrue(server_installer._has_tracked_drift(self._install))

    def test_clean_installation_is_not_drift(self):
        self.assertFalse(server_installer._has_tracked_drift(self._install))

    def test_same_length_corruption_with_restored_mtime_is_not_drift(self):
        # git's stat cache treats a same-size file carrying the original
        # mtime as unchanged, so the drift probe cannot see this corruption
        # shape. This documents the known limitation: the probe is a
        # git-status-style drift check, not a strict content-hash audit;
        # full hash verification would be required to catch it (possible
        # follow-up, deliberately out of scope here).
        path = self._payload_path()
        stat_before = os.stat(path)
        with open(path, "wb") as handle:
            handle.write(bytes(len(V1_CONTENT)))
        # Restore the exact 100ns timestamps; float seconds would round and
        # defeat the point of the experiment.
        os.utime(path, ns=(stat_before.st_atime_ns, stat_before.st_mtime_ns))
        self.assertFalse(server_installer._has_tracked_drift(self._install))


class CheckGitRepairTests(RepoFixtureMixin, unittest.TestCase):
    def _run_check_git(self):
        logger = _LoggerStub()
        with mock.patch.object(server_installer, "SERVER_BIN_DIR", self._install), \
                mock.patch.object(server_installer, "OCR_SERVER_PREBUILD_URL", self._source), \
                mock.patch.object(server_installer, "TARGET_BRANCH", self._branch), \
                mock.patch.object(
                    server_installer, "remote_branch_sha",
                    lambda url, branch: self._v1,
                ):
            server_installer.check_git(logger)
        return logger

    def test_drifted_files_are_repaired(self):
        with open(self._payload_path(), "wb") as handle:
            handle.write(bytes(len(V1_CONTENT)))
        logger = self._run_check_git()
        self.assertTrue(logger.has("warning", "repairing"))
        self.assertEqual(self._read_payload(), V1_CONTENT)

    def test_clean_installation_stays_skipped(self):
        logger = self._run_check_git()
        self.assertTrue(logger.has("info", "No updates available"))
        self.assertEqual(self._read_payload(), V1_CONTENT)

    def test_unavailable_remote_still_repairs_drift(self):
        # The repair is local: when the prebuild remote cannot be reached,
        # drifted tracked files must still heal instead of staying broken.
        with open(self._payload_path(), "wb") as handle:
            handle.write(bytes(len(V1_CONTENT)))

        def _unreachable(url, branch):
            raise OSError("network down")

        logger = _LoggerStub()
        with mock.patch.object(server_installer, "SERVER_BIN_DIR", self._install), \
                mock.patch.object(server_installer, "OCR_SERVER_PREBUILD_URL", self._source), \
                mock.patch.object(server_installer, "TARGET_BRANCH", self._branch), \
                mock.patch.object(server_installer, "remote_branch_sha", _unreachable):
            server_installer.check_git(logger)
        self.assertTrue(logger.has("warning", "not found"))
        self.assertTrue(logger.has("warning", "repairing"))
        self.assertEqual(self._read_payload(), V1_CONTENT)

    @unittest.skipUnless(sys.platform == "win32", "Windows file locking required")
    def test_failed_repair_keeps_the_recorded_revision(self):
        # A process holding the executable blocks the repair reset; the
        # error must surface and the recorded revision must stay intact.
        with open(self._payload_path(), "wb") as handle:
            handle.write(bytes(len(V1_CONTENT)))
        held = open(self._payload_path(), "rb")
        self.addCleanup(held.close)
        logger = _LoggerStub()
        with mock.patch.object(server_installer, "SERVER_BIN_DIR", self._install), \
                mock.patch.object(server_installer, "OCR_SERVER_PREBUILD_URL", self._source), \
                mock.patch.object(server_installer, "TARGET_BRANCH", self._branch), \
                mock.patch.object(
                    server_installer, "remote_branch_sha",
                    lambda url, branch: self._v1,
                ):
            with self.assertRaises(OcrInternalError):
                server_installer.check_git(logger)
        repo = pygit2.Repository(self._install)
        try:
            self.assertEqual(str(repo.head.target), self._v1)
            self.assertEqual(repo.head.name, f"refs/heads/{self._branch}")
        finally:
            repo.free()


if __name__ == "__main__":
    unittest.main()

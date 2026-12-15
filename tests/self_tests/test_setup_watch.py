import asyncio
import contextlib
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

from watchfiles import awatch

from deploy.installer.toml_config import TOML_Config
from service.conf.manager import ConfigManager
from service.update.setup_io import read_setup_toml


class SetupWatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_repeated_replacements_reach_running_watcher(self):
        await self._assert_updates(initial_value="stable", values=("dev", "stable"))

    async def test_creation_and_replacement_reach_running_watcher(self):
        await self._assert_updates(initial_value=None, values=("stable", "dev"))

    async def _assert_updates(self, *, initial_value, values):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            setup = root / "setup.toml"

            def create(channel):
                setup.write_text(f'[General]\nchannel = "{channel}"\n', encoding="utf-8")

            if initial_value is not None:
                create(initial_value)
            manager = ConfigManager(root, asyncio.get_running_loop())
            updates = await manager.subscribe_updates()
            ready = asyncio.Event()

            async def observed_watch(*paths, **kwargs):
                async for changes in awatch(
                    *paths, **kwargs, force_polling=False,
                    rust_timeout=100, yield_on_timeout=True,
                ):
                    if paths == (root,) or setup in paths:
                        ready.set()
                    if changes:
                        yield changes

            with patch("service.conf.manager.awatch", observed_watch), patch(
                "service.conf.manager.read_setup_toml", partial(read_setup_toml, setup),
            ):
                if initial_value is not None:
                    snapshot = await manager.get_snapshot("setup_toml", None)
                    self.assertEqual(snapshot.data["channel"], initial_value)
                task = asyncio.create_task(manager.watch_filesystem())
                try:
                    await asyncio.wait_for(ready.wait(), timeout=5)
                    for value in values:
                        if setup.exists():
                            TOML_Config(setup).set_and_save("General.channel", value)
                        else:
                            create(value)
                        async def wait_for_written_channel():
                            while True:
                                msg = await updates.get()
                                if msg["resource"] != "setup_toml":
                                    continue
                                for op in msg["ops"]:
                                    if op["path"] == "/channel" and op["value"] == value:
                                        return msg
                                    if op["path"] == "" and op["value"].get("channel") == value:
                                        return msg

                        message = await asyncio.wait_for(wait_for_written_channel(), timeout=5)
                        self.assertEqual(message["origin"], "filesystem")
                        snapshot = await manager.get_snapshot("setup_toml", None)
                        self.assertEqual(snapshot.data["channel"], value)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task

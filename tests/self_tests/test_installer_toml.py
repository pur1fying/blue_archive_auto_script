import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy.installer import toml_config


class InstallerTomlTests(unittest.TestCase):
    def test_write_failure_preserves_existing_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "setup.toml"
            original = b'[General]\nchannel = "stable"\n'
            path.write_bytes(original)
            if os.name == "posix":
                path.chmod(0o640)
            config = toml_config.TOML_Config(path)
            config.set("General.channel", "dev")

            def interrupt(_data, stream):
                stream.write(b"[General]\n")
                raise OSError("simulated write failure")

            with patch.object(toml_config.tomli_w, "dump", side_effect=interrupt):
                with self.assertRaisesRegex(OSError, "simulated write failure"):
                    config.save()
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(path.parent.iterdir()), [path])

            config.save()
            self.assertEqual(toml_config.TOML_Config(path).get("General.channel"), "dev")
            self.assertEqual(list(path.parent.iterdir()), [path])
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)

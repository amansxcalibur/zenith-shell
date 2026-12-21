import os
import sys
import json
import atexit
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from loguru import logger

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# loading the config saves it, keep that away from the real one
if "config.config" not in sys.modules:
    os.environ["HOME"] = tempfile.mkdtemp(prefix="zenith-test-home-")
    os.environ.pop("XDG_CONFIG_HOME", None)
    atexit.register(shutil.rmtree, os.environ["HOME"], True)

from config import config as config_module
from config.config import DEFAULTS, ConfigManager


class ConfigTest(unittest.TestCase):
    def setUp(self):
        logger.disable("config")
        self.addCleanup(logger.enable, "config")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.json"
        for name, value in (
            ("CONFIG_FILE", str(self.path)),
            ("USER_CONFIG_DIR", tmp.name),
        ):
            patcher = mock.patch.object(config_module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(ConfigManager, "_notify")
        self.notify = patcher.start()
        self.addCleanup(patcher.stop)

    def load(self, data: dict) -> ConfigManager:
        self.path.write_text(json.dumps(data))
        return ConfigManager()

    def read_saved(self) -> dict:
        return json.loads(self.path.read_text())


class ExampleTest(ConfigTest):
    def test_example_matches_a_fresh_config(self):
        ConfigManager()
        example = json.loads((ROOT / "examples/config.json").read_text())
        self.assertEqual(example, self.read_saved(), "update examples/config.json")


class I3KeysRenameTest(ConfigTest):
    def test_custom_gaps_and_borders_survive(self):
        old = {
            "gaps": {"enabled": False, "props": {"outer": 11, "inner": 7}},
            "borders": {
                "enabled": False,
                "props": {"border_width": 5, "corner_radius": 4, "smart_borders": False},
                "theme_colors": False,
            },
        }
        config = self.load({"i3": old})
        self.assertEqual(config.get("wm"), old)
        self.assertIsNone(config.get("i3"))
        self.assertEqual(self.read_saved()["wm"], old)
        self.assertNotIn("i3", self.read_saved())

    def test_missing_values_get_defaults(self):
        config = self.load({"i3": {"gaps": {"props": {"outer": 11}}}})
        self.assertEqual(config.get("wm.gaps.props"), {"outer": 11, "inner": 0})
        self.assertEqual(config.get("wm.borders"), DEFAULTS["wm"]["borders"])

    def test_matugen_still_migrates(self):
        config = self.load({"i3": {"borders": {"matugen": False}}})
        self.assertIs(config.get("wm.borders.theme_colors"), False)
        self.assertNotIn("matugen", config.get("wm.borders"))

    def test_new_keys_win_over_old_ones(self):
        config = self.load(
            {
                "wm": {"gaps": {"props": {"outer": 20}}},
                "i3": {"gaps": {"props": {"outer": 11}}},
            }
        )
        self.assertEqual(config.get("wm.gaps.props.outer"), 20)
        self.assertIsNone(config.get("i3"))

    def test_second_load_changes_nothing(self):
        self.load({"i3": {"gaps": {"props": {"outer": 11}}}})
        saved = self.path.read_text()
        config = ConfigManager()
        self.assertEqual(config.get("wm.gaps.props.outer"), 11)
        self.assertEqual(self.path.read_text(), saved)

    def test_broken_values_fall_back_to_defaults(self):
        for broken in (None, "nope", [], {"gaps": None, "borders": 3}):
            with self.subTest(i3=broken):
                self.notify.reset_mock()
                config = self.load({"i3": broken})
                self.assertEqual(config.get("wm"), DEFAULTS["wm"])
                self.notify.assert_called_once()
                self.assertEqual(self.read_saved(), {"i3": broken})


if __name__ == "__main__":
    unittest.main()

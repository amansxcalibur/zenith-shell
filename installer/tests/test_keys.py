import os
import re
import sys
import atexit
import shutil
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# loading the config saves it, keep that away from the real one
if "config.config" not in sys.modules:
    os.environ["HOME"] = tempfile.mkdtemp(prefix="zenith-test-home-")
    os.environ.pop("XDG_CONFIG_HOME", None)
    atexit.register(shutil.rmtree, os.environ["HOME"], True)

from wm.i3 import I3WM, _adapt_system_config
from wm.keys import Chord, ChordError, get_mod_choice, parse_chord
from wm.hyprland import HyprlandWM, adapt_system_config
from config.bindings import find_keybinding_conflicts, hydrate_binding_config


class ParseChordTest(unittest.TestCase):
    def test_parses_modifiers_and_key(self):
        self.assertEqual(parse_chord("Mod+Shift+n"), Chord(("Mod", "Shift"), "n"))

    def test_old_dollar_mod_still_reads(self):
        self.assertEqual(parse_chord("$mod+d"), Chord(("Mod",), "d"))

    def test_accepts_wm_spellings(self):
        self.assertEqual(
            parse_chord("Mod4+control+Return"), Chord(("Super", "Ctrl"), "Return")
        )
        self.assertEqual(parse_chord("SUPER + ALT + d"), Chord(("Super", "Alt"), "d"))

    def test_keys_in_any_case_come_out_as_xkb_spells_them(self):
        cases = {
            "N": "n",
            "escape": "Escape",
            "RETURN": "Return",
            "Space": "space",
            "f1": "F1",
            "xf86audiomute": "XF86AudioMute",
            "kp_enter": "KP_Enter",
        }
        for typed, name in cases.items():
            with self.subTest(typed=typed):
                self.assertEqual(parse_chord(f"Mod+{typed}").key, name)

    def test_tidies_to_one_spelling(self):
        self.assertEqual(
            str(parse_chord("super + SHIFT+control+escape")), "Super+Shift+Ctrl+Escape"
        )
        self.assertEqual(str(parse_chord("$mod+N")), "Mod+n")

    def test_bare_key(self):
        self.assertEqual(parse_chord("XF86AudioMute"), Chord((), "XF86AudioMute"))

    def test_says_what_is_wrong(self):
        cases = {
            "": "Missing the key",
            "Mod+": "Missing the key",
            "+d": "Missing a modifier",
            "Hyper+d": "Unknown modifier 'Hyper'",
            "Mod+$mod+d": "Mod is in there twice",
            "Mod+Shift": "Ends on a modifier, add a key",
            "Mod+mouse:272": "Unknown key 'mouse:272'",
            "Mod+notakey": "Unknown key 'notakey'",
            "--release $mod+x": "Unknown modifier '--release $mod'",
        }
        for keys, error in cases.items():
            with (
                self.subTest(keys=keys),
                self.assertRaisesRegex(ChordError, f"^{re.escape(error)}$"),
            ):
                parse_chord(keys)


class ModChoiceTest(unittest.TestCase):
    def test_reads_any_case_and_falls_back_to_super(self):
        self.assertEqual(get_mod_choice("ALT"), "Alt")
        self.assertEqual(get_mod_choice("hyper"), "Super")
        self.assertEqual(get_mod_choice(None), "Super")

    def test_with_mod_drops_the_repeat(self):
        self.assertEqual(
            parse_chord("Mod+Super+d").with_mod("Super"), Chord(("Super",), "d")
        )


class TranslateKeysTest(unittest.TestCase):
    def test_i3_writes_the_real_key(self):
        self.assertEqual(
            I3WM().translate_keys("Mod+Super+Alt+Ctrl+Shift+k", "Ctrl"),
            "Ctrl+Mod4+Mod1+Shift+k",
        )
        self.assertEqual(I3WM().translate_keys("Mod+d", "Alt"), "Mod1+d")

    def test_hyprland_writes_the_real_key(self):
        self.assertEqual(
            HyprlandWM().translate_keys("Mod+Shift+N", "Alt"), "ALT + SHIFT + n"
        )
        self.assertEqual(
            HyprlandWM().translate_keys("mod1+Return", "Super"), "ALT + Return"
        )

    def test_unusable_keys_raise(self):
        with self.assertRaises(ChordError):
            I3WM().translate_keys("--release $mod+x", "Alt")


class SystemConfigTest(unittest.TestCase):
    def test_i3_resolves_both_sides(self):
        text = "set $mod Mod4\nbindsym $mod+d exec dmenu\nbindsym Mod1+d exec other\n"
        lines = _adapt_system_config(text, ["Mod4+d"]).splitlines()
        self.assertTrue(lines[1].startswith("# replaced"))
        self.assertFalse(lines[2].startswith("# replaced"))

    def test_hyprland_compares_against_main_mod(self):
        text = 'hl.bind(mainMod .. " + D", x)\n'
        self.assertTrue(
            adapt_system_config(text, ["SUPER + d"]).startswith("-- replaced")
        )
        self.assertFalse(
            adapt_system_config(text, ["ALT + d"]).startswith("-- replaced")
        )


class BindingConfigTest(unittest.TestCase):
    def test_saved_dollar_mod_becomes_mod(self):
        bindings = hydrate_binding_config({"wm": {"pill.open": "$mod+Shift+d"}})
        self.assertEqual(bindings["wm"]["pill.open"], "Mod+Shift+d")

    def test_old_i3_table_moves_to_wm(self):
        bindings = hydrate_binding_config({"i3": {"pill.open": "$mod+Shift+d"}})
        self.assertEqual(bindings["wm"]["pill.open"], "Mod+Shift+d")
        self.assertNotIn("i3", bindings)

    def test_stale_i3_table_dropped_next_to_wm(self):
        bindings = hydrate_binding_config(
            {"wm": {"pill.open": "Mod+x"}, "i3": {"pill.open": "$mod+Shift+d"}}
        )
        self.assertEqual(bindings["wm"]["pill.open"], "Mod+x")
        self.assertNotIn("i3", bindings)

    def test_unusable_binding_resets_to_default(self):
        bindings = hydrate_binding_config({"wm": {"pill.open": "--release $mod+x"}})
        self.assertEqual(bindings["wm"]["pill.open"], "Mod+d")

    def test_mod_and_its_key_clash(self):
        bindings = hydrate_binding_config({"mod": "Alt", "wm": {"pill.open": "Alt+p"}})
        clashes = [
            {b.action for b in group} for group in find_keybinding_conflicts(bindings)
        ]
        self.assertIn({"pill.open", "pill.toggle_power_menu"}, clashes)


if __name__ == "__main__":
    unittest.main()

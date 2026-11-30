import sys
import json
import tempfile
import unittest
from pathlib import Path
from string import Template
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config.exports.palette import TEMPLATE_DIR, get_rgba, get_palette
from config.exports.gtk import (
    BACKDROP_BLUR,
    render_gtk4,
    get_export_path,
    write_gtk_themes,
    render_gtk3_file_chooser,
)
from config.exports.foot import render_foot, render_colors, write_foot_theme

DARK = ROOT / "examples" / "theme" / "dark.css"
LIGHT = ROOT / "examples" / "theme" / "light.css"
CATPPUCCIN = ROOT / "config" / "catppuccin"


def get_catppuccin_palette(flavor: str, mode: str) -> dict[str, str]:
    colors = json.loads((CATPPUCCIN / "palettes.json").read_text())[flavor]
    template = Template((CATPPUCCIN / "templates" / f"colors.{mode}.css").read_text())
    return get_palette(template.substitute(colors, accent=colors["mauve"]))


class TempExportDirs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for target in ("config.exports.gtk.GTK_DIR", "config.exports.foot.FOOT_DIR"):
            patcher = mock.patch(target, Path(tmp.name))
            patcher.start()
            self.addCleanup(patcher.stop)


class PaletteTests(unittest.TestCase):
    def test_palette_resolves_references(self):
        palette = get_palette(
            ":vars {\n  --a: #111111; /* note */\n  --b: alpha(var(--a), 0.2);\n}"
        )
        self.assertEqual(palette["b"], "alpha(#111111, 0.2)")

    def test_rgba_reads_hex_and_alpha(self):
        self.assertEqual(get_rgba("#ff0080"), (255, 0, 128, 1.0))
        self.assertEqual(get_rgba("alpha(#ffffff, 0.2)"), (255, 255, 255, 0.2))
        self.assertIsNone(get_rgba("var(--nope)"))

    def test_rgba_reads_gtk_functions(self):
        self.assertEqual(get_rgba("mix(#000000, #ffffff, 0.5)"), (127.5, 127.5, 127.5, 1.0))
        self.assertEqual(
            get_rgba("mix(alpha(#000000, 0.5), #ffffff, 0.5)"),
            (127.5, 127.5, 127.5, 0.75),
        )
        self.assertEqual(get_rgba("shade(#808080, 0.5)")[:3], (64.0, 64.0, 64.0))
        self.assertIsNone(get_rgba("shade(#808080)"))
        self.assertIsNone(get_rgba("lighter(#808080, 0.5)"))

    def test_catppuccin_colors_are_all_readable(self):
        for flavor, mode in (("mocha", "dark"), ("latte", "light")):
            palette = get_catppuccin_palette(flavor, mode)
            unreadable = [k for k, v in palette.items() if get_rgba(v) is None]
            self.assertEqual(unreadable, [], flavor)


class GtkExportTests(TempExportDirs):
    def test_gtk4_has_both_modes(self):
        dark, light = get_palette(DARK.read_text()), get_palette(LIGHT.read_text())
        text = render_gtk4(dark, light)
        self.assertIn(f"--window-bg-color: {light['surface']};", text)
        self.assertIn("@media (prefers-color-scheme: dark)", text)
        self.assertIn(f"--window-bg-color: {dark['surface']};", text)
        self.assertNotIn("var(", text)

    def test_gtk4_skips_missing_keys(self):
        text = render_gtk4({"primary": "#ffffff"}, {})
        self.assertIn("--accent-bg-color: #ffffff;", text)
        self.assertNotIn("window-bg-color", text)

    def test_glass_is_translucent_and_asks_for_blur(self):
        dark, light = get_palette(DARK.read_text()), get_palette(LIGHT.read_text())
        text = render_gtk4(dark, light, is_glass=True)
        self.assertIn(BACKDROP_BLUR, text)
        self.assertIn("--headerbar-bg-color: transparent;", text)
        self.assertRegex(text, r"--view-bg-color: rgba\(\d+, \d+, \d+, 0\.8\);")
        self.assertNotIn(BACKDROP_BLUR, render_gtk4(dark, light))

    def test_catppuccin_latte_glass_is_translucent(self):
        latte = get_catppuccin_palette("latte", "light")
        text = render_gtk4({}, latte, is_glass=True)
        self.assertIn("--headerbar-bg-color: transparent;", text)

    def test_glass_without_glass_colors_stays_solid(self):
        text = render_gtk4({"surface": "#000000"}, {}, is_glass=True)
        self.assertIn("--view-bg-color: #000000;", text)

    def test_gtk3_file_chooser_is_filled_in(self):
        text = render_gtk3_file_chooser(get_palette(DARK.read_text()), True)
        self.assertIn("filechooser", text)
        self.assertNotIn("var(", text)

    def test_gtk3_glass_is_premixed_and_opaque(self):
        palette = get_palette(DARK.read_text())
        solid = render_gtk3_file_chooser(palette, True)
        glass = render_gtk3_file_chooser(palette, True, is_glass=True)
        self.assertNotEqual(solid, glass)
        self.assertNotIn("var(", glass)
        self.assertNotRegex(glass, r"rgba\([^)]*, 0(\.\d+)?\)")

    def test_gtk3_is_empty_when_colors_are_missing(self):
        self.assertEqual(render_gtk3_file_chooser({"primary": "#ffffff"}, True), "")

    def test_only_reports_gtk3_changes(self):
        dark, light = DARK.read_text(), LIGHT.read_text()
        self.assertTrue(write_gtk_themes(dark, light, True))
        self.assertFalse(write_gtk_themes(dark, light, True))
        self.assertTrue(write_gtk_themes(dark, light, False))


class FootExportTests(TempExportDirs):
    def test_foot_has_both_modes(self):
        dark, light = get_palette(DARK.read_text()), get_palette(LIGHT.read_text())
        text = render_foot(dark, light, is_dark=False)
        self.assertTrue(text.startswith("initial-color-theme=light\n"))
        dark_part, light_part = text.split("[colors-light]")
        self.assertIn(f"background={dark['surface'].removeprefix('#')}", dark_part)
        self.assertIn(f"background={light['surface'].removeprefix('#')}", light_part)
        self.assertNotIn("var(", text)
        self.assertNotIn("=#", text)

    def test_foot_keeps_every_catppuccin_line(self):
        template = (TEMPLATE_DIR / "foot.ini").read_text()
        slots = [line.split("=")[0] for line in template.splitlines() if "=" in line]
        for flavor, mode in (("mocha", "dark"), ("latte", "light")):
            text = render_colors(get_catppuccin_palette(flavor, mode))
            filled = [line.split("=")[0] for line in text.splitlines() if "=" in line]
            self.assertEqual(filled, slots, flavor)

    def test_foot_drops_missing_colors(self):
        text = render_colors({"surface": "alpha(#102030, 0.5)"})
        self.assertIn("background=102030", text)
        self.assertNotIn("foreground", text)

    def test_foot_only_writes_changes(self):
        dark, light = DARK.read_text(), LIGHT.read_text()
        self.assertTrue(write_foot_theme(dark, light, True))
        self.assertFalse(write_foot_theme(dark, light, True))
        self.assertTrue(write_foot_theme(dark, light, False))


if __name__ == "__main__":
    unittest.main()

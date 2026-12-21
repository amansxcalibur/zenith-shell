"""python3 -m unittest discover -s installer/tests"""  # :|

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from config.wm_conflicts import (
    find_wm_conflicts,
    get_niri_binds,
    parse_hyprland_binds,
    parse_i3_output,
    parse_sway_output,
)
from installer.backends import base
from installer.backends.base import Backend
from installer.cli import build_parser, normalize_argv
from installer.commands.steps import LAUNCHER
from installer.paths import COMPLETIONS, SHELL_PROCESS
from installer.wm import resolve_wms

COMPLETION_FILES = [source for source, _ in COMPLETIONS.values()]
LAUNCHER_COMMANDS = [
    "start",
    "stop",
    "restart",
    "status",
    "lock",
    "settings",
    "game-mode",
    "setup",
    "help",
]


def subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    return next(
        action.choices
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )


class FreshSystemTests(unittest.TestCase):
    def test_runs_without_third_party_packages(self):
        main = Path(__file__).resolve().parents[1] / "main.py"
        result = subprocess.run(
            [sys.executable, "-S", str(main), "--help"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class CompletionTests(unittest.TestCase):
    def test_every_command_and_option_is_completed(self):
        for path in COMPLETION_FILES:
            text = path.read_text()
            for word in LAUNCHER_COMMANDS:
                self.assertIn(word, text, path.name)
            for name, sub in subparsers(build_parser()).items():
                self.assertIn(name, text, path.name)
                for action in sub._actions:
                    if (
                        action.help == argparse.SUPPRESS
                        or "-h" in action.option_strings
                    ):
                        continue
                    longest = max(action.option_strings, key=len).lstrip("-")
                    self.assertIn(longest, text, f"{path.name}: {name}")

    def complete(self, *words: str) -> list[str]:
        script = (
            f'source "{COMPLETIONS["bash"][0]}"\n'
            'COMP_WORDS=(zenith-shell "$@"); COMP_CWORD=$(( $# ))\n'
            'COMPREPLY=(); _zenith_shell; printf "%s\\n" "${COMPREPLY[@]}"\n'
        )
        out = subprocess.run(
            ["bash", "-c", script, "bash", *words],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return out.split()

    def test_bash_completion(self):
        self.assertIn("setup", self.complete(""))
        self.assertIn("restart", self.complete("re"))
        self.assertEqual(self.complete("setup", "sy"), ["sync"])
        self.assertEqual(self.complete("setup", "sync", "--wm", "s"), ["sway"])
        self.assertEqual(self.complete("setup", "uninstall", "--p"), ["--purge"])
        self.assertNotIn("--purge", self.complete("setup", "sync", "--"))


class ArgumentTests(unittest.TestCase):
    def parse(self, *argv: str) -> argparse.Namespace:
        parser = build_parser()
        return parser.parse_args(normalize_argv(list(argv), parser))

    def test_command_can_come_after_options(self):
        args = self.parse("--wm", "i3", "sync")
        self.assertEqual((args.command, args.wm), ("sync", "i3"))

    def test_handover_from_older_installers_still_parses(self):
        args = self.parse(
            "update", "--after-pull", "--distro", "ubuntu", "--wm", "auto", "--yes"
        )
        self.assertTrue(args.after_pull and args.yes)

    def test_wm_all_means_every_wm(self):
        self.assertEqual(resolve_wms("all"), ["i3", "sway", "hyprland", "niri"])

    def test_purge_only_applies_to_uninstall(self):
        with self.assertRaises(SystemExit):
            self.parse("sync", "--purge")


class LauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = self.root / "calls"
        self.bin = self.root / "stubs"
        self.venv_bin = self.root / "venv" / "bin"
        self.bin.mkdir()
        self.venv_bin.mkdir(parents=True)
        for name, body in (
            ("pgrep", 'echo pgrep >> "$CALLS"; [ -e "$RUNNING" ] && echo 42'),
            ("pkill", 'echo pkill >> "$CALLS"; [ -e "$RUNNING" ] && rm "$RUNNING"'),
            ("fabric-cli", 'echo "fabric-cli $*" >> "$CALLS"; printf "$FABRIC_OUT"'),
        ):
            self.stub(self.bin / name, body)
        self.stub(
            self.venv_bin / "python", 'echo "python $* dir=$ZENITH_DIR" >> "$CALLS"'
        )
        self.launcher = self.root / "zenith-shell"
        self.launcher.write_text(
            LAUNCHER.replace("@INSTALL_DIR@", str(self.root))
            .replace("@VENV@", str(self.root / "venv"))
            .replace("@PROCESS@", SHELL_PROCESS)
        )

    @staticmethod
    def stub(path: Path, body: str) -> None:
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def run_launcher(self, *args: str, running: bool = False, fabric_out: str = ""):
        marker = self.root / "running"
        if running:
            marker.touch()
        env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "CALLS": str(self.calls),
            "RUNNING": str(marker),
            "FABRIC_OUT": fabric_out,
        }
        result = subprocess.run(
            ["bash", str(self.launcher), *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        calls = self.calls.read_text() if self.calls.exists() else ""
        return result, calls

    def test_unknown_word_does_not_start_the_shell(self):
        result, calls = self.run_launcher("statsu")
        self.assertEqual(result.returncode, 2)
        self.assertIn("zenith-shell status", result.stderr)
        self.assertNotIn("python", calls)

    def test_start_is_refused_while_running(self):
        result, calls = self.run_launcher(running=True)
        self.assertIn("already running", result.stdout)
        self.assertNotIn("python", calls)

    def test_restart_stops_then_starts(self):
        result, calls = self.run_launcher("restart", running=True)
        self.assertEqual(result.returncode, 0)
        self.assertLess(calls.index("pkill"), calls.index("python main.py"))

    def test_game_mode_defaults_to_toggle(self):
        result, calls = self.run_launcher("game-mode")
        self.assertEqual(result.returncode, 0)
        self.assertIn("GameModeService().toggle()", calls)

    def test_game_mode_on_and_off_are_explicit(self):
        for word, call in (("on", "set_enabled(True)"), ("off", "set_enabled(False)")):
            _, calls = self.run_launcher("game-mode", word)
            self.assertIn(f"GameModeService().{call}", calls)

    def test_game_mode_fails_when_the_call_raises(self):
        result, _ = self.run_launcher(
            "game-mode", "on", fabric_out="exception: NameError('x')"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("NameError", result.stderr)

    def test_game_mode_refuses_unknown_words(self):
        result, calls = self.run_launcher("game-mode", "status")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("fabric-cli", calls)

    def test_setup_exports_the_install_dir(self):
        _, calls = self.run_launcher("setup", "doctor")
        self.assertIn(f"installer/main.py doctor dir={self.root}", calls)


class WmConflictTests(unittest.TestCase):
    def test_i3_output_is_deduplicated_and_keeps_modifiers(self):
        output = (
            "ERROR: Duplicate keybinding in config file:\n"
            '  state mask 0x41 with keysym n, command "exec zenith-bar"\n'
            "ERROR: Duplicate keybinding in config file:\n"
            '  state mask 0x41 with keysym n, command "exec zenith-bar"\n'
        )
        conflicts = parse_i3_output(output)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0].key, "Shift+Mod4+n")
        self.assertEqual(conflicts[0].commands, ("exec zenith-bar",))

    def test_sway_output_names_both_commands(self):
        output = (
            "[INFO] [sway/commands/bind.c:287] Overwriting binding 'Mod4+d' "
            "for device '*' to `exec zenith-open` from `exec dmenu_run`\n"
        )
        conflicts = parse_sway_output(output)
        self.assertEqual(conflicts[0].key, "Mod4+d")
        self.assertEqual(conflicts[0].commands, ("exec zenith-open", "exec dmenu_run"))

    def test_hyprland_only_reports_keys_zenith_shares(self):
        def bind(key, mask=64, description="", **kinds):
            return {
                "modmask": mask,
                "key": key,
                "submap": "",
                "release": False,
                "description": description,
                "dispatcher": "exec_cmd",
                **kinds,
            }

        output = json.dumps(
            [
                bind("d", description="exec zenith open"),
                bind("D"),
                bind("p", description="exec zenith power"),
                bind("p", release=True),
                bind("n", description="exec zenith notifs"),
                bind("n", mask=65),
                bind("x"),
                bind("x"),
            ]
        )
        conflicts = parse_hyprland_binds(output)
        self.assertEqual([c.key for c in conflicts], ["SUPER+d"])
        self.assertEqual(conflicts[0].commands, ("exec zenith open", "exec_cmd"))
        self.assertEqual(parse_hyprland_binds("Couldn't connect"), [])

    def test_real_wms_follow_includes_and_ignore_modifier_order(self):
        for wm in ("i3", "sway"):
            if not shutil.which(wm):
                continue
            with self.subTest(wm=wm), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "theirs.conf").write_text("bindsym Shift+$mod+d exec theirs\n")
                (root / "ours.conf").write_text("bindsym $mod+Shift+d exec ours\n")
                (root / "other.conf").write_text("bindsym $mod+x exec other\n")
                main = root / "config"

                main.write_text(
                    "set $mod Mod4\n"
                    f"include {root}/theirs.conf\ninclude {root}/ours.conf\n"
                )
                conflicts = find_wm_conflicts(wm, main)
                self.assertEqual(len(conflicts), 1)
                self.assertIn("exec ours", conflicts[0].commands)

                main.write_text(
                    f"set $mod Mod4\ninclude {root}/other.conf\n"
                    f"include {root}/ours.conf\n"
                )
                self.assertEqual(find_wm_conflicts(wm, main), [])


    def test_niri_binds_survive_urls_and_braces_in_strings(self):
        binds = get_niri_binds(
            "binds {\n"
            '    Mod+B { spawn "xdg-open" "https://example.com"; }\n'
            '    Mod+C { spawn-sh "echo {"; } // { a comment\n'
            '    // Mod+X { spawn "x"; }\n'
            '    Mod+D { spawn "fuzzel"; }\n'
            "}\n"
            'spawn-at-startup "waybar"\n'
        )
        self.assertEqual([key for key, _ in binds.values()], ["Mod+B", "Mod+C", "Mod+D"])


class FakeBackend(Backend):
    PACKAGES = {"core": ["git", "power-profiles-daemon"]}  # noqa: RUF012

    def __init__(self, installed: set[str]):
        self.installed = installed

    def missing_pkgs(self, pkgs):
        return [p for p in pkgs if p not in self.installed]


class RivalTests(unittest.TestCase):
    def test_power_profiles_daemon_is_planned_without_rivals(self):
        plan = FakeBackend(set()).plan(["i3"])
        self.assertIn("power-profiles-daemon", plan.missing_pkgs)
        self.assertEqual(plan.skipped, {})

    def test_power_profiles_daemon_is_skipped_next_to_tlp_or_tuned(self):
        for rival in ("tlp", "tuned"):
            with self.subTest(rival=rival):
                plan = FakeBackend({rival}).plan(["i3"])
                self.assertNotIn("power-profiles-daemon", plan.pkgs)
                self.assertEqual(plan.skipped, {"power-profiles-daemon": rival})


class MesonBuildTests(unittest.TestCase):
    def build_in(self, source: str) -> list[list]:
        vendors = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, vendors)
        info = vendors / "gray" / "build" / "meson-info"
        info.mkdir(parents=True)
        info.joinpath("meson-info.json").write_text(
            json.dumps({"directories": {"source": source.format(vendors=vendors)}})
        )
        calls = []

        def run(cmd, **_):
            calls.append(cmd)
            if cmd[0] == "rm":
                shutil.rmtree(cmd[-1])

        with (
            mock.patch.object(base, "VENDOR_DIR", vendors),
            mock.patch.object(base, "run", run),
            mock.patch.object(Backend, "vendor", lambda _, name, url: vendors / name),
        ):
            FakeBackend(set()).build_meson("gray", "url")
        return calls

    def test_build_that_moved_with_the_clone_starts_over(self):
        calls = self.build_in("/old/clone/vendors/gray")
        self.assertEqual(calls[0][:2], ["rm", "-rf"])
        self.assertNotIn("--reconfigure", calls[1])

    def test_build_in_place_is_reconfigured(self):
        calls = self.build_in("{vendors}/gray")
        self.assertEqual(calls[0][:2], ["meson", "setup"])
        self.assertIn("--reconfigure", calls[0])


if __name__ == "__main__":
    unittest.main()

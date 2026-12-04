from loguru import logger
from dataclasses import dataclass, replace
from collections.abc import Iterable, Mapping

from .info import SHELL_NAME
import icons

from wm.keys import ChordError, get_mod_choice, parse_chord


class KeybindingValidationError(Exception):
    pass


@dataclass(frozen=True)
class KeyBinding:
    action: str
    key: str
    command: str | None = None  # None -> handled internally
    title: str | None = None  # for settings UI
    scope: str = "global"  # global | player | wifi | etc
    icon: str = "\ue11f"


WM_KEYBINDINGS = [
    KeyBinding(
        action="pill.open",
        key="Mod+d",
        command=f'fabric-cli exec {SHELL_NAME} "pill.open()"',
        title="Open Pill",
        scope="wm",
        icon=icons.material.pill.symbol(),
    ),
    KeyBinding(
        action="pill.toggle_power_menu",
        key="Mod+p",
        command=f'fabric-cli exec {SHELL_NAME} "pill.toggle_power_menu()"',
        title="Toggle Power Menu",
        scope="wm",
        icon=icons.material.power.symbol(),
    ),
    KeyBinding(
        action="pill.cycle_modes",
        key="Mod+Shift+m",
        command=f'fabric-cli exec {SHELL_NAME} "pill.cycle_modes()"',
        title="Cycle Pill Modes",
        scope="wm",
        icon=icons.material.pill.symbol(),
    ),
    KeyBinding(
        action="notifications.toggle",
        key="Mod+n",
        command=f'fabric-cli exec {SHELL_NAME} "top_pill.toggle_notification()"',
        title="Toggle Notifications",
        scope="wm",
        icon=icons.material.notifications.symbol(),
    ),
    KeyBinding(
        action="top_bar.toggle_detach",
        key="Mod+Shift+n",
        command=f'fabric-cli exec {SHELL_NAME} "top_bar.toggle_detach()"',
        title="Toggle Controls Mode",
        scope="wm",
        icon=icons.material.arrows_up_down_circle.symbol(),
    ),
    KeyBinding(
        action="dock.toggle",
        key="Mod+Escape",
        command=f'fabric-cli exec {SHELL_NAME} "dockBar.toggle_visibility()"',
        title="Toggle Dock Visibility",
        scope="wm",
        icon=icons.material.dock_bottom.symbol(),
    ),
    KeyBinding(
        action="pill.toggle_player",
        key="Mod+u",
        command=f'fabric-cli exec {SHELL_NAME} "pill.toggle_player()"',
        title="Toggle Player",
        scope="wm",
        icon=icons.material.disc.symbol(),
    ),
]

PLAYER_KEYBINDINGS = [
    KeyBinding(
        action="player.play_pause",
        key="p",
        command=None,
        title="Play / Pause",
        scope="player",
        icon=icons.material.play_pause.symbol(),
    ),
    KeyBinding(
        action="player.prev",
        key="j",
        command=None,
        title="Previous Track",
        scope="player",
        icon=icons.material.skip_prev.symbol(),
    ),
    KeyBinding(
        action="player.skip_backward",
        key="k",
        command=None,
        title="Seek Backward",
        scope="player",
        icon=icons.material.fast_rewind.symbol(),
    ),
    KeyBinding(
        action="player.skip_forward",
        key="l",
        command=None,
        title="Seek Forward",
        scope="player",
        icon=icons.material.fast_forward.symbol(),
    ),
    KeyBinding(
        action="player.next",
        key="semicolon",
        command=None,
        title="Next Track",
        scope="player",
        icon=icons.material.skip_next.symbol(),
    ),
    KeyBinding(
        action="player.switch_next",
        key="Tab",
        command=None,
        title="Next Player",
        scope="player",
        icon=icons.material.transition_push.symbol(),
    ),
    KeyBinding(
        action="player.switch_prev",
        key="<Shift>ISO_Left_Tab",
        command=None,
        title="Previous Player",
        scope="player",
        icon=icons.material.transition_push.symbol(),
    ),
]

WIFI_KEYBINDINGS = [
    KeyBinding(
        action="wifi.rescan",
        key="r",
        command=None,
        title="Rescan Wi-Fi Networks",
        scope="wifi",
        icon=icons.material.wifi.symbol(),
    ),
]

WALLPAPER_KEYBINDINGS = [
    KeyBinding(
        action="wallpaper.scheme_prev",
        key="<Shift>Up",
        command=None,
        title="Previous scheme",
        scope="wallpaper",
        icon=icons.material.arrow_circle_up.symbol(),
    ),
    KeyBinding(
        action="wallpaper.scheme_next",
        key="<Shift>Down",
        command=None,
        title="Next scheme",
        scope="wallpaper",
        icon=icons.material.arrow_circle_down.symbol(),
    ),
    KeyBinding(
        action="wallpaper.scheme_open",
        key="<Shift>Right",
        command=None,
        title="Open scheme list",
        scope="wallpaper",
        icon=icons.material.arrow_drop_down_circle.symbol(),
    ),
    KeyBinding(
        action="wallpaper.move_up",
        key="Up",
        command=None,
        title="Move up",
        scope="wallpaper",
        icon=icons.material.north.symbol(),
    ),
    KeyBinding(
        action="wallpaper.move_down",
        key="Down",
        command=None,
        title="Move down",
        scope="wallpaper",
        icon=icons.material.south.symbol(),
    ),
    KeyBinding(
        action="wallpaper.move_left",
        key="Left",
        command=None,
        title="Move left",
        scope="wallpaper",
        icon=icons.material.west.symbol(),
    ),
    KeyBinding(
        action="wallpaper.move_right",
        key="Right",
        command=None,
        title="Move right",
        scope="wallpaper",
        icon=icons.material.east.symbol(),
    ),
    KeyBinding(
        action="wallpaper.activate",
        key="Return",
        command=None,
        title="Set wallpaper",
        scope="wallpaper",
        icon=icons.material.select_check_box.symbol(),
    ),
]

LAUNCHER_KEYBINDINGS = [
    KeyBinding(
        action="launcher.mode_prev",
        key="<Shift>Left",
        command=None,
        title="Previous mode",
        scope="launcher",
        icon=icons.material.arrow_circle_left.symbol(),
    ),
    KeyBinding(
        action="launcher.mode_next",
        key="<Shift>Right",
        command=None,
        title="Next mode",
        scope="launcher",
        icon=icons.material.arrow_circle_right.symbol(),
    ),
    KeyBinding(
        action="launcher.move_up",
        key="Up",
        command=None,
        title="Move up",
        scope="launcher",
        icon=icons.material.north.symbol(),
    ),
    KeyBinding(
        action="launcher.move_down",
        key="Down",
        command=None,
        title="Move down",
        scope="launcher",
        icon=icons.material.south.symbol(),
    ),
    KeyBinding(
        action="launcher.activate",
        key="Return",
        command=None,
        title="Launch App/Cmd",
        scope="launcher",
        icon=icons.material.rocket_launch.symbol(),
    ),
]

CLIPBOARD_KEYBINDINGS = [
    KeyBinding(
        action="clipboard.move_up",
        key="Up",
        command=None,
        title="Move up",
        scope="clipboard",
        icon=icons.material.north.symbol(),
    ),
    KeyBinding(
        action="clipboard.move_down",
        key="Down",
        command=None,
        title="Move down",
        scope="clipboard",
        icon=icons.material.south.symbol(),
    ),
    KeyBinding(
        action="clipboard.activate",
        key="Return",
        command=None,
        title="Copy entry",
        scope="clipboard",
        icon=icons.material.content_copy.symbol(),
    ),
    KeyBinding(
        action="clipboard.expand",
        key="<Shift>Return",
        command=None,
        title="Expand / collapse entry",
        scope="clipboard",
        icon=icons.material.open_in_full.symbol(),
    ),
    KeyBinding(
        action="clipboard.delete",
        key="<Shift>Delete",
        command=None,
        title="Delete entry",
        scope="clipboard",
        icon=icons.material.trash_material.symbol(),
    ),
]

NOTIFICATIONS_KEYBINDINGS = [
    KeyBinding(
        action="notifications.clear_all",
        key="<Shift>d",
        command=None,
        title="Clear all notifications",
        scope="notifications",
        icon=icons.material.trash_material.symbol(),
    ),
]


KEYBINDING_GROUPS: dict[str, list[KeyBinding]] = {
    "wm": WM_KEYBINDINGS,
    "player": PLAYER_KEYBINDINGS,
    "wifi": WIFI_KEYBINDINGS,
    "wallpaper": WALLPAPER_KEYBINDINGS,
    "launcher": LAUNCHER_KEYBINDINGS,
    "clipboard": CLIPBOARD_KEYBINDINGS,
    "notifications": NOTIFICATIONS_KEYBINDINGS,
}


def get_all_keybindings_default() -> list[KeyBinding]:
    bindings: list[KeyBinding] = []
    for group in KEYBINDING_GROUPS.values():
        bindings.extend(group)
    return bindings


def apply_keybinding_overrides(
    bindings: Iterable[KeyBinding],
    overrides: Mapping[str, str] | None,
) -> list[KeyBinding]:
    if not overrides:
        return list(bindings)

    if hasattr(overrides, "get_all"):
        overrides = overrides.get_all()

    return [
        replace(b, key=overrides[b.action]) if b.action in overrides else b
        for b in bindings
    ]


def hydrate_binding_config(bindings: dict) -> dict:
    """Fill in every missing binding with its default, in place."""

    def table(parent: dict, name: str) -> dict:
        if not isinstance(parent.get(name), dict):
            parent[name] = {}
        return parent[name]

    old_wm_dict = bindings.pop("i3", None)
    if "wm" not in bindings and isinstance(old_wm_dict, dict):
        bindings["wm"] = old_wm_dict
    wm_dict = table(bindings, "wm")
    modules_dict = table(bindings, "modules")

    for binding in get_all_keybindings_default():
        if binding.scope == "wm":
            scope_dict = wm_dict
        elif binding.scope is not None:
            scope_dict = table(modules_dict, binding.scope)
        else:
            continue
        if not isinstance(scope_dict.get(binding.action), str):
            scope_dict[binding.action] = binding.key
        elif binding.scope == "wm":
            try:
                scope_dict[binding.action] = str(
                    parse_chord(scope_dict[binding.action])
                )
            except ChordError as e:
                logger.warning(
                    "Reset {} to {}, {!r} isn't usable: {}",
                    binding.action,
                    binding.key,
                    scope_dict[binding.action],
                    e,
                )
                scope_dict[binding.action] = binding.key

    return bindings


def build_resolved_binding_instances(
    bindings_data: dict,
) -> dict[str, dict[str, KeyBinding]]:
    wm_overrides = bindings_data.get("wm", {})
    modules_overrides = bindings_data.get("modules", {})

    resolved = {}
    for scope, base_bindings in KEYBINDING_GROUPS.items():
        overrides = wm_overrides if scope == "wm" else modules_overrides.get(scope, {})
        resolved[scope] = {
            b.action: replace(b, key=overrides.get(b.action, b.key))
            for b in base_bindings
        }

    return resolved  # dict[scope, dict[action, KeyBinding]]


def _conflict_key(binding: KeyBinding, mod: str) -> str | tuple:
    # Mod+Shift+n == shift+super+N when Mod is Super
    if binding.scope == "wm":
        try:
            chord = parse_chord(binding.key).with_mod(mod)
        except ChordError:
            return binding.key
        return (*sorted(chord.modifiers), chord.key)
    return binding.key


def find_keybinding_conflicts(bindings_data: dict) -> list[list[KeyBinding]]:
    conflicts: list[list[KeyBinding]] = []
    mod = get_mod_choice(bindings_data.get("mod"))
    for scoped in build_resolved_binding_instances(bindings_data).values():
        by_key: dict[str | tuple, list[KeyBinding]] = {}
        for binding in scoped.values():
            by_key.setdefault(_conflict_key(binding, mod), []).append(binding)
        conflicts.extend(group for group in by_key.values() if len(group) > 1)
    return conflicts


def validate_keybindings(bindings: list[KeyBinding]) -> None:
    seen_keys = set()

    for b in bindings:
        if not b.key:
            raise KeybindingValidationError(f"Missing key for action {b.action}")
        if b.key in seen_keys:
            raise KeybindingValidationError(f"Duplicate keybinding: {b.key}")

        seen_keys.add(b.key)

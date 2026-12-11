from loguru import logger

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.stack import Stack
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from fabric.widgets.centerbox import CenterBox
from fabric.utils.helpers import exec_shell_command_async

from config.info import IS_WAYLAND, CONFIG_FILE, SHELL_NAME
from config.bindings import (
    KeyBinding,
    KeybindingValidationError,
    find_keybinding_conflicts,
)

import icons

from modules.wiggle_bar import WigglyArrow

from utils.ui_scale import scaled, scaled_font
from utils.colors import bind_theme
from utils.cursor import add_hover_cursor
from utils.helpers import get_display_path, format_accel_to_keybind

from widgets.max_width_box import MaxWidthBox
from widgets.fading_scrolled_window import FadingScrolledWindow
from widgets.glass_well import cut_page_out_of_well, fit_wm_corners
from widgets.elastic.elastic_scrolled_window import ElasticScrolledWindow
from widgets.variable_font_label import VariableIconLabel, VariableFontLabel
from widgets.shapes.expressive.morphing_shapes import AnimateShapeMorph

from wm import get_wm, glass_mode

from .state import state
from .base import TabConfig
from .tabs import (
    IconVariationsTab,
    FontVariationsTab,
    KeyBindingsTab,
    LauncherTab,
    PillDockTab,
    ShapesTab,
    I3Tab,
    AppearanceTab,
    SystemTab,
    AboutTab,
    zenith_version,
)
from .tabs.navigation import ShortcutButton

if IS_WAYLAND:
    from fabric.widgets.window import Window
else:
    from fabric.widgets.x11 import X11Window as Window

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk, GLib  # type: ignore

PAGE_WIDTH = scaled(600)
PAGE_HEIGHT = scaled(685)
PAGE_MIN_INSET = scaled(16)
WINDOW_WIDTH = scaled(1028)
SCREEN_MARGIN = scaled(48)


class SquareFrame(Gtk.AspectFrame):
    """An aspect frame that asks to be as tall as it is wide."""

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_get_preferred_height_for_width(self, width):
        return width, width


class SettingsWindow(Window):
    def __init__(self):
        if IS_WAYLAND:
            super().__init__(
                title=f"{SHELL_NAME}-settings",
                type="popup",
                visible=False,
            )
        else:
            super().__init__(
                layer="top",
                geometry="center",
                type_hint="normal",
                visible=False,
                sticky=False,
            )

        if glass_mode():
            self.add_style_class("glass")
            fit_wm_corners()
        bind_theme(self)

        self.buttons = {}
        self.stack = None
        self.shapes_box = None
        self.key_bindings_tab = KeyBindingsTab()
        self.tabs = self._register_tabs()

        self._build_ui()
        self._setup_events()

    def set_light_theme(self, enabled: bool) -> None:
        if enabled:
            self.add_style_class("light")
        else:
            self.remove_style_class("light")

    def _register_tabs(self) -> dict:
        return {
            "General": [
                TabConfig(
                    "dock_and_pill",
                    "Pill & Dock",
                    icons.material.monitor.symbol(),
                    lambda: PillDockTab().get_widget(),
                    "Appearance",
                ),
                TabConfig(
                    "appearance",
                    "Appearance",
                    icons.material.contrast.symbol(),
                    lambda: AppearanceTab().get_widget(),
                    "Appearance",
                ),
                TabConfig(
                    "i3wm",
                    get_wm().label,
                    icons.material.bento.symbol(),
                    lambda: I3Tab().get_widget(),
                    "Appearance",
                ),
                TabConfig(
                    "system",
                    "System",
                    icons.material.settings.symbol(),
                    lambda: SystemTab().get_widget(),
                    "Appearance",
                ),
            ],
            "Navigation": [
                TabConfig(
                    "key_bindings",
                    "Key Bindings",
                    icons.material.dictionary.symbol(),
                    lambda: self.key_bindings_tab.get_widget(),
                    "Appearance",
                ),
                TabConfig(
                    "launcher",
                    "Launcher",
                    icons.material.apps.symbol(),
                    lambda: LauncherTab().get_widget(),
                    "Appearance",
                ),
            ],
            "Typography": [
                TabConfig(
                    "icon_variations",
                    "Icon Variations",
                    icons.material.brightness_material.symbol(),
                    lambda: IconVariationsTab().get_widget(),
                    "Appearance",
                ),
                TabConfig(
                    "font_variations",
                    "Font Variations",
                    icons.material.font.symbol(),
                    lambda: FontVariationsTab().get_widget(),
                    "Appearance",
                ),
            ],
        }

    def _setup_events(self):
        # capture phase: buttons and scales would otherwise keep the click to themselves
        self._outside_click = Gtk.GestureMultiPress.new(self)
        self._outside_click.set_button(0)
        self._outside_click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._outside_click.connect("pressed", self._on_window_pressed)

        self.connect("delete-event", self.on_close)
        # before the first map, sway floats it at that size
        self._fit_to_monitor()

    def _on_window_pressed(self, _gesture, _n_press, x, y):
        """A click outside the focused entry or recording shortcut drops its focus."""
        focus = self.get_focus()
        if isinstance(focus, Gtk.Entry):
            area = focus.get_parent()  # its padding focuses the entry too
        elif isinstance(focus, ShortcutButton) and focus.is_recording:
            area = focus
        else:
            return

        coords = self.translate_coordinates(area, x, y)
        allocation = area.get_allocation()
        inside = (
            coords is not None
            and 0 <= coords[0] < allocation.width
            and 0 <= coords[1] < allocation.height
        )
        if not inside:
            self.set_focus(None)

    def _fit_to_monitor(self):
        display = Gdk.Display.get_default()
        # wayland has no primary monitor
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        workarea = monitor.get_workarea()
        width = min(WINDOW_WIDTH, workarea.width - 2 * SCREEN_MARGIN)
        self.set_size_request(width, -1)

        chrome = (
            self.get_preferred_height().natural_height
            - self.scrollable_window.get_preferred_height().natural_height
        )
        available = workarea.height - chrome - 2 * SCREEN_MARGIN
        page_height = max(1, min(PAGE_HEIGHT, available))
        # a cap, not a floor; gtk refuses a max under the min
        self.scrollable_window.set_min_content_height(-1)
        self.scrollable_window.set_max_content_height(page_height)
        self.set_default_size(width, chrome + page_height)

    def _build_ui(self):
        main_box = Box(name="settings", orientation="v", spacing=scaled(10))

        # header
        main_box.pack_start(self._create_header(), False, False, 0)

        # content
        content_box = Box(
            name="settings-content",
            orientation="h",
            spacing=scaled(12),
            h_expand=True,
            v_expand=True,
        )

        menu_box = self._create_sidebar()
        content_box.add(menu_box)

        self.scrollable_window = ElasticScrolledWindow(
            child=MaxWidthBox(
                PAGE_WIDTH + 2 * PAGE_MIN_INSET, h_align="center", children=self.stack
            ),
            h_expand=True,
            h_scrollbar_policy="never",  # else it clips the tab
            min_content_size=(-1, PAGE_HEIGHT),
            max_content_size=(-1, PAGE_HEIGHT),
        )
        self.scrolled_window_container = Box(
            name="settings-stack-container",
            h_expand=True,
            children=self.scrollable_window,
        )
        content_box.add(self.scrolled_window_container)
        if glass_mode():
            cut_page_out_of_well(content_box, self.scrolled_window_container)

        main_box.pack_start(content_box, True, True, 0)

        # footer
        main_box.pack_start(self._create_footer(), False, False, 0)

        self.children = main_box
        # hidden widgets measure 0
        main_box.show_all()

    def _create_header(self) -> EventBox:
        close_button = Button(
            name="settings-close-button",
            child=VariableIconLabel(
                name="close-label",
                style_classes="settings",
                icon_text=icons.material.close.symbol(),
            ),
            on_clicked=lambda b: self.on_close(None),
        )

        header = CenterBox(
            name="settings-header",
            center_children=VariableFontLabel(
                text="Settings", font_size=scaled_font(16)
            ),
            end_children=close_button,
        )

        # the header is the title bar: grab it to move the window
        grab_area = EventBox(events="button-press", child=header)
        grab_area.connect("button-press-event", self._on_header_pressed)
        return grab_area

    def _on_header_pressed(self, _widget, event) -> bool:
        # a double click's 2nd press arrives as its own event
        is_single_left = event.button == 1 and event.type == Gdk.EventType.BUTTON_PRESS
        if is_single_left and self.can_drag():
            self.begin_move_drag(
                event.button, int(event.x_root), int(event.y_root), event.time
            )
        return False

    def can_drag(self) -> bool:
        # moving unfullscreens it; skip maximized, Hyprland reports that for floating
        gdk_window = self.get_window()
        if gdk_window is None:
            return False
        return not gdk_window.get_state() & Gdk.WindowState.FULLSCREEN

    def _create_sidebar(self) -> Box:
        switch_box = self._create_tab_switcher()

        shapes_id = "shapes"
        aspect = SquareFrame(ratio=1.0, obey_child=False, xalign=0.5, yalign=1.0)
        aspect.set_vexpand(False)  # the free height goes above the version pill
        self.shapes_box = Box(
            h_expand=True,
            v_expand=True,
            children=[AnimateShapeMorph(name="settings-shapes-morph")],
        )
        aspect.add(
            Button(
                name="shapes-box",
                h_expand=True,
                v_expand=True,
                child=self.shapes_box,
                on_clicked=lambda: self.stack.set_visible_child_name(shapes_id),
            )
        )

        self.stack.add_titled(ShapesTab().get_widget(), shapes_id, "expressive-shapes")

        about_id = "about"
        version_pill = add_hover_cursor(
            Button(
                name="version-pill",
                child=Box(
                    spacing=scaled(6),
                    children=[
                        VariableIconLabel(
                            icon_text=icons.material.info.symbol(),
                            font_size=scaled_font(16),
                        ),
                        Label(label=zenith_version()),
                    ],
                ),
                h_align="start",
                tooltip_text="About Zenith",
                on_clicked=lambda b: self._on_tab_clicked(about_id),
            )
        )
        self.buttons[about_id] = version_pill  # marked checked while open
        self.stack.add_titled(AboutTab().get_widget(), about_id, "About")

        # the tab list scrolls instead of growing the window
        tab_list = FadingScrolledWindow(
            child=switch_box,
            fade=scaled(56),
            v_expand=True,
            propagate_height=False,
            h_scrollbar_policy="never",
        )
        return Box(orientation="v", children=[tab_list, version_pill, aspect])

    def _create_tab_switcher(self) -> Box:
        switch_box = Box(name="stack-switcher", orientation="v", spacing=scaled(2))
        self.stack = Stack(name="settings-stack")
        self.stack.set_interpolate_size(True)
        self.stack.set_homogeneous(False)
        self.stack.set_size_request(PAGE_WIDTH, -1)  # narrow tabs don't shrink
        self.stack.set_margin_start(PAGE_MIN_INSET)
        self.stack.set_margin_end(PAGE_MIN_INSET)

        for section_name, tabs in self.tabs.items():
            switch_box.pack_start(
                Label(
                    label=section_name,
                    h_align="start",
                    style_classes="section-subheading",
                ),
                False,
                False,
                0,
            )

            for tab_config in tabs:
                button = self._create_tab_button(tab_config)
                switch_box.pack_start(button, False, False, 0)
                self.stack.add_titled(
                    tab_config.widget, tab_config.id, tab_config.label
                )

        self.stack.connect("notify::visible-child-name", self._sync_checked_state)

        # init
        GLib.idle_add(lambda: self._sync_checked_state(self.stack, None))

        return switch_box

    def _sync_checked_state(self, stack, _):
        tab_id = stack.get_visible_child_name()

        for key, btn in self.buttons.items():
            btn.remove_style_class("checked")
            if tab_id == key:
                btn.add_style_class("checked")

    def _create_tab_button(self, tab_config: TabConfig) -> Button:
        box = Box(
            spacing=scaled(10),
            children=[
                VariableIconLabel(
                    icon_text=tab_config.icon, font_size=scaled_font(17), h_expand=False
                ),
                Label(
                    style_classes=["settings-option-label"],
                    label=tab_config.label,
                    h_expand=True,
                    h_align="start",
                ),
            ],
        )

        button = Button(
            style_classes=["settings-option-btn"],
            child=box,
            on_clicked=lambda b: self._on_tab_clicked(tab_config.id),
        )

        self.buttons[tab_config.id] = button

        return button

    def _create_footer(self) -> Box:
        save_btn = add_hover_cursor(
            Button(
                label="Save",
                style_classes=["settings-btn", "bright"],
                on_clicked=self.on_save,
            )
        )
        cancel_btn = add_hover_cursor(
            Button(
                label="Cancel",
                style_classes=["settings-btn"],
                on_clicked=lambda b: self.on_close(None),
            )
        )

        config_path_box = Box(
            v_align="center",
            children=Box(
                name="config-path-box",
                style_classes=["has-action"],
                spacing=scaled(10),
                children=[
                    Label(
                        name="config-path-label", label=get_display_path(CONFIG_FILE)
                    ),
                    Box(
                        size=(scaled(80), -1),
                        h_expand=True,
                        v_expand=True,
                        h_align="fill",
                        v_align="center",
                        orientation="v",
                        children=WigglyArrow(),
                    ),
                    self._create_copy_path_button(),
                ],
            ),
        )

        return Box(
            name="settings-footer",
            spacing=scaled(5),
            children=[config_path_box, Box(h_expand=True), cancel_btn, save_btn],
        )

    def _create_copy_path_button(self) -> Button:
        self._copy_path_icon = VariableIconLabel(
            icon_text=icons.material.content_copy.symbol()
        )
        self._copy_path_reset_id = 0
        return add_hover_cursor(
            Button(
                name="config-path-copy",
                child=self._copy_path_icon,
                tooltip_text="Copy config path",
                v_align="center",
                on_clicked=self._copy_config_path,
            )
        )

    def _copy_config_path(self, _button):
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(CONFIG_FILE, -1)
        clipboard.store()  # keep it after settings closes (needs a clipboard manager)

        self._copy_path_icon.set_icon(icons.material.check_material.symbol())
        self._copy_path_icon.add_style_class("copied")

        # restart the timer on repeated clicks so the tick doesn't flicker back early
        if self._copy_path_reset_id:
            GLib.source_remove(self._copy_path_reset_id)
        self._copy_path_reset_id = GLib.timeout_add(1500, self._reset_copy_path_icon)

    def _reset_copy_path_icon(self):
        self._copy_path_icon.set_icon(icons.material.content_copy.symbol())
        self._copy_path_icon.remove_style_class("copied")
        self._copy_path_reset_id = 0
        return GLib.SOURCE_REMOVE

    def _on_tab_clicked(self, tab_id: str):
        self.stack.set_visible_child_name(tab_id)

    def on_close(self, widget):
        if self.application:
            self.application.quit()
        else:
            self.destroy()

    def _scroll_to_widget(self, widget):
        # centers widget in the page
        def scroll(frame_clock):
            frame_clock.disconnect(handler_id)
            coords = widget.translate_coordinates(self.stack, 0, 0)
            if coords is None:
                return
            adjustment = self.scrollable_window.get_vadjustment()
            margin = (adjustment.get_page_size() - widget.get_allocated_height()) / 2
            adjustment.set_value(coords[1] - margin)

        handler_id = self.get_frame_clock().connect("after-paint", scroll)
        widget.queue_draw()

    def _validate_state_bindings(self):
        conflicts = find_keybinding_conflicts(state.get(["bindings"]) or {})
        if conflicts:
            raise KeybindingValidationError(
                "\n".join(self._describe_conflict(group) for group in conflicts)
            )

    def _describe_conflict(self, group: list[KeyBinding]) -> str:
        scope = group[0].scope
        if scope == "wm":
            scope_label = get_wm().label
        else:
            scope_label = scope.capitalize()
        key = format_accel_to_keybind(group[0].key).strip()
        titles = [binding.title for binding in group]
        actions = ", ".join(titles[:-1]) + f" and {titles[-1]}"
        return f"{scope_label}: {key} is used by {actions}"

    def _show_first_conflict(self):
        self.stack.set_visible_child_name("key_bindings")
        row = self.key_bindings_tab.get_first_conflict_row()
        if row:
            self._scroll_to_widget(row)

    def on_save(self, btn):
        try:
            self._validate_state_bindings()
            state.print_all()
            state.save_to_disk()
            state.reset()
            get_wm().write_keybinds()
            if self.key_bindings_tab.check_wm_conflicts():
                self._show_first_conflict()
                exec_shell_command_async(
                    [
                        "notify-send",
                        "-u",
                        "critical",
                        "-a",
                        "Zenith Settings",
                        "Keybinding conflict",
                        (
                            "Settings were saved, but a key is also used by your window "
                            "manager config. Rebind it or remove it from that config."
                        ),
                    ]
                )
                return
            exec_shell_command_async(
                "notify-send -a 'Zenith Settings' 'Settings saved' 'Restart zenith-shell to apply changes.'"
            )
            self.on_close(None)

        except KeybindingValidationError as e:
            logger.warning(f"Failed to save: {e}")
            self._show_first_conflict()
            # Passed as argv, and escaped because notification bodies are markup.
            body = GLib.markup_escape_text(f"{e}\nSettings were not saved.")
            exec_shell_command_async(
                [
                    "notify-send",
                    "-u",
                    "critical",
                    "-a",
                    "Zenith Settings",
                    "Duplicate keybindings",
                    body,
                ]
            )

        except Exception as e:
            logger.error(f"Failed to save: {e}")
            exec_shell_command_async(
                [
                    "notify-send",
                    "-a",
                    "Zenith Settings",
                    "Settings not saved",
                    GLib.markup_escape_text(str(e)),
                ]
            )

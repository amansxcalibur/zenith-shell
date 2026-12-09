from datetime import datetime, timedelta
from expressive_shapes.shapes import cookie_4, cookie_12, very_sunny

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.scale import Scale
from fabric.widgets.stack import Stack
from fabric.widgets.overlay import Overlay

import icons

from services.metrics import IoRates, MetricsProvider
from services.power_profiles import power_profiles_service

from utils.scale import scaled
from utils.colors import is_glass_shown

from widgets.page_tabs import PageTabs
from widgets.clipping_box import ClippingBox
from widgets.gapped_slider import cut_slider_gap
from widgets.variable_font_label import Font, VariableIconLabel, VariableFontLabel
from widgets.graphs import (
    AnimatedBarGraph,
    CircularGraph,
    LevelShape,
    MirroredBarGraph,
    SegmentedBar,
)

from gi.repository import GLib, Gtk  # type: ignore

HISTORY_MIN = 5
HISTORY_MAX = AnimatedBarGraph.MAX_HISTORY
HISTORY_DEF = 30
RING_MARGIN_MAX = scaled(22)
USAGE_ALERT = 90  # percent
USAGE_ALERT_CLEAR = 80
TEMP_CALM = 50  # celsius
TEMP_WARM = 70  # celsius
TEMP_ALERT = 90  # celsius

DIAL_SIZE = scaled(230)
TILE_GAP = scaled(8)
SECTION_GAP = scaled(10)
GRAPH_HEIGHT = scaled(110)
PAGE_TRANSITION_MS = 250

SHAPE_SIZE = scaled(56)


def format_bytes(value: float) -> str:
    for unit in ("B", "KB"):
        if value < 1024:
            return f"{value:.0f} {unit}"
        value /= 1024
    if value < 1024:
        return f"{value:.1f} MB" if value < 100 else f"{value:.0f} MB"
    return f"{value / 1024:.1f} GB"


def format_gb_ratio(used: float, total: float) -> str:
    used, total = used / 1024**3, total / 1024**3
    decimals = 1 if total < 100 else 0
    return f"{used:.{decimals}f} / {total:.{decimals}f} GB"


def get_duration_parts(seconds: float) -> list[tuple[int, str]]:
    minutes = int(seconds // 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return [(days, "d"), (hours, "h")]
    return [(hours, "h"), (minutes, "m")] if hours else [(minutes, "m")]


def _toggle_style_class(widget, name: str, is_on: bool) -> None:
    context = widget.get_style_context()
    (context.add_class if is_on else context.remove_class)(name)


class Metrics(Box):
    def __init__(self, **kwargs):
        super().__init__(name="metrics", spacing=SECTION_GAP, orientation="v", **kwargs)

        self.service = MetricsProvider()
        self._ring_disk = None  # disk % the rings were last styled for
        self._rates = IoRates()
        self._is_cpu_hot = False
        self._page_stacks: list[Stack] = []
        self._page = "memory"
        self.page_tabs = None

        self._build_widgets()
        self._build_layout()

        self.cpu_name_label.set_label(self.service.cpu_brand)
        self._animated_widgets = [
            self.mem_graph,
            self.net_graph,
            self.cpu_shape,
            self.temp_shape,
        ]
        self._sync_animations_to_power_profile()
        power_profiles_service.connect(
            "changed", self._sync_animations_to_power_profile
        )

        self.connect("map", self._on_map)
        GLib.timeout_add_seconds(1, self._sample_and_refresh)

    def _sync_animations_to_power_profile(self, *_) -> None:
        is_animated = power_profiles_service.active_profile != "power-saver"
        for widget in self._animated_widgets:
            widget.set_animated(is_animated)
        for stack in self._page_stacks:
            stack.set_transition_duration(PAGE_TRANSITION_MS if is_animated else 0)
        if self.page_tabs:
            self.page_tabs.set_animated(is_animated)

    def _build_widgets(self):
        cores, threads = self.service.get_cpu_counts()

        self.mem_graph = AnimatedBarGraph(HISTORY_DEF, size=(-1, GRAPH_HEIGHT))
        self.net_graph = MirroredBarGraph(
            format_value=lambda v: f"{format_bytes(v)}/s",
            history_seconds=HISTORY_DEF,
            size=(-1, GRAPH_HEIGHT),
        )
        for graph in (self.mem_graph, self.net_graph):
            graph.set_vexpand(True)
        self.cpu_circular_graph = CircularGraph(bar_count=threads)
        self.cpu_shape = LevelShape(cookie_12, very_sunny, name="metrics-cpu-shape")

        self.cpu_label = VariableFontLabel(
            text="--",
            v_align="center",
            style_classes="metrics-main-label",
            font_family=Font.GOOGLE_SANS_FLEX,
        )
        self.disk_label = VariableFontLabel(
            text="--",
            style_classes="metrics-main-label",
            font_family=Font.GOOGLE_SANS_FLEX,
        )
        self.disk_ratio_label = Label(label="-- / --", style_classes="metrics-sub-text")
        self.cores = Label(
            label=f"{cores}C · {threads}T",
            style_classes="metrics-sub-text",
            tooltip_text=f"{cores} cores, {threads} threads",
        )
        self.cpu_name_label = Label(
            label="--",
            style_classes="roboto",
            ellipsization="end",
            max_chars_width=20,
            h_expand=True,
        )
        self.cpu_name_label.set_xalign(0)
        self.cpu_name_label.set_tooltip_text(self.service.cpu_brand)

        self.temp_shape = LevelShape(
            cookie_4, cookie_12, very_sunny, name="metrics-temp-shape"
        )
        self.temp_shape.set_size_request(SHAPE_SIZE, SHAPE_SIZE)
        self.temp_shape.set_hexpand(False)
        self.temp_shape.set_vexpand(False)
        self.temp_label, self.temp_unit_label = self._make_tile_value("°C")
        self.temp_icon = VariableIconLabel(
            icon_text=icons.material.device_thermostat.symbol(), font_size=14
        )
        self.temp_state_label = Label(
            label="--", style_classes="metrics-stat-name", h_align="start"
        )

        self.mem_value_label = Label(style_classes="metrics-graph-value", label="--")
        self.mem_ratio_label = Label(
            label="",
            style_classes="metrics-graph-detail",
            ellipsization="end",
            max_chars_width=13,
        )
        self.mem_panel_icon = VariableIconLabel(
            icon_text=icons.material.memory.symbol(), font_size=14
        )

        self.mem_bar = SegmentedBar()
        self.mem_used_label = Label(label="--", style_classes="metrics-legend")
        self.mem_cache_label = Label(label="--", style_classes="metrics-legend")
        self.mem_free_label = Label(label="--", style_classes="metrics-legend")

        self.swap_label = Label(label="--", style_classes="roboto")

        self.net_down_label = Label(label="--", style_classes="metrics-legend")
        self.net_up_label = Label(label="--", style_classes="metrics-legend")
        self.net_peak_label = Label(
            label="", style_classes="metrics-graph-detail", h_align="end"
        )

        self.uptime_parts = [self._make_tile_value() for _ in range(2)]
        self.boot_label = Label(
            label="--", style_classes="metrics-stat-name", h_align="start"
        )

    # heavy number, light unit, sharing a baseline
    @staticmethod
    def _make_tile_value(unit: str = "") -> tuple[VariableFontLabel, VariableFontLabel]:
        number, unit_label = (
            VariableFontLabel(
                text=text,
                style_classes=style,
                font_family=Font.GOOGLE_SANS_FLEX,
                wght=weight,
            )
            for text, style, weight in (
                ("--", "metrics-tile-number", 800),
                (unit, "metrics-tile-unit", 300),
            )
        )
        for label in (number, unit_label):
            label.set_valign(Gtk.Align.BASELINE)
        return number, unit_label

    @staticmethod
    def _make_big_tile(
        icon: VariableIconLabel, title: str, value: list, caption: Label
    ) -> Box:
        return Box(
            style_classes=["metrics-tile", "metrics-big-tile"],
            orientation="v",
            h_expand=True,
            children=[
                Box(
                    spacing=scaled(4),
                    style_classes="metrics-tile-header",
                    children=[
                        icon,
                        Label(label=title, style_classes="metrics-stat-name"),
                    ],
                ),
                Box(v_expand=True, v_align="center", children=value),
                caption,
            ],
        )

    def _make_history_slider(self) -> Box:
        slider = Scale(
            name="slider-mui",
            style_classes="metrics-popup",
            orientation="h",
            h_expand=True,
            increments=(1, 1),
            min_value=HISTORY_MIN,
            max_value=HISTORY_MAX,
            value=HISTORY_DEF,
            tooltip_text="Seconds of history shown in the memory and network graphs",
        )
        cut_slider_gap(slider, radius=5)
        value_label = Label(
            label=f"{HISTORY_DEF}s", style_classes="metrics-graph-value"
        )

        def _on_history_changed(scale):
            seconds = int(scale.get_value())
            for graph in (self.mem_graph, self.net_graph):
                graph.set_history(seconds)
            value_label.set_label(f"{seconds}s")

        slider.connect("value-changed", _on_history_changed)
        return Box(
            spacing=scaled(8),
            children=[
                VariableIconLabel(
                    icon_text=icons.material.history.symbol(), font_size=14
                ),
                slider,
                value_label,
            ],
        )

    @staticmethod
    def _get_ring_style(margin: float) -> str:
        return f"padding:{2 * margin:.1f}px {margin:.1f}px 0 {margin:.1f}px; border-radius: 999px"

    @staticmethod
    def _make_stat(icon, label: Label, **kwargs) -> Box:
        return Box(
            spacing=scaled(3),
            children=[VariableIconLabel(icon_text=icon, font_size=13), label],
            **kwargs,
        )

    @staticmethod
    def _make_legend_item(dot_class: str, label: Label) -> Box:
        return Box(
            spacing=scaled(5),
            children=[
                Box(style_classes=["metrics-dot", dot_class], v_align="center"),
                label,
            ],
        )

    def _build_cpu_dial(self) -> ClippingBox:
        self.cpu_title = Box(
            style_classes="metrics-sub-text",
            h_align="center",
            spacing=scaled(4),
            children=[
                VariableIconLabel(icon_text=icons.material.cpu.symbol()),
                Label(label="CPU"),
            ],
        )
        return ClippingBox(
            size=DIAL_SIZE,
            v_align="center",
            name="metrics-cpu-dial",
            children=Overlay(
                h_expand=True,
                child=self.cpu_shape,
                overlays=[
                    self.cpu_circular_graph,
                    Box(
                        h_align="center",
                        v_align="center",
                        orientation="v",
                        children=[
                            self.cpu_title,
                            Box(h_align="center", children=[self.cpu_label]),
                            self.cores,
                        ],
                    ),
                ],
            ),
        )

    def _build_disk_rings(self) -> Box:
        m = RING_MARGIN_MAX
        disk_core = Box(
            h_expand=True,
            style_classes=["metrics-storage-circle", "active"],
            style="border-radius: 999px",
            children=Box(
                h_expand=True,
                v_align="center",
                orientation="v",
                children=[
                    Box(
                        style_classes="metrics-sub-text",
                        h_align="center",
                        spacing=scaled(4),
                        children=[
                            VariableIconLabel(icon_text=icons.material.disk.symbol()),
                            Label(label="Disk"),
                        ],
                    ),
                    self.disk_label,
                    self.disk_ratio_label,
                ],
            ),
        )
        self.ring_3 = Box(
            h_expand=True,
            style_classes="metrics-storage-circle",
            style=self._get_ring_style(m),
            children=disk_core,
        )
        self.ring_2 = Box(
            h_expand=True,
            style_classes="metrics-storage-circle",
            style=self._get_ring_style(m),
            children=self.ring_3,
        )
        self.ring_1 = Box(
            name="metrics-disk-dial",
            size=DIAL_SIZE,
            style_classes="metrics-storage-circle",
            style=self._get_ring_style(m),
            children=self.ring_2,
        )
        return self.ring_1

    def _make_memory_legend(self) -> Box:
        return Box(
            spacing=scaled(10),
            h_align="center",
            children=[
                self._make_legend_item("used", self.mem_used_label),
                self._make_legend_item("cache", self.mem_cache_label),
                self._make_legend_item("free", self.mem_free_label),
            ],
        )

    def _make_network_legend(self) -> Box:
        return Box(
            spacing=scaled(12),
            h_align="center",
            children=[
                self._make_legend_item("down", self.net_down_label),
                self._make_legend_item("up", self.net_up_label),
            ],
        )

    def _build_layout(self):
        self.page_tabs = PageTabs(
            [
                ("memory", self.mem_panel_icon, "Memory"),
                (
                    "network",
                    VariableIconLabel(
                        icon_text=icons.material.lan.symbol(), font_size=14
                    ),
                    "Network",
                ),
                (
                    "details",
                    VariableIconLabel(
                        icon_text=icons.material.monitoring.symbol(), font_size=14
                    ),
                    "Details",
                ),
            ],
            on_change=self._show_page,
        )

        self.page_stack = Stack(
            transition_type="slide-left-right",
            transition_duration=PAGE_TRANSITION_MS,
            v_expand=True,
        )
        self.page_stack.add_named(
            Box(
                orientation="v",
                spacing=scaled(8),
                children=[self.mem_graph, self.mem_bar, self._make_memory_legend()],
            ),
            "memory",
        )
        self.page_stack.add_named(
            Box(
                orientation="v",
                spacing=scaled(8),
                children=[self.net_graph, self._make_network_legend()],
            ),
            "network",
        )
        self.page_stack.add_named(self._build_details_page(), "details")

        self.summary_stack = Stack(
            transition_type="crossfade",
            transition_duration=PAGE_TRANSITION_MS,
            h_expand=True,
            h_align="end",
        )
        self.summary_stack.add_named(
            Box(
                h_align="end",
                spacing=scaled(6),
                children=[self.mem_ratio_label, self.mem_value_label],
            ),
            "memory",
        )
        self.summary_stack.add_named(self.net_peak_label, "network")
        self.summary_stack.add_named(Box(), "details")

        # swap only matters once it's in use, so it hides until then
        self.swap_stat = self._make_stat(
            icons.material.swap_vert.symbol(),
            self.swap_label,
            tooltip_text="Swap in use: memory is running low",
        )
        self.swap_stat.set_no_show_all(True)

        # the history slider has nothing to act on while Details is showing
        self.footer_stack = Stack(
            transition_type="crossfade", transition_duration=PAGE_TRANSITION_MS
        )
        self.footer_stack.add_named(self._make_history_slider(), "graphs")
        self.footer_stack.add_named(
            Box(
                style_classes="metrics-tile",
                spacing=scaled(12),
                children=[self.cpu_name_label, self.swap_stat],
            ),
            "details",
        )
        self._page_stacks = [self.page_stack, self.summary_stack, self.footer_stack]
        self._show_page(self._page)

        self.children = [
            Box(
                spacing=SECTION_GAP,
                children=[self._build_cpu_dial(), self._build_disk_rings()],
            ),
            Box(
                name="metrics-card",
                orientation="v",
                spacing=scaled(8),
                children=[
                    Box(
                        spacing=scaled(8),
                        children=[
                            Box(name="metrics-page-tabs", children=self.page_tabs),
                            self.summary_stack,
                        ],
                    ),
                    self.page_stack,
                    self.footer_stack,
                ],
            ),
        ]

    def _build_details_page(self) -> Box:
        temp_tile = self._make_big_tile(
            self.temp_icon,
            "Temperature",
            [
                self.temp_label,
                self.temp_unit_label,
                Box(h_expand=True),
                self.temp_shape,
            ],
            self.temp_state_label,
        )
        uptime_tile = self._make_big_tile(
            VariableIconLabel(icon_text=icons.material.schedule.symbol(), font_size=14),
            "Uptime",
            [label for part in self.uptime_parts for label in part],
            self.boot_label,
        )
        row = Box(spacing=TILE_GAP, children=[temp_tile, uptime_tile])
        row.set_homogeneous(True)
        return row

    def _show_page(self, page: str) -> None:
        self._page = page
        self.page_stack.set_visible_child_name(page)
        self.summary_stack.set_visible_child_name(page)
        self.footer_stack.set_visible_child_name(
            "details" if page == "details" else "graphs"
        )
        self.page_tabs.set_page(page)

        if self.get_mapped() and page == "details":
            self._update_details()

    def _on_map(self, *_) -> None:
        self._refresh_onscreen_values()

    def _sample_and_refresh(self) -> bool:
        _, mem, _ = self.service.get_metrics()
        self._rates = self.service.get_io_rates()

        # graphs keep sampling while hidden so their history has no gaps
        self.mem_graph.add_value(mem)
        self.net_graph.add_value(self._rates.net_down, self._rates.net_up)

        if self.get_mapped():
            self._refresh_onscreen_values()
            # measures since the last call, so an extra sample on map would span milliseconds
            self.cpu_circular_graph._update_targets(self.service.get_per_cpu_usage())

        return True

    def _refresh_onscreen_values(self) -> None:
        cpu, mem, disk = self.service.get_metrics()

        self._update_cpu(cpu)
        self._update_memory(mem)
        self._update_disk(disk)

        self.net_down_label.set_label(f"Down {format_bytes(self._rates.net_down)}/s")
        self.net_up_label.set_label(f"Up {format_bytes(self._rates.net_up)}/s")
        self.net_peak_label.set_label(f"peak {format_bytes(self.net_graph.peak)}/s")

        if self._page == "details":
            self._update_details()

    def _update_details(self) -> None:
        self._update_uptime(self.service.get_uptime_seconds())

        temp = self.service.get_cpu_temp()
        self.temp_label.set_label("N/A" if temp is None else f"{temp:.0f}")
        self.temp_unit_label.set_visible(temp is not None)
        self.temp_state_label.set_label(self._get_temp_state(temp))
        stage = 0.0 if temp is None else (temp - TEMP_CALM) / (TEMP_WARM - TEMP_CALM)
        heat = max(0.0, min(1.0, stage / self.temp_shape.stage_count))
        self.temp_shape.set_level(stage, heat)
        # expressive type: heavier as it heats up
        self.temp_label.set_variations(wght=600 + 50 * round(heat * 5))

        is_too_hot = temp is not None and temp >= TEMP_ALERT
        self._set_alert_icon(
            self.temp_icon, icons.material.device_thermostat.symbol(), is_too_hot
        )
        for widget in (self.temp_shape, self.temp_label):
            _toggle_style_class(widget, "alert", is_too_hot)

        swap_used, _ = self.service.get_swap()
        self.swap_label.set_label(format_bytes(swap_used))
        self.swap_stat.set_visible(swap_used > 0)

    def _update_uptime(self, seconds: float) -> None:
        parts = get_duration_parts(seconds)
        for index, (number, unit) in enumerate(self.uptime_parts):
            is_shown = index < len(parts)
            number.set_visible(is_shown)
            unit.set_visible(is_shown)
            if is_shown:
                number.set_label(str(parts[index][0]))
                unit.set_label(parts[index][1])

        boot = datetime.now() - timedelta(seconds=seconds)
        clock = boot.strftime("%I:%M %p").lstrip("0")
        self.boot_label.set_label(
            f"since {boot:%a} {clock}" if seconds >= 86400 else f"since {clock}"
        )

    @staticmethod
    def _get_temp_state(temp: float | None) -> str:
        if temp is None:
            return "No sensor"
        if temp >= TEMP_ALERT:
            return "Hot"
        return "Warm" if temp >= TEMP_WARM else "Normal"

    def _update_cpu(self, cpu: float) -> None:
        self.cpu_label.set_label(f"{cpu:.0f}%")
        # headline gets heavier as the machine works harder
        self.cpu_label.set_variations(wght=300 + 100 * round(cpu / 100 * 5))

        is_hot = cpu >= (USAGE_ALERT_CLEAR if self._is_cpu_hot else USAGE_ALERT)
        self._is_cpu_hot = is_hot
        self.cpu_shape.set_level(1.0 if is_hot else 0.0, cpu / 100)
        for widget in (self.cpu_shape, self.cpu_label, self.cores, self.cpu_title):
            _toggle_style_class(widget, "alert", is_hot)

    def _update_memory(self, mem: float) -> None:
        self.mem_value_label.set_label(f"{mem:.0f}%")
        self._set_alert_icon(
            self.mem_panel_icon, icons.material.memory.symbol(), mem >= USAGE_ALERT
        )

        used, cache, free, total = self.service.get_mem_breakdown()
        self.mem_ratio_label.set_label(format_gb_ratio(used, total))
        free_color = (
            ("on-surface", 0.12) if is_glass_shown() else ("surface-bright", 1.0)
        )
        self.mem_bar.set_segments(
            [
                (used / total, "primary", 1.0),
                (cache / total, "primary", 0.45),
                (free / total, *free_color),
            ]
        )
        self.mem_used_label.set_label(f"Used {format_bytes(used)}")
        self.mem_cache_label.set_label(f"Cache {format_bytes(cache)}")
        self.mem_free_label.set_label(f"Free {format_bytes(free)}")

    def _update_disk(self, disk: float) -> None:
        self.disk_label.set_label(f"{disk:.0f}%")
        used, total = self.service.get_disk_usage_gb()
        self.disk_ratio_label.set_label(f"{used:.0f} / {total:.0f} GB")

        if disk != self._ring_disk:
            self._ring_disk = disk
            margin = (1 - (disk / 100) ** 3) * RING_MARGIN_MAX
            style = self._get_ring_style(margin)
            for ring in (self.ring_1, self.ring_2, self.ring_3):
                ring.set_style(style)

    # alerts are never color alone, the icon turns into a warning sign too
    @staticmethod
    def _set_alert_icon(icon: VariableIconLabel, normal_symbol: str, is_alert: bool):
        icon.set_icon(icons.material.warning.symbol() if is_alert else normal_symbol)
        _toggle_style_class(icon, "metrics-alert-icon", is_alert)

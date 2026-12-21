import math
import time
import cairo
import requests
from loguru import logger
from dataclasses import dataclass

from fabric.widgets.box import Box
from fabric.widgets.stack import Stack
from fabric.widgets.label import Label
from fabric.widgets.button import Button
from fabric.widgets.overlay import Overlay
from fabric.widgets.eventbox import EventBox
from fabric.core.service import Service, Signal, Property

import icons

from svg import underscore, question_mark
from svg.weather import dark as weather_dark
from svg.weather import light as weather_light

from config.info import ROOT_DIR
from config.config import config

from services.theme import ThemeMode, ThemeService

from utils.cursor import add_hover_cursor
from utils.ui_scale import scaled, fit_chars
from utils.colors import get_css_variable, hex_to_rgb01

from widgets.overrides import Svg
from widgets.icon_slot import IconSlot
from widgets.loader import MaterialExpressiveLoader
from widgets.popup_window import SharedPopupWindow
from widgets.variable_font_label import Font, VariableIconLabel, VariableFontLabel

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, Gtk, GLib, Pango, PangoCairo, Rsvg  # type: ignore


@dataclass
class WeatherData:
    location: str = ""
    time: str = ""
    temp: str = "__"
    feels_like: str = ""
    emoji_name: str = "underscore"
    description: str = ""
    pressure: str = ""
    wind: str = ""
    humidity: str = ""

    @classmethod
    def from_open_meteo(cls, weather_json: dict, location_json: dict) -> "WeatherData":
        try:
            current = weather_json["current"]
            wmo_code = current["weather_code"]

            emoji_name, desc = cls._get_wmo_info(wmo_code)
            if not current.get("is_day", 1):
                emoji_name = cls._get_night_emoji(emoji_name)

            return cls(
                location=f"{location_json.get('city', 'Unknown')}",
                time=f"Updated {current['time'].split('T')[-1]}",
                temp=f"{round(current['temperature_2m'])}°",
                feels_like=f"{round(current['apparent_temperature'])}",
                emoji_name=emoji_name,
                description=desc,
                pressure=f"{current['surface_pressure']}hPa",
                wind=f"{current['wind_speed_10m']}km/h",
                humidity=f"{current['relative_humidity_2m']}%",
            )
        except (KeyError, IndexError, TypeError) as e:
            logger.error(f"Failed to parse weather data: {e}")
            return cls.error_state()

    @staticmethod
    def _get_wmo_info(code: int) -> tuple:
        mapping = {
            0: ("sunny", "Clear sky"),
            1: ("mostly_sunny", "Mostly clear"),
            2: ("partly_cloudy", "Partly cloudy"),
            3: ("cloudy", "Overcast"),
            45: ("fog", "Fog"),
            48: ("fog", "Icy fog"),
            # rain
            51: ("drizzle", "Light drizzle"),
            53: ("drizzle", "Moderate drizzle"),
            55: ("drizzle", "Heavy drizzle"),
            56: ("sleet_hail", "Light freezing drizzle"),
            57: ("sleet_hail", "Freezing drizzle"),
            61: ("drizzle", "Slight rain"),
            63: ("heavy_rain", "Moderate rain"),
            65: ("heavy_rain", "Heavy rain"),
            66: ("wintry_mix", "Light freezing rain"),
            67: ("wintry_mix", "Freezing rain"),
            80: ("drizzle", "Slight rain showers"),
            81: ("heavy_rain", "Moderate rain showers"),
            82: ("heavy_rain", "Violent rain showers"),
            # snow
            71: ("flurries", "Slight snow"),
            73: ("snow_showers", "Moderate snow"),
            75: ("heavy_snow", "Heavy snow"),
            77: ("icy", "Snow grains"),
            85: ("blowing_snow", "Light snow showers"),
            86: ("blizzard", "Snow showers"),
            95: ("thunderstorms", "Thunderstorm"),
            96: ("strong_thunderstorms", "Thunderstorm + Light hail"),
            99: ("strong_thunderstorms", "Thunderstorm + Hail"),
        }
        return mapping.get(code, ("question_mark", "Unknown"))

    @staticmethod
    def _get_night_emoji(emoji_name: str) -> str:
        return {
            "sunny": "clear_night",
            "mostly_sunny": "mostly_clear_night",
            "partly_cloudy": "partly_cloudy_night",
        }.get(emoji_name, emoji_name)

    def get_emoji(self, dark: bool = False):
        if self.emoji_name == "question_mark":
            return question_mark
        if self.emoji_name == "underscore":
            return underscore

        icon_module = weather_dark if dark else weather_light
        return getattr(icon_module, self.emoji_name, question_mark)

    @classmethod
    def error_state(cls) -> "WeatherData":
        return cls(temp="??", emoji_name=question_mark)


class WeatherService(Service):
    _instance = None
    UPDATE_INTERVAL_SECONDS = 600  # 10 mins
    API_TIMEOUT_SECONDS = 10
    IP_API_URL = "http://ip-api.com/json/"
    IP_API_WINDOW_SECONDS = 60

    @Signal
    def value_changed(self, weather_data: object) -> None: ...

    @Signal
    def is_loading(self, loading: bool) -> None: ...

    @Property(object, "readable")
    def current_data(self) -> WeatherData:
        return self._current_data

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        super().__init__()
        self._initialized = True
        self._current_data = WeatherData()
        self._is_fetching = False
        self._ip_location: dict | None = None
        self._ip_blocked_until = 0.0

        # update every hour
        GLib.timeout_add_seconds(self.UPDATE_INTERVAL_SECONDS, self._fetch_weather)
        self._fetch_weather()  # init

    def _fetch_weather(self, *_):
        if self._is_fetching:
            return

        self._is_fetching = True
        self.is_loading(True)

        GLib.Thread.new("weather-fetch", self._fetch_weather_thread, None)
        return True

    def _fetch_weather_thread(self, *_):
        try:
            loc = self._get_location()
            lat = loc.get("lat")
            lon = loc.get("lon")
            unit = config.get("weather.unit")
            temperature_unit = "fahrenheit" if unit == "fahrenheit" else "celsius"

            weather_url = (
                f"https://api.open-meteo.com/v1/forecast?"
                f"latitude={lat}&longitude={lon}&"
                f"temperature_unit={temperature_unit}&"
                f"current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,surface_pressure,wind_speed_10m,is_day"
            )
            weather_resp = requests.get(weather_url, timeout=self.API_TIMEOUT_SECONDS)
            weather_resp.raise_for_status()

            weather_data = WeatherData.from_open_meteo(weather_resp.json(), loc)
            self._current_data = weather_data

        except Exception as e:
            logger.error(f"Weather fetch failed: {e}")
            weather_data = WeatherData.error_state()
            self._current_data = weather_data

        GLib.idle_add(self._on_fetch_complete, weather_data)

    def _get_location(self) -> dict:
        picked = config.get("weather.location") or {}
        if picked.get("name"):
            return {
                "city": picked["name"],
                "lat": picked.get("latitude"),
                "lon": picked.get("longitude"),
            }

        if time.monotonic() < self._ip_blocked_until:
            if self._ip_location:
                return self._ip_location
            raise RuntimeError("ip-api rate limit, waiting for it to reset")

        ip_resp = requests.get(self.IP_API_URL, timeout=self.API_TIMEOUT_SECONDS)
        self._note_ip_rate_limit(ip_resp)
        ip_resp.raise_for_status()
        self._ip_location = ip_resp.json()
        return self._ip_location

    def _note_ip_rate_limit(self, response: requests.Response) -> None:
        # X-Rl: requests left, X-Ttl: seconds until the window resets
        is_exhausted = response.headers.get("X-Rl") == "0"
        if response.status_code != 429 and not is_exhausted:
            return
        try:
            wait = int(response.headers.get("X-Ttl", "")) + 1
        except ValueError:
            wait = self.IP_API_WINDOW_SECONDS + 1
        self._ip_blocked_until = time.monotonic() + wait
        logger.warning(f"[Weather] ip-api rate limit hit, pausing it for {wait}s")

    def _on_fetch_complete(self, weather_data: WeatherData):
        self._current_data = weather_data
        self._is_fetching = False
        self.value_changed(weather_data)
        self.is_loading(False)
        return False


class WeatherMini(EventBox):
    def __init__(self, dark: bool = True, vertical: bool = False, **kwargs):
        super().__init__(name="weather-mini-container", spacing=3, **kwargs)
        self.dark = dark

        self.service = WeatherService()
        self.theme_service = ThemeService()

        self.current_data: WeatherData = self.service.current_data

        self.temperature = VariableFontLabel(
            name="weather-temp",
            text=self.current_data.temp,
            font_family=Font.GOOGLE_SANS_FLEX,
            wght=500,
        )

        self.emoji_svg = Svg(
            name="weather-emoji",
            size=scaled(20),
            svg_string=self.current_data.get_emoji(self.dark),
        )

        self.refresh_btn = Button(
            name="weather-mini",
            child=IconSlot(
                h_align="center",
                children=VariableIconLabel(
                    name="weather-refresh-label",
                    icon_text=icons.material.refresh.symbol(),
                ),
            ),
            on_clicked=self.service._fetch_weather,
        )
        self.weather_box = Box(
            name="weather-mini",
            spacing=scaled(2),
            orientation="v" if vertical else "h",
            children=[self.emoji_svg, self.temperature],
        )

        self.stack = Stack(
            transition_type="crossfade",
            transition_duration=150,
            children=[self.weather_box, self.refresh_btn],
        )

        self.children = Box(orientation="v" if vertical else "h", children=self.stack)

        self.connect("enter-notify-event", self._on_hover, True)
        self.connect("leave-notify-event", self._on_hover, False)
        self.service.connect("value-changed", self._on_weather_update)
        self.theme_service.connect(
            "theme-changed", lambda _, mode: self._update_emoji(mode)
        )

        self.build_popup_win()

        add_hover_cursor(self)

    def _on_hover(self, _source, event, reveal: bool):
        if event.detail != Gdk.NotifyType.INFERIOR:
            self.stack.set_visible_child(
                self.refresh_btn if reveal else self.weather_box
            )

    def build_popup_win(self):
        self.popup_win = SharedPopupWindow()
        self.popup_win.add_child(pointing_widget=self, child=WeatherCard())

    def _on_weather_update(self, source, data: WeatherData):
        self.current_data = data
        self.temperature.set_label(data.temp)
        self._update_emoji()

    def _update_emoji(self, mode: ThemeMode | None = None):
        if mode is None:
            mode = self.theme_service.theme

        self.emoji_svg.set_from_string(
            self.current_data.get_emoji(
                self.dark if mode == ThemeMode.DARK else not self.dark
            )
        )


class WeatherCard(Box):
    def __init__(self, dark: bool = True, **kwargs):
        super().__init__(spacing=scaled(5), orientation="v", **kwargs)
        self.dark = dark

        self.service = WeatherService()
        self.theme_service = ThemeService()

        self.current_data: WeatherData = self.service.current_data

        self.last_updated_label = Label(
            name="weather-tile",
            style_classes=["updated-time-label"],
            label="Last updated: __",
            h_align="start",
        )

        # temperature
        self.temperature_label = VariableFontLabel(
            name="weather-temp",
            style_classes=["card"],
            v_align="end",
            text=self.current_data.temp,
            font_family=Font.GOOGLE_SANS_FLEX,
            wght=500,
        )

        self.emoji_svg = Svg(
            name="weather-emoji",
            style_classes=["card"],
            h_align="start",
            v_align="start",
            h_expand=True,
            v_expand=True,
            size=scaled(50),
            svg_string=self.current_data.get_emoji(
                self.dark
                if self.theme_service.theme == ThemeMode.DARK
                else not self.dark
            ),
        )

        # location
        self.location = Label(
            name="weather-location",
            style_classes=["card"],
            h_align="end",
            label=self.current_data.location,
        )

        # weather metrics
        self.humidity_label = Label(
            name="weather-humidity",
            style_classes=["card"],
            label=self.current_data.humidity,
        )

        self.pressure_label = Label(
            name="weather-pressure",
            style_classes=["card"],
            label=self.current_data.pressure,
        )

        self.wind_label = Label(
            name="weather-wind", style_classes=["card"], label=self.current_data.wind
        )

        self.description = Label(
            name="weather-desc",
            style_classes=["card"],
            h_align="end",
            label=self.current_data.description,
            line_wrap="word-char",
            max_chars_width=fit_chars(15),
        )

        self.main_tile = Box(
            name="weather-tile",
            style_classes=["card"],
            spacing=scaled(20),
            children=[
                Box(
                    orientation="v",
                    children=[
                        self.emoji_svg,
                        Box(v_expand=True, children=self.temperature_label),
                    ],
                ),
                Box(
                    orientation="v",
                    children=[
                        Box(
                            orientation="v",
                            v_align="start",
                            h_align="end",
                            children=[self.location, self.description],
                        ),
                        Box(
                            v_expand=True,
                            h_align="end",
                            v_align="end",
                            orientation="v",
                            children=[
                                self._create_metric_row(
                                    self.humidity_label,
                                    icons.material.humidity.symbol(),
                                ),
                                self._create_metric_row(
                                    self.wind_label, icons.material.wind.symbol()
                                ),
                                self._create_metric_row(
                                    self.pressure_label,
                                    icons.material.pressure.symbol(),
                                ),
                            ],
                        ),
                    ],
                ),
            ],
        )

        self.loader = MaterialExpressiveLoader(name="weather-loader", size=scaled(100))
        self.loader.set_visible(False)
        self.loader_container = Box(
            name="weather-loader-overlay",
            style_classes="active",
            h_expand=True,
            v_expand=True,
            children=self.loader,
            all_visible=True,
        )

        self.overlay = Overlay(
            h_expand=True,
            v_expand=True,
            child=self.main_tile,
            overlays=[self.loader_container],
        )

        self.children = [
            self.last_updated_label,
            self.overlay,
        ]

        self.service.connect("value-changed", self.update_weather)
        self.service.connect("is-loading", lambda _, loading: self.set_loading(loading))
        self.theme_service.connect(
            "theme-changed", lambda _, mode: self._update_emoji(mode)
        )

    def set_loading(self, is_loading: bool):
        if is_loading:
            self.loader.reset()
            self.loader.set_visible(True)
            self.loader_container.add_style_class("active")
        else:
            self.loader.set_visible(False)
            self.loader_container.remove_style_class("active")

    def _create_metric_row(self, label: Label, icon_symbol: str) -> Box:
        return Box(
            h_align="end",
            spacing=scaled(5),
            children=[
                label,
                VariableIconLabel(
                    style_classes=["weather-icons"], icon_text=icon_symbol
                ),
            ],
        )

    def update_weather(self, source, data):
        self.current_data = data

        self.temperature_label.set_label(data.temp)
        self.location.set_label(data.location)
        self._update_emoji()
        self.humidity_label.set_label(data.humidity)
        self.wind_label.set_label(data.wind)
        self.pressure_label.set_label(data.pressure)
        self.description.set_label(data.description)
        self.last_updated_label.set_label(f"Last updated: {time.strftime('%I:%M %p')}")

        self.set_loading(False)

    def _update_emoji(self, mode: ThemeMode | None = None):
        if mode is None:
            mode = self.theme_service.theme

        self.emoji_svg.set_from_string(
            self.current_data.get_emoji(
                self.dark if mode == ThemeMode.DARK else not self.dark
            )
        )


class WeatherPill(Gtk.DrawingArea):
    def __init__(self, size: tuple[int, int] = (-1, scaled(160)), dark: bool = False):
        super().__init__()
        self.set_size_request(size[0], size[1])
        self.connect("draw", self.on_draw)

        self.dark = dark
        self._load_theme_colors()
        self.theme_service = ThemeService()

        self.service = WeatherService()
        self.on_weather_update(self.service, self.service.current_data)

        self.service.connect("value-changed", self.on_weather_update)
        self.theme_service.connect(
            "colors-changed", lambda *_: self._load_theme_colors()
        )

        self.show()

    def on_weather_update(self, source, data: WeatherData):
        self._current_data = data
        svg_string = data.get_emoji(
            self.dark if self.theme_service.theme == ThemeMode.DARK else not self.dark
        )
        try:
            self._svg_handle = Rsvg.Handle.new_from_data(svg_string.encode())
        except Exception as e:
            logger.error(f"Failed to load SVG: {e}")
            self._svg_handle = None
        GLib.idle_add(self.queue_draw)

    def _load_theme_colors(self):
        css_path = f"{ROOT_DIR}/styles/colors.css"
        self._primary_rgb = hex_to_rgb01(get_css_variable(css_path, "--primary"))
        self._on_primary_rgb = hex_to_rgb01(get_css_variable(css_path, "--on-primary"))
        self._on_secondary_rgb = hex_to_rgb01(
            get_css_variable(css_path, "--on-secondary")
        )
        self._foreground_rgb = hex_to_rgb01(get_css_variable(css_path, "--foreground"))
        self.queue_draw()

    def _draw_circle(self, ctx: cairo.Context, cx: float, cy: float, radius: float):
        ctx.arc(cx, cy, radius, 0, 2 * math.pi)
        ctx.close_path()
        ctx.fill_preserve()
        ctx.stroke()

    def on_draw(self, widget, ctx):
        width = self.get_allocated_width()
        height = self.get_allocated_height()
        base_radius = min(width, height) / 2.35

        circle_color = self._on_secondary_rgb if self.dark else self._primary_rgb
        ctx.set_source_rgb(*circle_color)
        ctx.set_line_width(0)

        # top circle
        top_cx, top_cy = width - base_radius, base_radius
        self._draw_circle(ctx, top_cx, top_cy, base_radius)

        # connecting line
        ctx.set_line_width(2 * base_radius)
        ctx.move_to(top_cx, top_cy)
        ctx.line_to(base_radius, width - base_radius)
        ctx.stroke()

        # bottom circle
        ctx.set_line_width(0)
        bottom_cx, bottom_cy = base_radius, width - base_radius
        self._draw_circle(ctx, bottom_cx, bottom_cy, base_radius)

        # draw temperature text
        text_color = self._foreground_rgb if self.dark else self._on_primary_rgb
        ctx.set_source_rgb(*text_color)

        layout = PangoCairo.create_layout(ctx)
        layout.set_text(str(self._current_data.temp), -1)

        font_desc = Pango.FontDescription("Google Sans Flex Bold")
        font_desc.set_size(int(width / 3 * Pango.SCALE))
        font_desc.set_variations("ROND=100")
        layout.set_font_description(font_desc)

        _, logical_rect = layout.get_pixel_extents()
        temp_cx = width - base_radius
        temp_cy = base_radius / 1.125
        ctx.move_to(
            temp_cx - (logical_rect.width / 2), temp_cy - (logical_rect.height / 2)
        )
        PangoCairo.show_layout(ctx, layout)

        # draw emoji
        if hasattr(self, "_svg_handle") and self._svg_handle:
            target_size = width / 3

            dims = self._svg_handle.get_dimensions()
            svg_w, svg_h = dims.width, dims.height

            scale_x = target_size / svg_w if svg_w > 0 else 1
            scale_y = target_size / svg_h if svg_h > 0 else 1

            emoji_cx = base_radius / 1.35
            emoji_cy = width - base_radius / 1.35

            ctx.save()
            ctx.translate(emoji_cx - (target_size / 2), emoji_cy - (target_size / 2))
            ctx.scale(scale_x, scale_y)

            self._svg_handle.render_cairo(ctx)
            ctx.restore()

<h3 align="center">
  <img src="https://amansxcalibur.github.io/zenith-resources/reverse-bar/logos/all-logo.png" alt="Zenith Logo" width="60%"/>
</h3>

<div align="center">
  <p>A SOSS shell for <b>i3wm</b>, <b>Sway</b> (including <b>SwayFX</b>), <b>Hyprland</b> and <b>niri</b>, crafted using <a href="https://github.com/Fabric-Development/fabric">fabric</a>.</p>
</div>
<div align="center">
     <a href="https://ko-fi.com/amansxcalibur">
          <img src="https://amansxcalibur.github.io/zenith-resources/reverse-bar/badges/kofi.svg">
     </a>
    <a href="https://discord.gg/j6uwk2f2Zv">
          <img src="https://amansxcalibur.github.io/zenith-resources/reverse-bar/badges/discord.svg">
     </a>
     <br>
     <sub>Donations through Ko-Fi are welcome!</sub>
</div>

---

I've had a **LOT** of fun working with fabric and building this. I hope you do too :)

## Showcase

<table align="center">
  <tr>
    <td colspan="3"><img src="https://amansxcalibur.github.io/zenith-resources/reverse-bar/screenshots/v3/dashboard.png" alt="Zenith dashboard" /></td>
  </tr>
  <tr>
    <td><img src="https://amansxcalibur.github.io/zenith-resources/reverse-bar/screenshots/v3/player.png" alt="Zenith media player" /></td>
    <td><img src="https://amansxcalibur.github.io/zenith-resources/reverse-bar/screenshots/v4/wallpaper.png" alt="Zenith wallpaper picker" /></td>
  </tr>
</table>

### Lockscreen

<img src="https://amansxcalibur.github.io/zenith-resources/reverse-bar/screenshots/v3/lockscreen.png" alt="Zenith lockscreen" />

## Installation

### Requirements

Zenith supports **Arch-based** and **Ubuntu/Debian-based** distributions with **i3wm**, **Sway**, **Hyprland** or **niri**. **Python 3.10+** is required.

### Install Zenith

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/amansxcalibur/zenith-shell/main/installer/install.sh)"
```

Or clone the repository to inspect it first, and run the installer from there:

```bash
git clone https://github.com/amansxcalibur/zenith-shell ~/.local/src/zenith-shell
~/.local/src/zenith-shell/installer/install.sh
```

The installer takes these options. With the one-line command, add them after `--`, as in `bash -c "$(curl …)" -- --dry-run`:

| Option | Meaning |
| --- | --- |
| `--wm i3\|sway\|hyprland\|niri\|all` | Set up a specific window manager. By default, the installer detects it. |
| `--dry-run` | Run the checks and show the plan without making changes. |
| `-y`, `--yes` | Skip prompts and accept installing missing prerequisites, such as Rust or Go. |
| `-v`, `--verbose` | Show command output as it runs. |

### Window manager setup

The installer adds the line below to your window manager config, or you can paste it yourself. To override Zenith's keybindings, gaps, borders or rules, put your changes after it. Don't edit the files it loads, they're rewritten on every start.

#### i3 and Sway

On i3, rounded corners, true transparency and other compositor effects require **picom v12 or newer**. Without it, curves are drawn without anti-aliasing. For the best visuals, start with the sample [`picom` configurations and GLSL shaders](config/picom).

```
# Zenith Shell
include ~/.local/share/zenith-shell/wm/i3/entry.conf
```

For Sway, use `sway` in the path instead of `i3`.

#### Hyprland

Requires **version 0.55 or newer** with a `hyprland.lua` config. Zenith won't touch a `hyprland.conf`.

```lua
-- Zenith Shell
pcall(dofile, os.getenv("HOME") .. "/.local/share/zenith-shell/wm/hyprland/entry.lua")
```

#### niri

Requires **version 25.11 or newer** for Zenith's keybindings and rules. Glass mode isn't available on niri.

```kdl
// Zenith Shell
include optional=true "~/.local/share/zenith-shell/wm/niri/entry.kdl"
```

Before 26.04, leave out `optional=true` and write the full path instead of `~`.

### Launch Zenith

```bash
zenith-shell
```

Or just restart your session. If `zenith-shell` isn't found, add `~/.local/bin` to your `PATH` (`~/.zshrc` on zsh):

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
source ~/.bashrc
```

On fish:

```fish
fish_add_path ~/.local/bin
```

## Usage

### Commands

| Command | What it does |
| --- | --- |
| `zenith-shell` | Start the shell. |
| `zenith-shell stop` / `restart` / `status` | Stop, restart, or check the running shell. |
| `zenith-shell settings` | Open the settings window. |
| `zenith-shell lock` | Lock the screen. Works with `xss-lock` and `swayidle -w`. |
| `zenith-shell --version` | Show the installed version. |
| `zenith-shell setup update` | Update Zenith and install any new dependencies. |
| `zenith-shell setup sync` | Install missing dependencies and set up a window manager. To switch, add `--wm sway` (or `i3`, `hyprland`, `niri`, `all`). |
| `zenith-shell setup doctor` | Check that everything is installed and set up. |
| `zenith-shell setup logs` | Show the end of the installer log. |
| `zenith-shell setup uninstall [--purge]` | Remove Zenith. See [Uninstalling](#uninstalling). |

Run `zenith-shell setup` for the list of setup commands. On zsh, add `fpath=(~/.local/share/zsh/site-functions $fpath)` to `~/.zshrc` before `compinit` for tab completion.

### Uninstalling

```bash
zenith-shell setup uninstall  # read about --purge below first
```

It also takes the Zenith line back out of your window manager config.

> [!IMPORTANT]
> You're asked whether to also remove tools built from source, which other Fabric shells may use. With `--yes` there's no question and they're kept, so add `--purge` to remove them. **It can't be done after uninstalling.**

## Configuration

- **Settings:** Run `zenith-shell settings`. This is the easiest way and covers most things.
- **Config file:** Edit `~/.config/zenith-shell/config.json` and restart the shell. The defaults are in [`examples/config.json`](examples/config.json).
- **Window manager:** Override Zenith's keybindings, gaps, borders and rules in your own config. See [Window manager setup](#window-manager-setup).

### Custom themes

Create a folder in `~/.config/zenith-shell/themes/` and add your colors as `light.css` and `dark.css`:

```
~/.config/zenith-shell/themes/
└── my-theme/
    ├── light.css
    └── dark.css
```

Start from the [example theme](examples/theme). Once it's done, restart the shell and it'll be in the wallpaper selector under `custom`.

### Theming other apps

Zenith writes its colors for other apps to `~/.local/share/zenith-shell/exports/`, one folder per app. Pick the ones you want and import them yourself, replacing `<you>` with your username:

| File | Add to the top of | Line |
| --- | --- | --- |
| `gtk/gtk3.css` | `~/.config/gtk-3.0/gtk.css` | `@import url("file:///home/<you>/.local/share/zenith-shell/exports/gtk/gtk3.css");` |
| `gtk/gtk4.css` | `~/.config/gtk-4.0/gtk.css` | `@import url("file:///home/<you>/.local/share/zenith-shell/exports/gtk/gtk4.css");` |
| `foot/foot.ini` | `~/.config/foot/foot.ini` | `include=~/.local/share/zenith-shell/exports/foot/foot.ini` |

Imported these before v0.6? They used to be in `~/.local/share/zenith-shell/data/`, so change `data/` to `exports/` in your imports.

## Troubleshooting and help

- **Missing dependencies:** Run `zenith-shell setup doctor` to see what's missing.
- **Installer issues:** Check the full log at `~/.cache/zenith-shell/install.log`.
- **Duplicate Zenith lines in your window manager config, or the shell starting twice:** Delete every Zenith line from your config (`$XDG_CONFIG_HOME/i3/config`, `sway/config`, `hypr/hyprland.lua` or `niri/config.kdl`). These are the `Zenith Shell` / `zenith startup` comments, the line that loads `zenith-shell/wm/<your wm>/entry`, older ones like `include zenith.d/*.conf` and `pcall(require, "zenith")`, and **ANY** `zenith-shell` startup line. Then run `zenith-shell setup sync --wm <your wm>` to add them back once.
- **Conflicting keybindings:** Zenith never edits your existing bindings. If one of its keys is taken, the installer and the Keybindings tab in settings point it out. Rebind it with `zenith-shell settings` or remove it from your config, then reload your window manager.

Still stuck? Ask on [Discord](https://discord.gg/j6uwk2f2Zv) or [open an issue](https://github.com/amansxcalibur/zenith-shell/issues).

## Dependencies and technical reference

The installer handles all of this. It's listed here if you'd rather set things up yourself.

<details>
<summary>Show dependencies</summary>

### fabric ecosystem

- [fabric](https://github.com/Fabric-Development/fabric) - shell framework (via `requirements.txt`)
- [fabric-cli](https://github.com/Fabric-Development/fabric-cli) - CLI companion
- [gray](https://github.com/Fabric-Development/gray) - system tray support

### Utilities

- `playerctl` - MPRIS control
- `brightnessctl` - screen brightness control
- `libnotify` - notifications

### i3wm / X11

- `feh` - wallpaper setter
- `picom` - compositor (v12+)

### Sway, Hyprland, niri / Wayland

- `swaybg` - wallpaper setter
- `wl-clipboard` - clipboard access
- [gtk-layer-shell](https://github.com/wmww/gtk-layer-shell) - layer surfaces for the bar and dock
- [gtk-session-lock](https://github.com/Cu3PO42/gtk-session-lock) - lockscreen (built from source on Ubuntu)

### Themes and typography

- [matugen](https://github.com/InioX/matugen)
- [Roboto Flex](https://github.com/googlefonts/roboto-flex)
- [Google Sans Flex](https://fonts.google.com/specimen/Google+Sans+Flex)
- [Material Symbols](https://github.com/google/material-design-icons)

### Python

See `requirements.txt`.

### Libraries and build tools

- **Arch Linux:** `base-devel`, `git`, `curl`, `python`, `python-gobject`, `python-cairo`, `gtk3`, `libdbusmenu-gtk3`, `gobject-introspection`, `gnome-bluetooth-3.0`, `brightnessctl`, `playerctl`, `libnotify`, `libnm`, `librsvg`, `libpulse`, `bash-completion`, `meson`, `ninja`, `vala`
  - i3: `feh`, `picom`
  - Sway, Hyprland, niri: `swaybg`, `wl-clipboard`, `gtk-layer-shell`, `gtk-session-lock`
- **Ubuntu / Debian:** `build-essential`, `pkg-config`, `git`, `curl`, `meson`, `ninja-build`, `valac`, `python3-dev`, `python3-venv`, `python3-pip`, `libcairo2-dev`, `libgirepository1.0-dev`, `libgtk-3-dev`, `libdbusmenu-gtk3-dev`, `gir1.2-playerctl-2.0`, `gir1.2-gnomebluetooth-3.0`, `gir1.2-nm-1.0`, `gir1.2-rsvg-2.0`, `pulseaudio-utils`, `bash-completion`, `brightnessctl`, `libnotify-bin`
  - i3: `feh`, `picom`
  - Sway, Hyprland, niri: `swaybg`, `wl-clipboard`, `gir1.2-gtklayershell-0.1`, `libgtk-layer-shell0`, plus `libwayland-dev`, `gobject-introspection` and `gtk-doc-tools` to build `gtk-session-lock`

How the remaining tools are obtained depends on the distribution:

- **Arch Linux:** `matugen-bin` and `fabric-cli-git` come from the AUR (via `paru`, `yay`, or a `yay` installation built by the installer if neither is present). Other Arch dependencies come from the official repositories, and only `gray` is built from source.
- **Ubuntu / Debian:** The following tools are built from source. Rust and Go are needed only if the corresponding tool is missing, and the installer offers to install them:
  - `matugen` with `cargo` (requires Rust)
  - `fabric-cli` with `meson` (requires Go)
  - `gray` with `meson`
  - `gtk-session-lock` with `meson` (Sway, Hyprland and niri only)

</details>

---

<table align="center">
  <tr>
    <td align="center">
      <b> sᴜᴘᴘᴏʀᴛ ᴛʜᴇ ᴘʀᴏᴊᴇᴄᴛ ~ ᴅʀᴏᴘ ᴀ ⭐️ ᴏʀ ᴀ <a href="https://ko-fi.com/amansxcalibur">☕</a></b>
    </td>
  </tr>
  <tr>
    <td align="center">
      <img style="border:0px;height:300px;" src="https://user-images.githubusercontent.com/74038190/212259366-1e33063f-1384-459b-9ea5-8ee5e25b63dc.jpg" border="0" alt="Heya!" />
    </td>
  </tr>
</table>

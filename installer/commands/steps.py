import os
import re
import errno
import shutil
import sys
from pathlib import Path
from collections.abc import Collection

from installer.paths import (
    ASSETS_DIR,
    BIN_DIR,
    COMPLETIONS,
    DATA_DIR,
    FONT_DIR,
    INSTALL_DIR,
    SHELL_NAME,
    LEGACY_INSTALL_DIR,
    SHELL_PROCESS,
    VENV_DIR,
)
from installer.state import update_state
from installer.system import capture, download, have, run, venv_ok
from installer.ui import RED, SYM, info, ok, panel, warn

from wm.detect import has_autostart
from wm.legacy import has_legacy_config
from wm.user_config import get_config_path


FONTS = {
    "RobotoFlex.ttf": "https://raw.githubusercontent.com/googlefonts/roboto-flex/main/fonts/RobotoFlex%5BGRAD%2CXOPQ%2CXTRA%2CYOPQ%2CYTAS%2CYTDE%2CYTFI%2CYTLC%2CYTUC%2Copsz%2Cslnt%2Cwdth%2Cwght%5D.ttf",
    "GoogleSansFlex.ttf": "https://raw.githubusercontent.com/amansxcalibur/zenith-resources/gh-pages/fonts/Google_Sans_Flex/GoogleSansFlex-VariableFont_GRAD%2CROND%2Copsz%2Cslnt%2Cwdth%2Cwght.ttf",
    "MaterialSymbolsRounded.ttf": "https://raw.githubusercontent.com/google/material-design-icons/master/variablefont/MaterialSymbolsRounded%5BFILL%2CGRAD%2Copsz%2Cwght%5D.ttf",
}


def step_python_env(backend, upgrade_pip: bool = True) -> None:
    py = VENV_DIR / "bin" / "python"
    exists = VENV_DIR.exists()
    if not exists or not venv_ok():
        # We may be running from this very venv, so build from its base interpreter.
        base = getattr(sys, "_base_executable", sys.executable)
        cmd = [base, "-m", "venv"]
        if exists:
            warn("The virtual environment is broken, rebuilding it.")
            cmd.append("--clear")
        if backend.VENV_SYSTEM_SITE:
            cmd.append("--system-site-packages")  # see python-gobject from pacman
        run([*cmd, VENV_DIR], label="Creating virtual environment")
    if upgrade_pip:
        run([py, "-m", "pip", "install", "--upgrade", "pip"], label="Upgrading pip")
    requirements = INSTALL_DIR / "requirements.txt"
    if requirements.exists():
        run(
            [py, "-m", "pip", "install", "-r", requirements],
            label="Installing Python requirements",
        )
        sync_git_pins(py, requirements)
    else:
        warn("requirements.txt not found, skipping Python deps.")


GIT_PIN = re.compile(r"^\s*([A-Za-z0-9._-]+)\s*@\s*(git\+\S+?)@([0-9a-f]{7,40})\s*$")


def git_pins(requirements: Path) -> list[tuple[str, str]]:
    pins = []
    for line in requirements.read_text().splitlines():
        if match := GIT_PIN.match(line):
            pins.append((match.group(1), line.strip()))
    return pins


def installed_commit(py: Path, name: str) -> str | None:
    code = (
        "import json, sys, importlib.metadata as m\n"
        "try:\n"
        "    d = json.loads(m.distribution(sys.argv[1]).read_text('direct_url.json'))\n"
        "    print(d['vcs_info']['commit_id'])\n"
        "except Exception:\n"
        "    pass\n"
    )
    rc, out = capture([py, "-c", code, name])
    return out.strip() or None if rc == 0 else None


def sync_git_pins(py: Path, requirements: Path) -> None:
    for name, line in git_pins(requirements):
        wanted = GIT_PIN.match(line).group(3)
        have = installed_commit(py, name)
        if have and have.startswith(wanted):
            continue
        run(
            [py, "-m", "pip", "install", "--force-reinstall", "--no-deps", line],
            label=f"Updating {name} to {wanted[:7]}",
        )


def step_fonts() -> None:
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    fetched = False
    for name, url in FONTS.items():
        if (FONT_DIR / name).exists():
            continue
        fetched = True
        print(f"  {SYM['dot']} Downloading {name}")
        download(url, FONT_DIR / name)
    if fetched:
        run(["fc-cache", "-f"], label="Updating font cache")
    else:
        ok("Fonts present.")


LAUNCHER = (ASSETS_DIR / "launcher.sh").read_text()


def is_legacy_install() -> bool:
    return has_old_clone() and not INSTALL_DIR.exists()


def has_old_clone() -> bool:
    return (
        INSTALL_DIR != LEGACY_INSTALL_DIR
        and (LEGACY_INSTALL_DIR / "installer" / "main.py").is_file()
    )


def move_legacy_install(*flags: str) -> None:
    info(f"Moving Zenith Shell from {LEGACY_INSTALL_DIR} to {INSTALL_DIR}")
    INSTALL_DIR.parent.mkdir(parents=True, exist_ok=True)
    was_copied = move_or_copy_clone()
    update_state(moved=True)
    # so the shell starts even if a later step fails
    repoint_venv()
    step_launchers()
    if was_copied:
        # last, so there's always one whole clone
        shutil.rmtree(LEGACY_INSTALL_DIR, ignore_errors=True)
        if LEGACY_INSTALL_DIR.exists():
            warn(f"Couldn't delete all of {LEGACY_INSTALL_DIR}, it's no longer needed.")
    # now in XDG_DATA_HOME
    stale = [INSTALL_DIR / name for name in ("data/gtk", "data/foot", "exports")]
    stale += [d for d in (INSTALL_DIR / "wm").iterdir() if d.is_dir() and d.name != "__pycache__"]
    for path in stale:
        shutil.rmtree(path, ignore_errors=True)
    os.chdir(INSTALL_DIR)
    sys.stdout.flush()
    base = getattr(sys, "_base_executable", sys.executable)
    main = str(INSTALL_DIR / "installer" / "main.py")
    os.execv(base, [base, main, *sys.argv[1:], *flags])


def move_or_copy_clone() -> bool:
    try:
        LEGACY_INSTALL_DIR.rename(INSTALL_DIR)
        return False
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    if LEGACY_INSTALL_DIR.is_symlink():
        shutil.move(LEGACY_INSTALL_DIR, INSTALL_DIR)
        return False
    # a half done copy must not pass for an install
    partial = INSTALL_DIR.with_name(f"{INSTALL_DIR.name}.partial")
    shutil.rmtree(partial, ignore_errors=True)
    shutil.copytree(LEGACY_INSTALL_DIR, partial, symlinks=True)
    partial.rename(INSTALL_DIR)
    return True


def repoint_venv() -> None:
    # its scripts have the old path baked in
    old, new = str(LEGACY_INSTALL_DIR).encode(), str(INSTALL_DIR).encode()
    for path in [VENV_DIR / "pyvenv.cfg", *(VENV_DIR / "bin").glob("*")]:
        if path.is_symlink() or not path.is_file():
            continue
        content = path.read_bytes()
        if old in content and b"\0" not in content:
            path.write_bytes(content.replace(old, new))


def build_launcher() -> str:
    return (
        LAUNCHER.replace("@INSTALL_DIR@", str(INSTALL_DIR))
        .replace("@VENV@", str(VENV_DIR))
        .replace("@PROCESS@", SHELL_PROCESS)
    )


def is_launcher_outdated() -> bool:
    try:
        return (BIN_DIR / SHELL_NAME).read_text() != build_launcher()
    except OSError:
        return True


def step_launchers() -> None:
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    launcher = BIN_DIR / SHELL_NAME
    launcher.write_text(build_launcher())
    launcher.chmod(0o755)
    # older installs also had a zenith-shell-setup launcher
    (BIN_DIR / f"{SHELL_NAME}-setup").unlink(missing_ok=True)
    ok(f"Launcher: {launcher.name}  (try: zenith-shell --help)")


def step_completions() -> None:
    installed = []
    for shell, (source, target) in COMPLETIONS.items():
        if not have(shell):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        installed.append(shell)
    ok(f"Tab completion: {', '.join(installed) or 'no supported shell found'}")


def step_bootstrap(wms: list[str], editable_wms: Collection[str] = ()) -> None:
    """Write the config for each WM, whichever session the installer is running in."""
    for wm in wms:
        can_edit = wm in editable_wms
        is_moving = can_edit and has_legacy_config(wm)
        label = f"Updating your {wm} config" if is_moving else f"Writing {wm} config"
        env = os.environ.copy()
        env["PYTHONPATH"] = str(INSTALL_DIR)
        env["ZENITH_BOOTSTRAP_WM"] = wm
        command = [VENV_DIR / "bin" / "python", "-m", "config.bootstrap"]
        run(
            [*command, *(["--edit-user-wm-config"] if can_edit else [])],
            cwd=INSTALL_DIR,
            env=env,
            label=label,
        )
        if can_edit and not has_autostart(wm):
            _, line = capture([*command, "--print-include"], cwd=INSTALL_DIR, env=env)
            report_unhooked_config(wm, line.strip())


def report_unhooked_config(wm: str, include_line: str) -> None:
    fix = (
        [f"Add this line at the end of {get_config_path(wm)}:", "", f"  {include_line}"]
        if include_line
        else [f"This {wm} can't include files. Copy what you need from:", "", f"  {DATA_DIR / 'wm' / wm}"]
    )
    panel(
        f"Couldn't add Zenith to your {wm} config",
        ["Zenith won't start on its own until it's in there.", *fix],
        RED,
    )

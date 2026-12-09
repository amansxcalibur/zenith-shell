import sys
import shutil
import subprocess
from pathlib import Path
from loguru import logger

from fabric.utils.helpers import exec_shell_command_async

from config.config import config
from config.info import ROOT_DIR, CACHE_DIR as cache_dir_str, IS_WAYLAND

from utils.images import run_image_job

from wm import get_wm

CACHE_DIR = Path(cache_dir_str)
CACHE_DIR.mkdir(parents=True, exist_ok=True)
LOCKSCREEN_RESOURCE_DIR = Path(CACHE_DIR) / "lockscreen"
LOCKSCREEN_IMG_FILE = LOCKSCREEN_RESOURCE_DIR / "lockscreen.png"
LOCKSCREEN_BLURRED_IMG_FILE = LOCKSCREEN_RESOURCE_DIR / "lockscreen_blurred.png"


def lock_screen():
    if config.get("system.LOCKSCREEN") == "zenith":
        lock_path = ROOT_DIR / "lock"

        if lock_path.exists():
            subprocess.Popen(
                [sys.executable, "-m", "lock"],
                cwd=ROOT_DIR,
                start_new_session=True,
            )
    else:
        _lock_with_external_locker()


def get_cached_lockscreen(
    wallpaper: Path,
) -> Path | None:
    # width, height = get_screen_resolution()

    # mtime = int(wallpaper.stat().st_mtime)
    # cache_name = f"lock_{mtime}_{width}x{height}.png"
    # cached = CACHE_DIR / cache_name

    # if cached.exists():
    #     return cached

    if LOCKSCREEN_IMG_FILE.exists():
        return LOCKSCREEN_IMG_FILE
    else:
        # maybe I shouldn't do this (causes delay)
        return generate_lockscreen_image(wallpaper)


def _lock_with_external_locker() -> None:
    from modules.wallpaper import WallpaperService

    lock_app = "swaylock" if IS_WAYLAND else "i3lock"
    if not shutil.which(lock_app):
        logger.error(f"'{lock_app}' binary not found.")
        exec_shell_command_async(
            f"notify-send -a 'Zenith Lock' 'Failed to lock screen' '\"{lock_app}\" not found.'"
        )
        return

    # the image is decoration: whatever goes wrong with it, still lock
    cached_img = None
    try:
        wallpaper = WallpaperService().get_wallpaper_path()
        if wallpaper is not None:
            cached_img = get_cached_lockscreen(Path(wallpaper))
    except Exception as e:
        logger.warning(f"Locking without an image: {e}")

    background = ["-i", str(cached_img)] if cached_img else ["-c", "141315"]
    subprocess.Popen([lock_app, *background], start_new_session=True)


def get_available_external_locker() -> str | None:
    preferred = "swaylock" if IS_WAYLAND else "i3lock"
    if shutil.which(preferred):
        return preferred
    return None


def generate_lockscreen_image(image_path: str | Path) -> Path | None:
    try:
        LOCKSCREEN_RESOURCE_DIR.mkdir(parents=True, exist_ok=True)
        run_image_job(
            "write_lockscreen",
            image_path,
            LOCKSCREEN_IMG_FILE,
            LOCKSCREEN_BLURRED_IMG_FILE,
            *get_wm().get_screen_size(),
        )
        # returning in case we do hashing and caching later
        return LOCKSCREEN_IMG_FILE

    except Exception as e:
        logger.error(f"Lockscreen generation failed for {image_path}: {e}")
        return None

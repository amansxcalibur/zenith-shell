import os
import sys
import json
import signal
import threading
from pathlib import Path
from PIL import Image, ImageFilter, ImageOps
from concurrent.futures import ThreadPoolExecutor, as_completed


def main():
    os.nice(10)  # let other apps go first
    # dies with the shell instead of finishing the batch
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    functions = {
        f.__name__: f
        for f in (write_thumbnail, write_preview, write_lockscreen, write_blurred_art)
    }
    jobs = json.load(sys.stdin)
    with ThreadPoolExecutor(max_workers=5) as pool:
        tasks = {
            pool.submit(functions[function], *args): key
            for key, (function, *args) in jobs.items()
        }
        for task in as_completed(tasks):
            error = task.exception()
            print(json.dumps([tasks[task], error and repr(error)]), flush=True)


def write_thumbnail(source: str, destination: str, width: int, height: int):
    with Image.open(source) as img:
        # jpegs can decode straight to a smaller size
        img.draft(None, (2 * width, 2 * height))
        thumb = ImageOps.fit(img, (width, height), Image.Resampling.LANCZOS)
    save_image(thumb, destination)


def write_preview(source: str, destination: str):
    with Image.open(source) as img:
        img.thumbnail((400, 200))
        save_image(img, destination)


def write_lockscreen(
    source: str, destination: str, blurred_destination: str, width: int, height: int
):
    with Image.open(source) as img:
        sharp = ImageOps.fit(
            img.convert("RGB"), (width, height), Image.Resampling.LANCZOS
        )
    save_image(sharp, destination)

    # blurred at half size, it's cheaper and looks the same
    half = sharp.resize((width // 2, height // 2), Image.Resampling.BILINEAR)
    blurred = half.filter(ImageFilter.GaussianBlur(radius=5))
    save_image(
        blurred.resize((width, height), Image.Resampling.BILINEAR), blurred_destination
    )


def write_blurred_art(source: str, destination: str):
    with Image.open(source) as img:
        # jpeg can't save transparency
        if img.mode in ("RGBA", "LA"):
            img = img.convert("RGB")
        blurred = img.filter(ImageFilter.GaussianBlur(radius=20))
    save_image(ImageOps.fit(blurred, (240, 60)), destination)


def save_image(img: Image.Image, destination: str):
    path = Path(destination)
    # two helpers can be making the same one
    temp = path.with_name(f"{path.stem}_{threading.get_native_id()}.tmp{path.suffix}")
    try:
        img.save(temp)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()

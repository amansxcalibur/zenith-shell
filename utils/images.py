import os
import sys
import json
import subprocess
from pathlib import Path
from contextlib import suppress
from collections.abc import Iterator


def run_image_job(function: str, *args):
    for _, error in run_image_jobs({function: (function, *args)}):
        if error:
            raise RuntimeError(error)


def run_image_jobs(jobs: dict[str, tuple]) -> Iterator[tuple[str, str | None]]:
    """Yields (key, error) as each one finishes."""
    if not jobs:
        return
    unfinished = set(jobs)
    # its own process, so the decoding memory goes away with it
    with subprocess.Popen(
        [sys.executable, "-m", "utils.image_helper"],
        cwd=Path(__file__).resolve().parent.parent,
        # a fixed threshold makes glibc hand image buffers straight back
        env={**os.environ, "MALLOC_MMAP_THRESHOLD_": str(128 * 1024)},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as helper:
        try:
            # a helper that died early is reported below
            with suppress(BrokenPipeError), helper.stdin:
                json.dump(jobs, helper.stdin, default=str)
            for line in helper.stdout:
                key, error = json.loads(line)
                unfinished.discard(key)
                yield key, error
        finally:
            helper.kill()
    for key in unfinished:
        yield key, "image helper died"

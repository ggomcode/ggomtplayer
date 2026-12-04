#!/usr/bin/env python3

import os
import time
import logging
import subprocess
from pathlib import Path

# ggomtplayer - MV -> MP3 auto converter (https://github.com/ggomcode/ggomtplayer)
BASE_DIR = Path(os.environ.get("GGOMT_LIBRARY_DIR", "/backingfiles/ggomtplayer/library"))
WATCH_DIR = BASE_DIR / "MV"
OUTPUT_DIR = BASE_DIR / "mp3"

FFMPEG = os.environ.get("GGOMT_FFMPEG", "/backingfiles/ggomtplayer/tools/ffmpeg")
LOG_DIR = os.environ.get("GGOMT_LOG_DIR", "/mutable/ggomtplayer/logs")
SCAN_INTERVAL = 30
STABLE_SCANS = 2
VIDEO_EXTS = {".mp4", ".webm"}

os.makedirs(LOG_DIR, exist_ok=True)
logging.basicConfig(
    filename=os.path.join(LOG_DIR, "auto-convert.log"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

observed = {}
converted = {}


def marker_for(source):
    return source.with_name("." + source.name + ".auto-mp3")


def scan_files():
    for root, dirs, files in os.walk(WATCH_DIR):
        dirs.sort()
        for name in sorted(files):
            path = Path(root) / name
            if path.suffix.lower() in VIDEO_EXTS:
                # 업로드 시 자동변환을 선택한 영상만 처리
                if marker_for(path).is_file():
                    yield path


def convert_file(source):
    try:
        relative = source.relative_to(WATCH_DIR)
        target = (OUTPUT_DIR / relative).with_suffix(".mp3")
        target.parent.mkdir(parents=True, exist_ok=True)

        if not source.is_file():
            return False

        if target.exists() and target.stat().st_mtime >= source.stat().st_mtime:
            logging.info("MP3 already up to date, skip: %s", source)
            return True

        temp = target.with_name("." + target.stem + ".converting.mp3")

        try:
            result = subprocess.run(
                [
                    FFMPEG, "-nostdin", "-y", "-i", str(source),
                    "-threads", "1", "-vn",
                    "-codec:a", "libmp3lame", "-q:a", "2",
                    str(temp)
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True
            )

            if result.returncode == 0 and temp.exists() and temp.stat().st_size > 0:
                os.replace(temp, target)
                logging.info("Converted: %s -> %s", source, target)
                return True

            logging.error(
                "Conversion failed: %s / %s",
                source, result.stderr[-1500:]
            )

        finally:
            if temp.exists():
                temp.unlink()

    except Exception:
        logging.exception("Conversion error: %s", source)

    return False


def main():
    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    logging.info("Auto converter started: %s -> %s", WATCH_DIR, OUTPUT_DIR)

    while True:
        for path in scan_files():
            try:
                stat = path.stat()
                key = str(path)
                signature = (stat.st_size, stat.st_mtime_ns)
                previous = observed.get(key)

                if previous is None or previous[0] != signature:
                    observed[key] = (signature, 1)
                    converted.pop(key, None)
                    continue

                stable_count = previous[1] + 1
                observed[key] = (signature, stable_count)

                if stable_count >= STABLE_SCANS and converted.get(key) != signature:
                    if convert_file(path):
                        converted[key] = signature
                        marker = marker_for(path)
                        try:
                            if marker.exists():
                                marker.unlink()
                            logging.info("Conversion request completed: %s", path)
                        except Exception:
                            logging.exception("Could not remove conversion marker: %s", marker)

            except FileNotFoundError:
                continue
            except Exception:
                logging.exception("File scan error: %s", path)

        time.sleep(SCAN_INTERVAL)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Single-command launcher for Bei YT Downloader — Local Media Downloader & Audio Converter.

Binds strictly to 127.0.0.1 by default so local filesystem controls remain private to this machine.
"""

from __future__ import annotations

import argparse
import multiprocessing
import socket
import sys
import threading
import time
import webbrowser

import uvicorn

from app.core.config import is_frozen
from app.core.dependencies import build_health_report
from app.main import app as fastapi_app


def _find_available_port(host: str, preferred_port: int) -> int:
    for port in range(preferred_port, preferred_port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, port))
                return port
            except OSError:
                continue
    return preferred_port


def _open_browser_later(url: str, delay_seconds: float = 0.9) -> None:
    def _runner() -> None:
        time.sleep(delay_seconds)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    thread = threading.Thread(target=_runner, daemon=True)
    thread.start()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Launch the Bei YT Downloader — Local Media Downloader & Audio Converter web app."
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1 — loopback only for local security).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Preferred TCP port (default: 8765; auto-increments if busy).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the web UI in the default browser.",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable Uvicorn auto-reload for development.",
    )
    args = parser.parse_args()

    port = _find_available_port(args.host, args.port)
    url = f"http://{args.host}:{port}"
    health = build_health_report()

    print("\n" + "=" * 62)
    print("  Bei YT Downloader — Local Media Downloader & Audio Converter")
    print("=" * 62)
    print(f"  Web UI   : {url}")
    print(f"  yt-dlp   : {health.ytdlp_version or 'MISSING'}")
    if health.ffmpeg_available:
        print(f"  FFmpeg   : Ready ({health.ffmpeg_source.value})")
    else:
        print("  FFmpeg   : MISSING (MP3 conversion disabled until installed)")
    print("  Stop     : Press Ctrl+C")
    print("=" * 62 + "\n")

    if not args.no_browser:
        _open_browser_later(url)

    use_reload = bool(args.reload) and not is_frozen()
    uvicorn.run(
        "app.main:app" if use_reload else fastapi_app,
        host=args.host,
        port=port,
        reload=use_reload,
        log_level="warning",
    )
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())

# Measures how long a student waits: starts the real API server in its own process, uploads
# the labeled plates over HTTP like the app does, and times each request. By default the first
# photo is sent the moment the server answers, so it also waits for the model to load.
# The server gets a temporary copy of the database and a temporary photo folder, so nothing
# is added to the real ones.
#
# Run: .venv/bin/python -m ml.benchmark_api [--meal known|any] [--wait 20] [--no-cache]    (close other heavy apps first)

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import requests
import torch

from config import DB_PATH, PROJECT_ROOT
from ml.evaluate import EVAL_DIR, read_labels
from ml.plate_scorer import pick_model

TIME_LIMIT = 5.0  # seconds per photo, the project's rule


def free_port() -> int:
    """Ask the system for an unused port, so a dev server that is already running is left alone."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_until_up(url: str, server: subprocess.Popen, seconds: float = 60) -> None:
    """Wait for GET /health to answer, or raise if the server stopped or took too long."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("The server stopped while starting; run uvicorn by hand to see why.")
        try:
            requests.get(f"{url}/health", timeout=1).raise_for_status()
            return
        except requests.RequestException:
            time.sleep(0.1)
    raise RuntimeError(f"The server didn't answer within {seconds:.0f} s.")


def memory_mb(pid: int) -> int:
    """Return the memory a process is using right now, in MB (from `ps`)."""
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout) // 1024


def main() -> None:
    """Upload every labeled plate once and print the time of each request."""
    parser = argparse.ArgumentParser(description="Time POST /recognize through the real server.")
    parser.add_argument("--meal", choices=["known", "any"], default="known", help='"any" = the whole day\'s menu')
    parser.add_argument(
        "--wait", type=float, default=0, help="seconds between the server starting and the first photo (warm-up time)"
    )
    parser.add_argument("--no-cache", action="store_true", help="start without saved dish-name embeddings")
    args = parser.parse_args()

    port = free_port()
    url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(DB_PATH, Path(folder) / "macros.db")
        if not args.no_cache:
            for file in DB_PATH.parent.glob("dish_embeddings_*.pt"):
                shutil.copy(file, folder)
        env = os.environ | {
            "MACROS_DB_PATH": str(Path(folder) / "macros.db"), "MACROS_PHOTO_DIR": str(Path(folder) / "photos"),
        }
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "api.main:app", "--port", str(port), "--log-level", "warning"],
            cwd=PROJECT_ROOT, env=env,
        )
        try:
            wait_until_up(url, server)
            time.sleep(args.wait)
            labels = read_labels(strict=True)
            seconds, found = [], 0
            headers = {"X-Device-Id": str(uuid.uuid4())}  # a new device, to stay under the daily photo limit
            for label in labels:
                form = {"hall": label.hall.lower().replace(" ", "_"), "date": label.day.isoformat()}
                if args.meal == "known":
                    form["meal"] = label.meal
                photo = {"photo": (label.photo, (EVAL_DIR / label.photo).read_bytes(), "image/jpeg")}
                start = time.perf_counter()
                response = requests.post(f"{url}/recognize", files=photo, data=form, headers=headers, timeout=300)
                seconds.append(time.perf_counter() - start)
                response.raise_for_status()
                guesses = {guess["name"] for guess in response.json()["guesses"]}
                if len(guesses) != 5:
                    raise RuntimeError(f"Expected 5 guesses for {label.photo}: {response.text}")
                found += len(guesses & set(label.dishes))
            memory = memory_mb(server.pid)
        finally:
            server.terminate()
            server.wait(timeout=30)

    model, device = pick_model(torch.backends.mps.is_available())
    print(f"{model} on {device}, meal={args.meal}, waited {args.wait:.0f} s, saved names: {not args.no_cache}, server memory {memory} MB, limit {TIME_LIMIT:.0f} s")
    print(f"labeled dishes among the guesses: {found}")
    for name, times in [("first photo", seconds[:1]), ("later photos", seconds[1:])]:
        verdict = "ok" if max(times) < TIME_LIMIT else "TOO SLOW"
        print(f"{name:13} average {sum(times) / len(times):.2f} s, slowest {max(times):.2f} s  {verdict}")


if __name__ == "__main__":
    main()

"""Jarvis camera loop: recognise household members as they walk up and tell the server.

The server decides whether to greet (cooldown, night hours) and queues the spoken
greeting for the voice loop. Frames are processed in memory a few times a second
and never stored or sent anywhere.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

import cv2
import httpx
import yaml

from face_id import FaceID

ROOT = Path(__file__).resolve().parent.parent
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s vision %(message)s")
log = logging.getLogger("jarvis.vision")

cfg_path = Path(os.getenv("JARVIS_CONFIG", ROOT / "config.yaml"))
if not cfg_path.exists():
    cfg_path = ROOT / "config.example.yaml"
CFG = yaml.safe_load(cfg_path.read_text())
PCFG = CFG.get("people", {}) or {}
SERVER = os.getenv("JARVIS_SERVER", CFG.get("voice", {}).get("server_url", "http://localhost:8080")).rstrip("/")

FRAME_INTERVAL = 0.3     # seconds between processed frames (about 3 per second)
REPORT_EVERY = 10.0      # tell the server about the same person at most this often
CONFIRM_FRAMES = 3       # need this many matching frames in a row before reporting


def open_camera(index: int):
    cam = cv2.VideoCapture(index)
    cam.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    return cam


def main():
    if not PCFG.get("face_id"):
        log.info("people.face_id is false in config.yaml; nothing to do.")
        while True:  # stay up quietly so the container doesn't restart-loop
            time.sleep(3600)

    fid = FaceID(threshold=float(PCFG.get("face_threshold", 0.40)),
                 min_face_pixels=int(PCFG.get("min_face_pixels", 80)))
    if not fid.store.people:
        log.warning("no faces enrolled yet; run vision/enroll_face.py")
    cam = open_camera(int(PCFG.get("camera", 0)))
    if not cam.isOpened():
        sys.exit("cannot open the camera; check people.camera and that /dev/video0 exists")
    log.info("watching for: %s", ", ".join(fid.store.people) or "nobody yet")

    last_report: dict[str, float] = {}
    streak: dict[str, int] = {}
    while True:
        time.sleep(FRAME_INTERVAL)
        ok, frame = cam.read()
        if not ok:
            log.warning("camera read failed; reopening")
            cam.release()
            time.sleep(2)
            cam = open_camera(int(PCFG.get("camera", 0)))
            continue
        seen = set()
        for face in fid.faces(frame)[:3]:
            name, score = fid.identify(fid.feature(frame, face))
            if name:
                seen.add(name)
                streak[name] = streak.get(name, 0) + 1
                if streak[name] >= CONFIRM_FRAMES and time.time() - last_report.get(name, 0) > REPORT_EVERY:
                    last_report[name] = time.time()
                    log.info("seen %s (%.2f)", name, score)
                    try:
                        httpx.post(f"{SERVER}/api/presence", json={"name": name, "source": "face",
                                                                   "score": round(score, 3)}, timeout=3)
                    except Exception as e:
                        log.warning("server unreachable: %s", e)
        for n in list(streak):
            if n not in seen:
                streak[n] = 0
        del frame  # nothing is kept


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

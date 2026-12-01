"""Face recognition with OpenCV's built-in models (no cloud, no dlib).

- YuNet finds faces in a camera frame.
- SFace turns each face into a 128-number fingerprint.
Fingerprints are stored per person in household/faces.json. Photos and video
frames are never saved: each frame is processed in memory and dropped.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("jarvis.face")

ROOT = Path(__file__).resolve().parent.parent
HOUSEHOLD_DIR = Path(os.getenv("JARVIS_HOUSEHOLD", ROOT / "household"))
FACES_FILE = HOUSEHOLD_DIR / "faces.json"
MODEL_DIR = Path(os.getenv("JARVIS_FACE_MODELS", ROOT / "models" / "face"))
DETECTOR = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
RECOGNIZER = MODEL_DIR / "face_recognition_sface_2021dec.onnx"
MARGIN = 0.05


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32).reshape(-1)
    n = float(np.linalg.norm(v))
    return v / n if n else v


class FaceStore:
    def __init__(self, path: Path = FACES_FILE):
        self.path = path
        self.people: dict[str, dict] = json.loads(path.read_text()) if path.exists() else {}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.people, indent=1))
        tmp.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def set(self, name: str, feat: np.ndarray, samples: int):
        self.people[name] = {"embedding": _unit(feat).round(6).tolist(), "samples": samples,
                             "updated": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    def remove(self, name: str) -> bool:
        return self.people.pop(name, None) is not None

    def matrix(self):
        names = list(self.people)
        if not names:
            return [], np.zeros((0, 128), dtype=np.float32)
        return names, np.stack([_unit(self.people[n]["embedding"]) for n in names])


class FaceID:
    def __init__(self, threshold: float = 0.40, min_face_pixels: int = 80):
        for m in (DETECTOR, RECOGNIZER):
            if not m.exists():
                raise FileNotFoundError(f"missing model {m}; run vision/get_models.sh")
        self.detector = cv2.FaceDetectorYN.create(str(DETECTOR), "", (320, 320), 0.8, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(RECOGNIZER), "")
        self.threshold = threshold
        self.min_face = min_face_pixels
        self.store = FaceStore()

    def faces(self, frame: np.ndarray) -> list[np.ndarray]:
        """Detected faces large enough to matter, biggest first."""
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, found = self.detector.detect(frame)
        if found is None:
            return []
        big = [f for f in found if f[2] >= self.min_face and f[3] >= self.min_face]
        return sorted(big, key=lambda f: -f[2] * f[3])

    def feature(self, frame: np.ndarray, face: np.ndarray) -> np.ndarray:
        aligned = self.recognizer.alignCrop(frame, face)
        return _unit(self.recognizer.feature(aligned))

    def identify(self, feat: np.ndarray) -> tuple[str | None, float]:
        names, mat = self.store.matrix()
        if not names:
            return None, 0.0
        scores = mat @ feat
        order = np.argsort(scores)[::-1]
        best = float(scores[order[0]])
        second = float(scores[order[1]]) if len(order) > 1 else -1.0
        if best < self.threshold or best - second < MARGIN:
            return None, best
        return names[order[0]], best

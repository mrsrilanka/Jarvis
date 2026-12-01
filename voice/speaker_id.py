"""Speaker recognition: who said "Hey Jarvis"?

Each household member is enrolled once. We store a 192-number voice fingerprint
(an ECAPA-TDNN speaker embedding from SpeechBrain) per person in
household/voices.json. No audio is ever saved.

At question time we compare the new fingerprint to each saved one with cosine
similarity. The best match wins if it clears the threshold and is clearly ahead
of the runner-up; otherwise the speaker is "unknown".
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

log = logging.getLogger("jarvis.speaker")

HOUSEHOLD_DIR = Path(os.getenv("JARVIS_HOUSEHOLD", Path(__file__).resolve().parent.parent / "household"))
VOICES_FILE = HOUSEHOLD_DIR / "voices.json"
MODEL_SOURCE = "speechbrain/spkrec-ecapa-voxceleb"
MIN_SECONDS = 1.0     # too little speech gives an unreliable fingerprint
MARGIN = 0.05         # best match must beat the runner-up by this much


def _unit(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32).reshape(-1)
    n = float(np.linalg.norm(v))
    return v / n if n else v


class VoiceStore:
    """Load/save fingerprints. Shared by enroll.py and the voice loop."""

    def __init__(self, path: Path = VOICES_FILE):
        self.path = path
        self.people: dict[str, dict] = {}
        if path.exists():
            self.people = json.loads(path.read_text())

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.people, indent=1))
        tmp.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def set(self, name: str, emb: np.ndarray, samples: int):
        self.people[name] = {"embedding": _unit(emb).round(6).tolist(), "samples": samples,
                             "updated": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    def remove(self, name: str) -> bool:
        return self.people.pop(name, None) is not None

    def matrix(self) -> tuple[list[str], np.ndarray]:
        names = list(self.people)
        if not names:
            return [], np.zeros((0, 192), dtype=np.float32)
        return names, np.stack([_unit(self.people[n]["embedding"]) for n in names])


class SpeakerID:
    def __init__(self, threshold: float = 0.30, adapt: bool = True, cache_dir: str | None = None):
        from speechbrain.inference.speaker import EncoderClassifier  # heavy import, lazy

        self.threshold = threshold
        self.adapt = adapt
        self.store = VoiceStore()
        self._lock = threading.Lock()
        self._last_save = 0.0
        savedir = cache_dir or os.path.join(os.getenv("HF_HOME", os.path.expanduser("~/.cache")), "spkrec-ecapa")
        log.info("loading speaker model (first run downloads ~80 MB)")
        self.model = EncoderClassifier.from_hparams(source=MODEL_SOURCE, savedir=savedir,
                                                    run_opts={"device": "cpu"})
        log.info("speaker ID ready: %d enrolled (%s)", len(self.store.people), ", ".join(self.store.people) or "none")

    def embed(self, audio: np.ndarray, rate: int = 16000) -> np.ndarray | None:
        """audio: mono float32 in [-1, 1] at 16 kHz."""
        import torch

        if len(audio) < MIN_SECONDS * rate:
            return None
        with torch.no_grad():
            emb = self.model.encode_batch(torch.from_numpy(audio.astype(np.float32))[None, :])
        return _unit(emb.squeeze().cpu().numpy())

    def identify(self, audio: np.ndarray, rate: int = 16000) -> tuple[str | None, float]:
        names, mat = self.store.matrix()
        if not names:
            return None, 0.0
        emb = self.embed(audio, rate)
        if emb is None:
            return None, 0.0
        scores = mat @ emb
        order = np.argsort(scores)[::-1]
        best = float(scores[order[0]])
        second = float(scores[order[1]]) if len(order) > 1 else -1.0
        log.info("voice scores: %s", ", ".join(f"{names[i]}={scores[i]:.2f}" for i in order))
        if best < self.threshold or best - second < MARGIN:
            return None, best
        name = names[order[0]]
        # Slowly follow gradual changes (kids' voices) only on confident matches.
        if self.adapt and best >= self.threshold + 0.15:
            with self._lock:
                p = self.store.people[name]
                new = _unit(0.97 * np.asarray(p["embedding"]) + 0.03 * emb)
                self.store.set(name, new, p.get("samples", 1))
                if time.time() - self._last_save > 600:
                    self.store.save()
                    self._last_save = time.time()
        return name, best

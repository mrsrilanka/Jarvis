"""Jarvis voice loop: wake word -> listen -> transcribe -> ask server -> speak.

Runs next to the server. On Linux it runs in its own Podman container with the
sound card passed in. On macOS, Podman containers can't reach the Mac's
microphone, so run this one natively (see README).
"""
from __future__ import annotations

import logging
import os
import platform
import queue
import shutil
import subprocess
import sys
import threading
import tempfile
import time
from pathlib import Path

import httpx
import numpy as np
import sounddevice as sd
import yaml

ROOT = Path(__file__).resolve().parent.parent
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s voice %(message)s")
log = logging.getLogger("jarvis.voice")

cfg_path = Path(os.getenv("JARVIS_CONFIG", ROOT / "config.yaml"))
if not cfg_path.exists():
    cfg_path = ROOT / "config.example.yaml"
_CFG = yaml.safe_load(cfg_path.read_text())
VCFG = _CFG.get("voice", {})
PCFG = _CFG.get("people", {}) or {}
SERVER = os.getenv("JARVIS_SERVER", VCFG.get("server_url", "http://localhost:8080")).rstrip("/")

RATE = 16000
FRAME = 1280  # 80 ms frames, what openWakeWord expects


def post(path: str, body: dict, timeout: float = 5):
    try:
        return httpx.post(f"{SERVER}{path}", json=body, timeout=timeout).json()
    except Exception as e:
        log.warning("server %s failed: %s", path, e)
        return {}


def set_state(state: str, text: str = ""):
    post("/api/state", {"state": state, "text": text})


# ---------------- text to speech ----------------
def pick_tts() -> str:
    choice = VCFG.get("tts", "auto")
    if choice != "auto":
        return choice
    if platform.system() == "Darwin" and shutil.which("say"):
        return "say"
    if shutil.which("piper") and Path(VCFG.get("piper_voice", "")).exists():
        return "piper"
    return "espeak"


TTS = pick_tts()


def speak(text: str):
    if not text:
        return
    if TTS == "say":
        subprocess.run(["say", text])
    elif TTS == "piper":
        with tempfile.NamedTemporaryFile(suffix=".wav") as f:
            subprocess.run(["piper", "--model", VCFG["piper_voice"], "--output_file", f.name],
                           input=text.encode(), check=False, capture_output=True)
            play_wav(f.name)
    else:
        subprocess.run(["espeak-ng", "-s", "165", text], check=False)


def play_wav(path: str):
    import soundfile as sf
    data, sr = sf.read(path, dtype="float32")
    sd.play(data, sr)
    sd.wait()


def chime():
    """Short rising tone so you know Jarvis is listening."""
    t = np.linspace(0, 0.15, int(RATE * 0.15), False)
    tone = 0.2 * np.sin(2 * np.pi * np.where(t < 0.075, 660, 880) * t)
    sd.play(tone.astype(np.float32), RATE)
    sd.wait()


# ---------------- main loop ----------------
def main():
    from openwakeword.model import Model
    import openwakeword
    from faster_whisper import WhisperModel

    wake = VCFG.get("wake_word", "hey_jarvis")
    threshold = float(VCFG.get("wake_threshold", 0.5))
    log.info("loading wake word model '%s'", wake)
    try:
        openwakeword.utils.download_models([wake])
    except Exception as e:
        log.info("model download skipped: %s", e)
    oww = Model(wakeword_models=[wake], inference_framework="onnx")

    wmodel = VCFG.get("whisper_model", "base.en")
    log.info("loading whisper '%s' (first run downloads it)", wmodel)
    whisper = WhisperModel(wmodel, device="cpu", compute_type="int8")

    speaker_id = None
    if PCFG.get("voice_id"):
        try:
            from speaker_id import SpeakerID
            speaker_id = SpeakerID(threshold=float(PCFG.get("voice_threshold", 0.30)),
                                   adapt=bool(PCFG.get("voice_adapt", True)))
        except Exception as e:
            log.warning("voice recognition disabled: %s", e)

    # Speak greetings the server queues (for example when the camera sees someone),
    # but only while Jarvis isn't already busy with a question.
    busy = threading.Lock()

    def greeter():
        while True:
            time.sleep(1.0)
            if not busy.acquire(blocking=False):
                continue
            try:
                try:
                    text = httpx.get(f"{SERVER}/api/say", timeout=3).json().get("text", "")
                except Exception:
                    text = ""
                if text:
                    set_state("speaking", text)
                    speak(text)
                    set_state("idle")
            finally:
                busy.release()

    threading.Thread(target=greeter, daemon=True).start()

    max_secs = float(VCFG.get("max_listen_seconds", 10))
    silence_secs = float(VCFG.get("silence_seconds", 1.2))

    audio_q: queue.Queue[np.ndarray] = queue.Queue()

    def cb(indata, frames, t, status):
        audio_q.put(indata[:, 0].copy())

    log.info("TTS engine: %s. Say '%s'…", TTS, wake.replace("_", " "))
    with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME, callback=cb):
        while True:
            frame = audio_q.get()
            scores = oww.predict(frame)
            if max(scores.values()) < threshold:
                continue

            # ---- wake word heard ----
            log.info("wake word (%.2f)", max(scores.values()))
            busy.acquire()
            try:
                handle_question(audio_q, whisper, speaker_id, max_secs, silence_secs)
            finally:
                oww.reset()
                while not audio_q.empty():  # ignore our own voice
                    audio_q.get_nowait()
                busy.release()


def record_question(audio_q: queue.Queue, max_secs: float, silence_secs: float) -> np.ndarray:
    """Collect audio until the speaker pauses, then return float32 samples."""
    chunks, quiet, started = [], 0.0, time.time()
    noise_floor = None
    while time.time() - started < max_secs:
        f = audio_q.get()
        chunks.append(f)
        rms = float(np.sqrt(np.mean((f.astype(np.float32) / 32768) ** 2)))
        noise_floor = rms if noise_floor is None else min(noise_floor * 1.02 + 1e-5, rms + 0.002)
        speaking = rms > max(0.012, noise_floor * 3)
        quiet = 0.0 if speaking else quiet + FRAME / RATE
        if quiet >= silence_secs and time.time() - started > 1.0:
            break
    return np.concatenate(chunks).astype(np.float32) / 32768


def handle_question(audio_q, whisper, speaker_id, max_secs, silence_secs):
    set_state("listening")
    chime()
    while not audio_q.empty():  # drop audio captured during the chime
        audio_q.get_nowait()

    audio = record_question(audio_q, max_secs, silence_secs)
    set_state("thinking", "Transcribing")
    segments, _ = whisper.transcribe(audio, language="en", beam_size=1, vad_filter=True)
    text = " ".join(s.text.strip() for s in segments).strip()
    log.info("heard: %r", text)
    if not text:
        set_state("idle")
        return

    speaker = None
    if speaker_id is not None:
        try:
            speaker, score = speaker_id.identify(audio, RATE)
            log.info("speaker: %s (%.2f)", speaker or "unknown", score)
        except Exception as e:
            log.warning("speaker ID failed: %s", e)

    reply = post("/api/ask", {"text": text, "speaker": speaker}, timeout=60).get("answer", "")
    set_state("speaking", reply)
    speak(reply)
    set_state("idle")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)

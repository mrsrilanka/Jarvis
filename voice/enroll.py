"""Enrol a household member's voice so Jarvis can greet them by name.

  python voice/enroll.py --name Rainer            # record 5 short phrases from the mic
  python voice/enroll.py --name Alex --files a.wav b.wav
  python voice/enroll.py --list
  python voice/enroll.py --remove Alex

Stop the voice loop first so the microphone is free:
  podman compose stop voice
Only a voice fingerprint (numbers) is saved, never the recording.
"""
from __future__ import annotations

import argparse
import sys
import time

import numpy as np

from speaker_id import SpeakerID, VoiceStore, VOICES_FILE, _unit

RATE = 16000
PHRASES = [
    "Hey Jarvis, what's the weather like today?",
    "How long will it take to drive to school this morning?",
    "Tell me the latest news headlines, please.",
    "What time should I leave for the gym?",
    "Jarvis, set a reminder to call grandma tonight.",
]


def record(seconds: float) -> np.ndarray:
    import sounddevice as sd
    audio = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="float32")
    sd.wait()
    return audio[:, 0]


def load_wav(path: str) -> np.ndarray:
    import soundfile as sf
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    data = data.mean(axis=1)
    if sr != RATE:  # simple linear resample; fine for fingerprints
        n = int(len(data) * RATE / sr)
        data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data).astype(np.float32)
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", help="person's name, exactly as in config.yaml people.members")
    ap.add_argument("--files", nargs="*", help="enrol from WAV files instead of the mic")
    ap.add_argument("--seconds", type=float, default=4.0, help="length of each recording")
    ap.add_argument("--list", action="store_true", help="show who is enrolled")
    ap.add_argument("--remove", metavar="NAME", help="delete a person's voice fingerprint")
    a = ap.parse_args()

    store = VoiceStore()
    if a.list:
        if not store.people:
            print("Nobody enrolled yet.")
        for n, p in store.people.items():
            print(f"{n:<16} {p['samples']} samples, updated {p['updated']}")
        return
    if a.remove:
        print("Removed." if store.remove(a.remove) else f"{a.remove} was not enrolled.")
        store.save()
        return
    if not a.name:
        ap.error("--name is required")

    sid = SpeakerID()
    clips: list[np.ndarray] = []
    if a.files:
        clips = [load_wav(f) for f in a.files]
    else:
        print(f"\nEnrolling {a.name}. Stand where you normally talk to Jarvis and speak naturally.")
        for i, phrase in enumerate(PHRASES, 1):
            input(f"\n[{i}/{len(PHRASES)}] Press Enter, then say:  \"{phrase}\"")
            print("  Recording…", end="", flush=True)
            clips.append(record(a.seconds))
            print(" done.")
            time.sleep(0.2)

    embs = [e for e in (sid.embed(c) for c in clips) if e is not None]
    if len(embs) < 2:
        sys.exit("Not enough speech captured. Try again a little closer to the mic.")
    embs = np.stack(embs)
    centroid = _unit(embs.mean(axis=0))
    consistency = float((embs @ centroid).mean())

    # Warn if this voice is very close to someone already enrolled.
    names, mat = store.matrix()
    for n, s in zip(names, mat @ centroid if len(names) else []):
        if n != a.name and s > 0.6:
            print(f"  Note: this voice is very similar to {n} (score {s:.2f}). Jarvis may mix you up.")

    store.set(a.name, centroid, len(embs))
    store.save()
    print(f"\nSaved {a.name} ({len(embs)} samples, consistency {consistency:.2f}) to {VOICES_FILE}")
    if consistency < 0.6:
        print("Consistency is low; re-run in a quieter room for better accuracy.")
    print("Restart the voice loop to use it:  podman compose --profile voice up -d")


if __name__ == "__main__":
    main()

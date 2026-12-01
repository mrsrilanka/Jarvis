"""Enrol a household member's face for greet-on-sight.

  python vision/enroll_face.py --name Rainer            # look at the camera for ~6 seconds
  python vision/enroll_face.py --name Alex --photos a.jpg b.jpg
  python vision/enroll_face.py --list
  python vision/enroll_face.py --remove Alex

Stop the camera loop first so the webcam is free:
  podman compose stop vision
Only a face fingerprint (numbers) is saved, never the photo.
"""
from __future__ import annotations

import argparse
import sys
import time

import cv2
import numpy as np
import yaml

from face_id import FaceID, FaceStore, FACES_FILE, _unit, ROOT


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", help="person's name, exactly as in config.yaml people.members")
    ap.add_argument("--photos", nargs="*", help="enrol from photos instead of the webcam")
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--camera", type=int, default=None)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--remove", metavar="NAME")
    a = ap.parse_args()

    store = FaceStore()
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

    fid = FaceID(min_face_pixels=60)
    feats: list[np.ndarray] = []
    if a.photos:
        for p in a.photos:
            img = cv2.imread(p)
            faces = fid.faces(img) if img is not None else []
            if not faces:
                print(f"  no clear face in {p}, skipped")
                continue
            feats.append(fid.feature(img, faces[0]))
    else:
        cfg = {}
        for c in (ROOT / "config.yaml", ROOT / "config.example.yaml"):
            if c.exists():
                cfg = yaml.safe_load(c.read_text()).get("people", {}) or {}
                break
        cam = cv2.VideoCapture(a.camera if a.camera is not None else int(cfg.get("camera", 0)))
        if not cam.isOpened():
            sys.exit("Cannot open the camera.")
        input(f"\nEnrolling {a.name}. Stand about 1 m from the camera, press Enter, "
              "then slowly turn your head a little left and right.")
        end = time.time() + a.seconds
        while time.time() < end:
            ok, frame = cam.read()
            if ok:
                faces = fid.faces(frame)
                if len(faces) == 1:  # skip frames with nobody or several people
                    feats.append(fid.feature(frame, faces[0]))
            time.sleep(0.15)
        cam.release()

    if len(feats) < 3:
        sys.exit(f"Only {len(feats)} clear face samples. Improve the lighting and try again.")
    feats_arr = np.stack(feats)
    centroid = _unit(feats_arr.mean(axis=0))
    consistency = float((feats_arr @ centroid).mean())
    store.set(a.name, centroid, len(feats))
    store.save()
    print(f"\nSaved {a.name} ({len(feats)} samples, consistency {consistency:.2f}) to {FACES_FILE}")
    print("Restart the camera loop to use it:  podman compose --profile face up -d")


if __name__ == "__main__":
    main()

#!/usr/bin/env sh
# Download OpenCV's face detection (YuNet) and recognition (SFace) models.
# Used by the vision container build, and on a Mac before running natively.
set -eu
DEST="${1:-$(dirname "$0")/../models/face}"
BASE=https://github.com/opencv/opencv_zoo/raw/main/models
mkdir -p "$DEST"
curl -fsSL -o "$DEST/face_detection_yunet_2023mar.onnx" \
  "$BASE/face_detection_yunet/face_detection_yunet_2023mar.onnx"
curl -fsSL -o "$DEST/face_recognition_sface_2021dec.onnx" \
  "$BASE/face_recognition_sface/face_recognition_sface_2021dec.onnx"
echo "Face models saved to $DEST"

#!/usr/bin/env sh
# Build Jarvis, tag the images with the version in VERSION, and start it.
#
#   ./scripts/build.sh                                  # server only (Mac)
#   ./scripts/build.sh --profile voice                  # server + voice (wall host)
#   ./scripts/build.sh --profile voice --profile face   # + face recognition
#
# Each image gets two tags: :latest (what Compose runs) and :<version>, so you can
# switch back to an earlier build without rebuilding. See README "Versioning".
set -eu
cd "$(dirname "$0")/.."
JARVIS_VERSION="$(tr -d ' \n' < VERSION)"
export JARVIS_VERSION
echo "==> Building Jarvis $JARVIS_VERSION"
podman compose "$@" build
for svc in server voice vision; do
  img="localhost/jarvis-$svc"
  if podman image exists "$img:latest"; then
    podman tag "$img:latest" "$img:$JARVIS_VERSION"
    echo "    tagged $img:$JARVIS_VERSION"
  fi
done
podman compose "$@" up -d
echo "==> Jarvis $JARVIS_VERSION is running"

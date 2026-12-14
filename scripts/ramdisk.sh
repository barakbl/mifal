#!/usr/bin/env bash
# A RAM disk for the server tests' temp files (macOS only; docs/ci.md, "Test speed").
#   scripts/ramdisk.sh create [size_mb]   (default 4096)   then: export MIFAL_TEST_TMP=/Volumes/mifal-ram
#   scripts/ramdisk.sh destroy
set -euo pipefail

NAME=mifal-ram
MOUNT="/Volumes/$NAME"

if [ "$(uname -s)" != "Darwin" ]; then
  echo "ramdisk.sh only works on macOS (use a tmpfs mount on Linux, or leave MIFAL_TEST_TMP unset)" >&2
  exit 1
fi

case "${1:-}" in
  create)
    size_mb="${2:-4096}"
    if [ -d "$MOUNT" ]; then
      echo "$MOUNT already exists"
    else
      dev="$(hdiutil attach -nomount "ram://$((size_mb * 2048))" | awk 'NR==1{print $1}')"
      if [ -z "$dev" ]; then
        echo "could not attach a RAM device" >&2
        exit 1
      fi
      if ! diskutil erasevolume HFS+ "$NAME" "$dev" >/dev/null; then
        hdiutil detach "$dev" -force >/dev/null 2>&1 || true
        echo "could not format $dev; detached it" >&2
        exit 1
      fi
      echo "created $MOUNT (${size_mb} MB)"
    fi
    echo "export MIFAL_TEST_TMP=$MOUNT"
    ;;
  destroy)
    if [ -d "$MOUNT" ]; then
      hdiutil detach "$MOUNT" -force >/dev/null
      echo "ejected $MOUNT"
    else
      echo "$MOUNT is not mounted"
    fi
    ;;
  *)
    echo "usage: $0 create [size_mb] | destroy" >&2
    exit 2
    ;;
esac

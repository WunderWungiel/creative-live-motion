#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Installs a finished package, checks it, and removes it again. It cannot test
# the camera or the kernel module.
# Usage: smoke.sh <package-file> <version>
# Changes the system: run it as root in a clean container (build.sh does).
set -euo pipefail

PACKAGE=$(realpath "${1:?usage: smoke.sh <package-file> <version>}")
VERSION=${2:?usage: smoke.sh <package-file> <version>}
NAME=creative-live-motion
LIBDIR=/usr/lib/$NAME

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

# expect <what> <text> <output>: the output must contain the text.
expect() {
  [[ $3 == *"$2"* ]] || fail "$1 lacks '$2':"$'\n'"$3"
}

# Weak dependencies stay out, so that a missing hard one shows up.
# install_tools adds gst-inspect-1.0, which only this script needs.
case "$PACKAGE" in
  *.deb)
    export DEBIAN_FRONTEND=noninteractive
    apt-get -qq update
    # dpkg syncs to disk after every step, which is slow and pointless in here.
    apt-get -qq install -y --no-install-recommends eatmydata >/dev/null
    install_package() { eatmydata apt-get install -y --no-install-recommends "$PACKAGE"; }
    install_tools() { eatmydata apt-get install -y --no-install-recommends gstreamer1.0-tools; }
    package_version() { dpkg-query -W -f '${Version}' "$NAME"; }
    remove_package() { apt-get remove -y "$NAME"; }
    ;;
  *.rpm)
    if command -v zypper >/dev/null; then
      zypper --non-interactive --quiet refresh
      install_package() {
        zypper --non-interactive install --no-recommends --allow-unsigned-rpm "$PACKAGE"
      }
      install_tools() {
        zypper --non-interactive install --no-recommends gstreamer-utils
      }
      remove_package() { zypper --non-interactive remove "$NAME"; }
    else
      # Fedora has v4l2loopback only in RPM Fusion.
      dnf install -y --quiet \
        "https://download1.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm"
      install_package() { dnf install -y --setopt=install_weak_deps=False "$PACKAGE"; }
      install_tools() { dnf install -y --setopt=install_weak_deps=False /usr/bin/gst-inspect-1.0; }
      # Unused dependencies include packages that dnf protects.
      remove_package() { dnf remove -y --no-autoremove "$NAME"; }
    fi
    package_version() { rpm -q --qf '%{VERSION}' "$NAME"; }
    ;;
  *.pkg.tar.*)
    # Arch has no partial upgrades: bring the image up to date first.
    pacman -Syu --noconfirm >/dev/null
    install_package() { pacman -U --noconfirm "$PACKAGE"; }
    install_tools() { :; }
    package_version() { pacman -Q "$NAME" | cut -d' ' -f2; }
    remove_package() { pacman -R --noconfirm "$NAME"; }
    ;;
  *) fail "unknown package type: $PACKAGE" ;;
esac

output=$(install_package 2>&1) || fail "installing failed:"$'\n'"$output"
echo "$output"
expect 'the install output' 'Plug in the camera' "$output"
[[ $(package_version) == "$VERSION"* ]] || fail "installed version is $(package_version)"

output=$(install_tools 2>&1) || fail "installing gst-inspect-1.0 failed:"$'\n'"$output"
for element in v4l2src bayer2rgb videobalance gamma videoconvert v4l2sink; do
  gst-inspect-1.0 "$element" >/dev/null || fail "GStreamer has no $element"
done

expect 'v4l2loopback-ctl add' '--exclusive-caps' "$(v4l2loopback-ctl add '-?' 2>&1 || true)"

creative-live-motion-ptz --help || fail 'creative-live-motion-ptz --help failed'
for module in daemon gui.window; do
  /usr/bin/python3 -I -c "
import sys
sys.path.insert(0, '$LIBDIR')
import creative_live_motion.$module" || fail "cannot import creative_live_motion.$module"
done

if command -v systemd-analyze >/dev/null; then
  systemd-analyze verify "/usr/lib/systemd/system/$NAME@.service" || fail 'the system unit is invalid'
  XDG_RUNTIME_DIR=$(mktemp -d) systemd-analyze --user verify "/usr/lib/systemd/user/$NAME@.service" ||
    fail 'the user unit is invalid'
fi

# Installing again after a removal is a new installation, not an upgrade.
output=$(remove_package 2>&1) || fail "removing failed:"$'\n'"$output"
output=$(install_package 2>&1) || fail "installing again failed:"$'\n'"$output"
expect 'the output of installing again' 'Plug in the camera' "$output"

output=$(remove_package 2>&1) || fail "removing failed:"$'\n'"$output"
echo "$output"
for path in "$LIBDIR" "/usr/bin/$NAME"; do
  [[ ! -e $path && ! -L $path ]] || fail "$path is still there after removal"
done

echo "PASS: $(basename "$PACKAGE")"

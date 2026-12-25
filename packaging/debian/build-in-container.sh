#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds the .deb. build.sh runs it as root in the distribution's container.
# Usage: build-in-container.sh <target> <version>
set -euo pipefail

TARGET=${1:?usage: build-in-container.sh <target> <version>}
VERSION=${2:?usage: build-in-container.sh <target> <version>}
MAINTAINER='Wunder Wungiel <WunderWungiel@users.noreply.github.com>'

case "$TARGET" in
  debian13)    suffix=~deb13 ;;
  ubuntu26.04) suffix=~ubuntu26.04 ;;
  *) echo "build-in-container.sh: unknown target $TARGET" >&2; exit 2 ;;
esac

export DEBIAN_FRONTEND=noninteractive
apt-get -qq update
# dpkg syncs to disk after every step, which is slow and pointless in here.
apt-get -qq install -y --no-install-recommends eatmydata >/dev/null
eatmydata apt-get -qq install -y --no-install-recommends build-essential >/dev/null

# Build as an ordinary user, like the test suite expects.
useradd --create-home builder
build=/home/builder/build
mkdir "$build"
tar -xzf "/in/creative-live-motion-$VERSION.tar.gz" -C "$build"
src=$build/creative-live-motion-$VERSION
cp -R "$src/packaging/debian" "$src/debian"
rm "$src/debian/build-in-container.sh"
sed -i "s/@MAINTAINER@/$MAINTAINER/" "$src/debian/control"

for script in postinst prerm postrm; do
  sed -i -e "/^#SCRIPTLETS#\$/{r $src/packaging/scriptlets.sh" -e 'd}' "$src/debian/$script"
done

cat >"$src/debian/changelog" <<CHANGELOG
creative-live-motion ($VERSION-${PACKAGE_REVISION:-1}$suffix) unstable; urgency=medium

  * Release $VERSION. See
    https://github.com/WunderWungiel/creative-live-motion/releases

 -- $MAINTAINER  $(date -R)
CHANGELOG
chown -R builder: "$build"

eatmydata apt-get -qq build-dep -y --no-install-recommends "$src" >/dev/null

cd "$src"
runuser -u builder -- dpkg-buildpackage -b -uc -us
cp "$build"/*.deb /out/

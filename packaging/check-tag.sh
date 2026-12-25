#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Succeeds only if a release tag matches the version in Makefile.
# Usage: check-tag.sh <tag>
set -euo pipefail

TAG=${1:?usage: check-tag.sh <tag>}
version=$(sed -n 's/^VERSION = //p' "$(dirname "$0")/../Makefile")
if [[ -z $version || $TAG != "v$version" ]]; then
  echo "check-tag.sh: tag '$TAG' does not match version '$version' in Makefile" >&2
  exit 1
fi

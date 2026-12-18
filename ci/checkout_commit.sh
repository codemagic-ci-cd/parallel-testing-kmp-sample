#!/usr/bin/env bash
# Child builds are started by branch name, so a push that lands while the
# coordinator runs would make them test a newer commit. The coordinator passes
# its own commit in FAN_OUT_COMMIT; check that commit out if the branch moved.
set -euo pipefail

head=$(git rev-parse HEAD)
if [ -z "${FAN_OUT_COMMIT:-}" ] || [ "$head" = "$FAN_OUT_COMMIT" ]; then
  echo "Testing $head"
  exit 0
fi

echo "Branch is at $head, coordinator is at $FAN_OUT_COMMIT. Checking out $FAN_OUT_COMMIT."
git cat-file -e "$FAN_OUT_COMMIT^{commit}" 2>/dev/null || git fetch --depth=1 origin "$FAN_OUT_COMMIT"
git checkout --detach --force "$FAN_OUT_COMMIT"

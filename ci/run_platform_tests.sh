#!/usr/bin/env bash
# Runs the shared module's tests for one platform and copies the JUnit XML to
# test-results/<platform>/ so the coordinator and test_report can find it.
set -uo pipefail

case "$1" in
  android) task=":shared:testAndroidHostTest" ;;
  ios)     task=":shared:iosSimulatorArm64Test" ;;
  *)       echo "Unknown platform '$1' (expected android or ios)"; exit 2 ;;
esac

status=0
./gradlew "$task" --continue || status=$?

mkdir -p "test-results/$1"
find shared/build/test-results -name '*.xml' -exec cp {} "test-results/$1/" \;
echo "Collected $(ls "test-results/$1" | wc -l | tr -d ' ') JUnit file(s) for $1"
exit $status

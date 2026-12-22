# Fan-out / fan-in sample: Kotlin Multiplatform tests on two machines

A Kotlin Multiplatform module whose Android tests run on Linux while its iOS
tests run on a Mac at the same time. The coordinator workflow starts the iOS
build through the Codemagic REST API, runs the Android tests itself and
publishes one merged JUnit report.

Companion to the Codemagic docs guide [Parallel testing on multiple machines](https://docs.codemagic.io/yaml-testing/parallel-testing/).

## Layout

| Path | What it is |
|---|---|
| `shared/` | KMP module (Android host tests, iOS simulator tests, common tests) |
| `codemagic.yaml` | Single-machine and parallel workflows |
| `ci/fan_out.py` | Coordinator: starts child builds, waits, merges JUnit |
| `ci/fan-out-plan.json` | Which child builds to start and on which machine |
| `ci/run_platform_tests.sh` | Runs one platform's tests and collects JUnit XML |
| `ci/checkout_commit.sh` | Makes a child build test the same code as the coordinator, including pull request merges |

## Setup

1. Add the repository to Codemagic.
2. Create a variable group named `codemagic_api` with a secret variable
   `CODEMAGIC_API_TOKEN` holding a Codemagic API token.
3. Start the `kmp-tests` workflow, or push a commit.

`FAIL_ONE_TEST=true` (forwarded to the iOS build with
`FAN_OUT_FORWARD_VARS=FAIL_ONE_TEST`) makes one common test fail on both
platforms, to check failure reporting.

<!-- Branch used to check pull request status checks and pull request merges. Safe to delete. -->

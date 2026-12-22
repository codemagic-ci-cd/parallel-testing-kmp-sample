#!/usr/bin/env python3
"""Fan-out / fan-in coordinator for Codemagic builds.

Starts child builds through the Codemagic REST API (v3), waits for all of
them, downloads their JUnit XML artifacts, and merges them with the
coordinator's own results into one report for `test_report`.

Usage (from codemagic.yaml):

    python3 ci/fan_out.py start --plan ci/fan-out-plan.json
    ... run the coordinator's own share of the tests ...
    python3 ci/fan_out.py wait --local-results "test-results/*.xml" \
        --output test-results/merged/junit.xml

In each child workflow, as the first step:

    python3 ci/fan_out.py watch-parent

Environment:
    CODEMAGIC_API_TOKEN   Codemagic API token (store it as a secret)
    CM_PROJECT_ID         Set by Codemagic. Children are started in the same app.
    CM_BRANCH / CM_TAG    Set by Codemagic. Children are started from the same ref.
    CM_PULL_REQUEST,      Set by Codemagic. When a pull request build tests a merge
    CM_COMMIT             commit (HEAD differs from CM_COMMIT, the source commit),
                          children are told how to make the same merge.
    CM_BUILD_ID           Set by Codemagic. In a child, the build that watch-parent
                          cancels when the coordinator stops.
    FAN_OUT_FORWARD_VARS  Optional. Comma-separated names of variables to copy
                          from the coordinator to every child build.

Python 3 standard library only.
"""

import argparse
import glob
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

API = os.environ.get("CODEMAGIC_API_URL", "https://codemagic.io/api/v3")
STATE_FILE = os.path.join(os.environ.get("CM_BUILD_DIR", "."), ".fan-out", "state.json")
TERMINAL = {"finished", "failed", "canceled", "timeout", "skipped"}


def log(message):
    print(message, flush=True)


def token():
    value = os.environ.get("CODEMAGIC_API_TOKEN")
    if not value:
        sys.exit("CODEMAGIC_API_TOKEN is not set. Add it to a secret variable group.")
    return value


def request(method, path_or_url, body=None, raw=False, attempts=5):
    """Call the API with retries for rate limits, 5xx responses and network errors."""
    url = path_or_url if path_or_url.startswith("http") else API + path_or_url
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("x-auth-token", token())
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = resp.read()
                if raw:
                    return resp.status, payload
                return resp.status, json.loads(payload) if payload else None
        except urllib.error.HTTPError as err:
            if err.code == 429 and attempt < attempts:
                wait = min(int(err.headers.get("ratelimit-reset", "30")), 120)
                log(f"  Rate limited, retrying in {wait}s")
                time.sleep(wait)
                continue
            if err.code >= 500 and attempt < attempts:
                time.sleep(5 * attempt)
                continue
            return err.code, err.read().decode(errors="replace")
        except (urllib.error.URLError, TimeoutError) as err:
            if attempt < attempts:
                log(f"  Network error ({err}), retrying")
                time.sleep(5 * attempt)
                continue
            raise
    raise RuntimeError("unreachable")


def cancel(build_id):
    status, _ = request("POST", f"/builds/{build_id}/cancel")
    # 204: canceled. 409: the build had already finished.
    return status in (204, 409)


def build_url(app_id, build_id):
    return f"https://codemagic.io/app/{app_id}/build/{build_id}"


def download_matching(artifact, pattern, target_dir):
    """Download an artifact and return the local files whose names match pattern.

    Codemagic packs the files a workflow's artifact globs match into one
    <app>_<n>_artifacts.zip, so zip artifacts are opened and searched too.
    """
    status, payload = request("GET", artifact["short_lived_download_url"], raw=True)
    if status != 200:
        raise RuntimeError(f"downloading {artifact['name']} failed with HTTP {status}")
    os.makedirs(target_dir, exist_ok=True)
    found = []
    if artifact["name"].endswith(".zip"):
        archive = zipfile.ZipFile(io.BytesIO(payload))
        for member in archive.namelist():
            if member.endswith("/") or not pattern.search(os.path.basename(member)):
                continue
            # Flatten the member's path so files from different folders don't collide.
            target = os.path.join(target_dir, member.strip("/").replace("/", "__"))
            with open(target, "wb") as f:
                f.write(archive.read(member))
            found.append(target)
    elif pattern.search(artifact["name"]):
        target = os.path.join(target_dir, os.path.basename(artifact["name"]))
        with open(target, "wb") as f:
            f.write(payload)
        found.append(target)
    return found


def load_plan(path):
    with open(path) as f:
        plan = json.load(f)
    children = [{"priority": plan.get("priority"), **child} for child in plan.get("children", [])]
    if "shards" in plan:
        # Shorthand: shard 0 runs in the coordinator, children get 1..N-1.
        total = int(plan["shards"])
        for index in range(1, total):
            children.append({
                "name": f"shard-{index}",
                "workflow_id": plan["workflow_id"],
                "instance_type": plan.get("instance_type"),
                "priority": plan.get("priority"),
                "variables": {"SHARD_INDEX": str(index), "SHARD_TOTAL": str(total),
                              **plan.get("variables", {})},
            })
    return children


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def tested_code():
    """Describe the files this build tests, so children can test the same files.

    For pull requests, Codemagic checks out the target branch and merges the
    pull request into it on the build machine. CM_COMMIT is then the source
    commit, and the merge commit exists only on this machine, so children get
    the two commits to merge instead.
    """
    try:
        head = git("rev-parse", "HEAD")
        tree = git("rev-parse", "HEAD^{tree}")
        parents = git("rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
    except (OSError, subprocess.CalledProcessError):
        return {"FAN_OUT_COMMIT": os.environ.get("CM_COMMIT", "")}
    code = {"FAN_OUT_COMMIT": head, "FAN_OUT_TREE": tree}
    # Codemagic's merge is a fast-forward when the pull request already contains
    # the target commit. HEAD is then the pull request's own commit, which can
    # itself be a merge commit, and children can check it out directly.
    pr_merge = (os.environ.get("CM_PULL_REQUEST") == "true"
                and head != os.environ.get("CM_COMMIT") and len(parents) == 2)
    if pr_merge:
        code["FAN_OUT_MERGE"] = " ".join(parents)
    return code


def start(args):
    app_id = os.environ.get("FAN_OUT_APP_ID") or os.environ["CM_PROJECT_ID"]
    ref = {"tag": os.environ["CM_TAG"]} if os.environ.get("CM_TAG") else {"branch": os.environ["CM_BRANCH"]}
    code = tested_code()
    commit = code["FAN_OUT_COMMIT"]
    parent = os.environ.get("CM_BUILD_ID", "local")
    forwarded = {}
    for name in filter(None, os.environ.get("FAN_OUT_FORWARD_VARS", "").split(",")):
        if name.strip() in os.environ:
            forwarded[name.strip()] = os.environ[name.strip()]

    children = load_plan(args.plan)
    if args.split and os.path.exists(args.split):
        # Optional precomputed split (for example by test duration): each shard
        # gets its file list in SHARD_FILES instead of computing a count split.
        with open(args.split) as f:
            split = json.load(f)
        for child in children:
            index = child.get("variables", {}).get("SHARD_INDEX")
            if index is not None:
                child["variables"]["SHARD_FILES"] = " ".join(split[str(index)])
    started = []
    log(f"Starting {len(children)} child build(s) on {ref} at commit {commit or 'unknown'} "
        f"(CM_COMMIT {os.environ.get('CM_COMMIT', 'unset')})")
    if "FAN_OUT_MERGE" in code:
        log(f"  Pull request merge: children merge {code['FAN_OUT_MERGE'].split()[1]} "
            f"into {code['FAN_OUT_MERGE'].split()[0]}")
    try:
        for child in children:
            variables = {**forwarded, **child.get("variables", {}),
                         **code, "FAN_OUT_PARENT_BUILD_ID": parent}
            body = {
                "workflow_id": child["workflow_id"],
                **ref,
                "environment": {"variables": variables},
                "labels": ["fan-out", f"parent-{parent}"],
            }
            if child.get("instance_type"):
                body["instance_type"] = child["instance_type"]
            if child.get("priority") is not None:
                # Children start ahead of newly queued builds with a lower priority.
                body["priority"] = child["priority"]
            status, resp = request("POST", f"/apps/{app_id}/builds", body)
            if status != 202:
                raise RuntimeError(f"Starting {child['name']} failed: HTTP {status} {resp}")
            build_id = resp["data"]["id"]
            started.append({"name": child["name"], "build_id": build_id,
                            "instance_type": child.get("instance_type")})
            log(f"  {child['name']}: {build_url(app_id, build_id)}")
    except Exception:
        for child in started:
            cancel(child["build_id"])
        log("Canceled the child builds that had already started.")
        raise

    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump({"app_id": app_id, "started_at": time.time(), "children": started}, f, indent=2)


def last_report(args):
    """Fetch the merged JUnit report from the last passing coordinator build.

    Never fails the build: without a report the caller falls back to a count split.
    """
    app_id = os.environ.get("FAN_OUT_APP_ID") or os.environ["CM_PROJECT_ID"]
    status, resp = request("GET", f"/apps/{app_id}")
    if status != 200:
        log(f"Could not read the app (HTTP {status}); no timings used")
        return
    team_id = resp["data"]["team_id"]
    pattern = re.compile(args.artifact_pattern)
    for branch in dict.fromkeys(filter(None, [os.environ.get("CM_BRANCH"), args.fallback_branch])):
        query = urllib.parse.urlencode({"app_id": app_id, "workflow_id": args.workflow_id,
                                        "branch": branch, "status": "finished", "page_size": 1})
        status, resp = request("GET", f"/teams/{team_id}/builds?{query}")
        if status != 200 or not resp["data"]:
            continue
        build = resp["data"][0]
        for artifact in build.get("artifacts", []):
            files = download_matching(artifact, pattern, os.path.dirname(args.output) or ".")
            if files:
                os.replace(files[0], args.output)
                log(f"Using timings from build {build['id']} on {branch}")
                return
    log("No earlier passing run with a merged report; no timings used")


def read_suites(path, source):
    """Return the <testsuite> elements in a JUnit file, tagged with their source."""
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.iter("testsuite")
    result = []
    for suite in suites:
        # Nested suites are flattened; only suites that hold test cases are kept.
        if suite.find("testcase") is None:
            continue
        suite.set("name", f"[{source}] {suite.get('name', os.path.basename(path))}")
        result.append(suite)
    return result


def count(suite):
    cases = suite.findall("testcase")
    failures = sum(1 for c in cases if c.find("failure") is not None)
    errors = sum(1 for c in cases if c.find("error") is not None)
    skipped = sum(1 for c in cases if c.find("skipped") is not None)
    duration = sum(float(c.get("time") or 0) for c in cases)
    return len(cases), failures, errors, skipped, duration


def fmt_time(seconds):
    # Unit tests often take milliseconds, which would round to 0.0s.
    return f"{seconds:.1f}s" if seconds >= 1 else f"{seconds * 1000:.0f}ms"


def merge(sources, output):
    merged = ET.Element("testsuites", name="fan-out merged results")
    totals = [0, 0, 0, 0, 0.0]
    per_source = {}
    for source, files in sources.items():
        per_source[source] = [0, 0, 0, 0, 0.0]
        for path in files:
            for suite in read_suites(path, source):
                tests, failures, errors, skipped, duration = count(suite)
                suite.set("tests", str(tests))
                suite.set("failures", str(failures))
                suite.set("errors", str(errors))
                suite.set("skipped", str(skipped))
                suite.set("time", f"{duration:.3f}")
                merged.append(suite)
                for i, value in enumerate((tests, failures, errors, skipped, duration)):
                    totals[i] += value
                    per_source[source][i] += value
    for key, value in zip(("tests", "failures", "errors", "skipped"), totals):
        merged.set(key, str(value))
    merged.set("time", f"{totals[4]:.3f}")
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    ET.ElementTree(merged).write(output, encoding="utf-8", xml_declaration=True)
    return totals, per_source


def wait(args):
    with open(STATE_FILE) as f:
        state = json.load(f)
    app_id, children = state["app_id"], state["children"]
    deadline = state["started_at"] + args.timeout
    pending = {c["build_id"]: c for c in children}
    builds = {}

    def cancel_pending(reason):
        log(f"{reason}: canceling {len(pending)} unfinished child build(s)")
        for build_id, child in pending.items():
            log(f"  {child['name']}: {'canceled' if cancel(build_id) else 'cancel request failed'}")

    log(f"Waiting for {len(pending)} child build(s), timeout {args.timeout}s")
    while pending:
        for build_id in list(pending):
            status, resp = request("GET", f"/builds/{build_id}")
            if status == 404 and time.time() - state["started_at"] < 300:
                continue  # A newly accepted build can 404 for a short while.
            if status != 200:
                log(f"  {pending[build_id]['name']}: HTTP {status} {resp}")
                continue
            build = resp["data"]
            if build["status"] in TERMINAL:
                builds[build_id] = build
                log(f"  {pending.pop(build_id)['name']}: {build['status']} "
                    f"on {build.get('instance_type')} at {(build.get('commit') or {}).get('hash')}")
        if not pending:
            break
        if time.time() > deadline:
            cancel_pending("Timeout reached")
            break
        time.sleep(args.poll)

    problems = []
    local = sorted(f for pattern in args.local_results for f in glob.glob(pattern, recursive=True))
    sources = {args.local_name: local}
    if not local:
        problems.append(f"{args.local_name}: no local JUnit results found")

    pattern = re.compile(args.artifact_pattern)
    for child in children:
        name, build_id = child["name"], child["build_id"]
        build = builds.get(build_id)
        sources[name] = []
        if build is None:
            problems.append(f"{name}: did not finish before the timeout ({build_url(app_id, build_id)})")
            continue
        if build["status"] != "finished":
            problems.append(f"{name}: ended with status '{build['status']}' ({build_url(app_id, build_id)})")
        for artifact in build.get("artifacts", []):
            try:
                sources[name] += download_matching(artifact, pattern, os.path.join(args.download_dir, name))
            except RuntimeError as err:
                problems.append(f"{name}: {err}")
        if not sources[name]:
            problems.append(f"{name}: no JUnit artifact matching '{args.artifact_pattern}'")

    totals, per_source = merge(sources, args.output)
    log("\nResults by build:")
    for source, (tests, failures, errors, skipped, duration) in per_source.items():
        log(f"  {source:<14} tests={tests:<5} failures={failures:<4} errors={errors:<4} "
            f"skipped={skipped:<4} time={fmt_time(duration)}")
    tests, failures, errors, skipped, duration = totals
    log(f"  {'TOTAL':<14} tests={tests:<5} failures={failures:<4} errors={errors:<4} "
        f"skipped={skipped:<4} time={fmt_time(duration)}")
    log(f"Merged report: {args.output}")

    if failures or errors:
        problems.append(f"{failures} failed and {errors} errored test(s)")
    if problems:
        log("\nFan-in failed:")
        for problem in problems:
            log(f"  - {problem}")
        sys.exit(1)
    log("\nAll child builds finished and all tests passed.")


def watch_parent(args):
    """In a child build: cancel the child once its coordinator stops.

    Codemagic doesn't run any step of a build that is canceled or times out, so
    the coordinator can't clean up after itself. Each child checks on its
    coordinator instead and cancels itself when the coordinator is no longer
    running, for example because someone canceled it.

    The first check runs in the foreground so that problems such as a missing
    token show in the build log. Then the watcher moves to the background,
    logs to --log and the step finishes.
    """
    parent = os.environ.get("FAN_OUT_PARENT_BUILD_ID")
    own = os.environ.get("CM_BUILD_ID")
    if not parent or not own:
        log("Not started by a coordinator, nothing to watch.")
        return

    def check():
        """Return True when this build should stop."""
        try:
            status, resp = request("GET", f"/builds/{parent}")
        except Exception as err:  # keep watching through network trouble
            log(f"Checking the coordinator failed ({err})")
            return False
        if status != 200:
            log(f"Checking the coordinator returned HTTP {status}")
            return False
        parent_status = resp["data"]["status"]
        if parent_status not in TERMINAL:
            return False
        log(f"Coordinator {parent} is {parent_status}, canceling this build ({own})")
        if cancel(own):
            return True
        log("Canceling this build failed, retrying")
        return False

    if args.loop:
        while True:
            time.sleep(args.poll)
            if check():
                return
    if check():
        # Wait here for the cancel to stop the build.
        time.sleep(600)
        return
    log(f"Coordinator {parent} is running. Checking every {args.poll}s in the background, log: {args.log}")
    # A new process in its own session keeps running after this step ends.
    with open(args.log, "a") as out:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "watch-parent", "--loop",
                          "--poll", str(args.poll), "--log", args.log],
                         stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="start the child builds")
    p_start.add_argument("--plan", required=True, help="JSON file describing the child builds")
    p_start.add_argument("--split", help="optional JSON file mapping shard index to test files")
    p_start.set_defaults(func=start)

    p_last = sub.add_parser("last-report", help="download the merged report of the last passing run")
    p_last.add_argument("--workflow-id", required=True, help="the coordinator workflow")
    p_last.add_argument("--artifact-pattern", default=r"fan-out-merged\.xml$")
    p_last.add_argument("--fallback-branch", default="main",
                        help="branch to look at when the current branch has no passing run")
    p_last.add_argument("--output", required=True)
    p_last.set_defaults(func=last_report)

    p_wait = sub.add_parser("wait", help="wait for the child builds and merge their results")
    p_wait.add_argument("--local-results", action="append", default=[],
                        help="glob for the coordinator's own JUnit files (repeatable)")
    p_wait.add_argument("--local-name", default="coordinator",
                        help="label for the coordinator's own results in the merged report")
    p_wait.add_argument("--output", required=True, help="path of the merged JUnit file")
    p_wait.add_argument("--artifact-pattern", default=r"\.xml$",
                        help="regex matching the names of the JUnit files in child artifacts")
    p_wait.add_argument("--download-dir", default="fan-out-results")
    p_wait.add_argument("--timeout", type=int, default=int(os.environ.get("FAN_OUT_TIMEOUT", "3600")),
                        help="seconds from start until unfinished children are canceled")
    p_wait.add_argument("--poll", type=int, default=20, help="seconds between status checks")
    p_wait.set_defaults(func=wait)

    p_watch = sub.add_parser("watch-parent", help="in a child build: cancel it when its coordinator stops")
    p_watch.add_argument("--poll", type=int, default=30, help="seconds between status checks")
    p_watch.add_argument("--log", default="/tmp/fan-out-watch.log", help="log file of the background watcher")
    p_watch.add_argument("--loop", action="store_true", help=argparse.SUPPRESS)
    p_watch.set_defaults(func=watch_parent)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

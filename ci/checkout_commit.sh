#!/usr/bin/env bash
# Make this child build test exactly the files its coordinator tested.
#
# Child builds are started by branch name, so a push that lands while the
# coordinator runs would make them test a newer commit. And for a pull request,
# Codemagic tests the pull request merged into its target branch: the
# coordinator's machine makes that merge itself, so the merge commit exists
# only there. The coordinator passes what it tested:
#
#   FAN_OUT_COMMIT  the commit to check out
#   FAN_OUT_MERGE   for pull requests: "<target commit> <source commit>" to merge
#   FAN_OUT_TREE    the tree hash of the coordinator's files, checked at the end
set -euo pipefail

if [ -z "${FAN_OUT_COMMIT:-}" ]; then
  echo "Not started by a coordinator. Testing $(git rev-parse HEAD)."
  exit 0
fi

have_commit() {
  # Fetch a commit by its hash if the clone doesn't have it, for example in a shallow clone.
  git cat-file -e "$1^{commit}" 2>/dev/null || git fetch -q --no-tags --depth=50 origin "$1"
}

if [ -n "${FAN_OUT_MERGE:-}" ]; then
  read -r target source <<<"$FAN_OUT_MERGE"
  echo "Pull request build: merging $source into $target, as the coordinator did."
  have_commit "$target"
  have_commit "$source"
  if ! git merge-base "$target" "$source" >/dev/null; then
    # The two commits' common history isn't in the clone yet.
    git fetch -q --no-tags --unshallow origin "$target" "$source"
  fi
  git checkout -q --detach --force "$target"
  git -c user.name="Codemagic" -c user.email="builder@codemagic.io" merge -q --no-edit "$source"
elif [ "$(git rev-parse HEAD)" != "$FAN_OUT_COMMIT" ]; then
  echo "Branch is at $(git rev-parse HEAD), coordinator is at $FAN_OUT_COMMIT. Checking out $FAN_OUT_COMMIT."
  have_commit "$FAN_OUT_COMMIT"
  git checkout -q --detach --force "$FAN_OUT_COMMIT"
fi

tree=$(git rev-parse "HEAD^{tree}")
if [ -n "${FAN_OUT_TREE:-}" ] && [ "$tree" != "$FAN_OUT_TREE" ]; then
  echo "The files here (tree $tree) differ from the coordinator's (tree $FAN_OUT_TREE). Stopping." >&2
  exit 1
fi
echo "Testing the same files as the coordinator (tree $tree)."

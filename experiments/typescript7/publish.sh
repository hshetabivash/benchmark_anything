#!/usr/bin/env bash
# Push one project's results so far to the results branch (called by ts7bench.py
# --checkpoint-cmd from the GitHub workflow). Several projects push to the same
# branch at once, each to its own folder, so a rejected push just rebases and retries.
set -u
project="$1"; src="$2"; branch="$3"; dest="experiments/typescript7/results/$4/$project"
wt=/tmp/ts7-publish
if [ ! -d "$wt" ]; then
  git fetch -q origin "$branch" && git worktree add -q --detach "$wt" FETCH_HEAD || exit 0
fi
cd "$wt"
mkdir -p "$dest" && cp -r "$src"/. "$dest"/
git add "$dest"
git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -q -m "ts7 $project: $(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['status'])" "$dest/run.json" 2>/dev/null || echo update)" || exit 0
for attempt in 1 2 3 4 5 6; do
  git push -q origin "HEAD:refs/heads/$branch" && exit 0
  sleep $((attempt * 3 + RANDOM % 5))
  git fetch -q origin "$branch" && git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" rebase -q FETCH_HEAD
done
echo "could not push results for $project" >&2

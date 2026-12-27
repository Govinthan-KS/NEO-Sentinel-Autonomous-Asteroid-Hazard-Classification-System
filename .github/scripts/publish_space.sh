#!/usr/bin/env bash
set -euo pipefail
test -n "$HF_TOKEN"
askpass=$(mktemp)
trap 'rm -f "$askpass"' EXIT
cat > "$askpass" <<'EOF'
#!/bin/sh
case "$1" in
    Username*) printf '%s\n' hf_user ;;
    *) printf '%s\n' "$HF_TOKEN" ;;
esac
EOF
chmod 700 "$askpass"
export GIT_ASKPASS="$askpass" GIT_TERMINAL_PROMPT=0
remote="https://huggingface.co/spaces/$HF_SPACE_ID"
git -c fetch.negotiationAlgorithm=noop fetch --no-tags "$remote" refs/heads/main
previous=$(git rev-parse FETCH_HEAD)
git add -- docker/release.json
tree=$(git write-tree)
release=$(git -c user.name=NEO-Sentinel -c user.email=actions@github.com \
    commit-tree "$tree" -p "$previous" -m "Release tested source $GITHUB_SHA")
git diff --exit-code "$GITHUB_SHA" "$release" -- . ':(exclude)docker/release.json'
git push "$remote" "$release:refs/heads/main"
printf 'Space release %s replaces %s (source %s).\n' "$release" "$previous" "$GITHUB_SHA" >> "$GITHUB_STEP_SUMMARY"

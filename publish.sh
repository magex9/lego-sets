#!/usr/bin/env bash
# Publish dist/ to the gh-pages branch (served by GitHub Pages).
# The branch is replaced each time (one commit), so old step images don't pile up in git history.
#   ./build.sh && ./publish.sh
set -euo pipefail
cd "$(dirname "$0")"
[ -f dist/index.html ] || { echo "dist/ is empty: run ./build.sh first" >&2; exit 1; }
remote=$(git remote get-url origin)
site=$(gh repo view --json owner,name -q '"https://" + .owner.login + ".github.io/" + .name + "/"' 2>/dev/null || true)

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# the site only needs data.js; the parser's full <set>.json files are left out
rsync -a --exclude 'sets/*/[0-9]*.json' --exclude '.DS_Store' dist/ "$tmp/"

cd "$tmp"
git init -q -b gh-pages
git add -A
git -c core.quotepath=off commit -q -m "Publish site $(date -u +%Y-%m-%dT%H:%MZ)"
git -c http.postBuffer=524288000 push -f "$remote" gh-pages
echo "published${site:+: $site}"

#!/usr/bin/env bash
# Download any missing PDFs, rebuild dist/ and deploy it to Firebase Hosting (https://mx-legoset.web.app).
# Extra arguments go to the build (e.g. ./deploy.sh --force).
set -euo pipefail
cd "$(dirname "$0")"
python3 download.py
./build.sh "$@"
firebase deploy --only hosting --project mx-legoset

#!/bin/sh
# What the test suite needs on top of Python: the packages the tests import, Playwright, and its
# Chromium with the system packages Chromium wants. One list, for the image CI runs the tests in
# (deploy/test.Dockerfile) and the image a bot runs in (deploy/harness.Dockerfile, #1067), so the
# two cannot come to install different things.
#
#   sh test-deps.sh <path to requirements.txt> [playwright install options]      as root, in an image build
#
# The bot image passes --only-shell: the tests run the browser headless, and the headless shell
# alone is about 400 MB smaller than with the full browser beside it.
#
# The browser goes where PLAYWRIGHT_BROWSERS_PATH says, when the image sets it.
set -eu
req=$1; shift
pip install --no-cache-dir -r "$req" httpx playwright
python3 -m playwright install --with-deps "$@" chromium
rm -rf /var/lib/apt/lists/*

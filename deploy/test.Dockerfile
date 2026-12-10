# The image the test workflow runs in (#416): everything .forgejo/workflows/tests.yml would
# otherwise install on every run. Built and pushed by .forgejo/workflows/test-image.yml when
# requirements.txt or this file changes; tests.yml still installs what is missing, so a stale
# image costs time, not failures.
FROM python:3.12-bookworm

# bin/bot formats `bot ps` with `column` (bsdextrautils), which the Python image lacks; the page-script tests run under node.
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends bsdextrautils nodejs \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-test.txt deploy/test-deps.sh /tmp/
RUN sh /tmp/test-deps.sh /tmp && touch /etc/bot_board-tests

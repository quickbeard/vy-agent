#!/bin/sh
# The platforms job: the tests that must pass natively on each developer platform, Linux,
# macOS and Windows (spec 002, FR-021 and SC-009). They are the tests of a dead idle
# connection: after the network drops one without a word, the next call to that host fails or
# recovers inside its time limit. The trials among them wait out the real limits. The CI
# workflow calls this script on each platform after installing from uv.lock.
set -eu
cd "$(dirname "$0")/../.."

uv run pytest tests/outbound/test_dead_connection.py -m "trials or not trials"

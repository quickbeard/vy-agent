#!/bin/sh
# The ruff job: lint and formatting of the Python code. Both commands report and change
# nothing; the commit hook is where files get fixed. The CI workflow calls
# it after installing from uv.lock.
set -eu
cd "$(dirname "$0")/../.."

# In an Actions run, a finding is written as an annotation on the line it is about.
uv run ruff check ${GITHUB_ACTIONS:+--output-format=github} .
uv run ruff format --check .

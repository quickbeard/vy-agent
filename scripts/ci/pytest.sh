#!/bin/sh
# The pytest job: the test suite. The CI workflow calls it after installing
# from uv.lock.
set -eu
cd "$(dirname "$0")/../.."

# --cov: with coverage, held to fail_under in pyproject.toml.
uv run pytest --cov

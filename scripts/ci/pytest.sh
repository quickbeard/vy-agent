#!/bin/sh
# The pytest job: the test suite. Called by the pytest job of
# .github/workflows/unit-tests.yml, after it has installed from uv.lock.
set -eu
cd "$(dirname "$0")/../.."

# --cov: with coverage, held to fail_under in pyproject.toml.
uv run pytest --cov

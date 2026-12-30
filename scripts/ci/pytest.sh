#!/bin/sh
# The pytest job: the test suite. The CI workflow calls it after installing
# from uv.lock.
set -eu
cd "$(dirname "$0")/../.."

# --cov: with coverage, held to fail_under in pyproject.toml. With no -m, the repeated
# trials of the success criteria (the `trials` marker) run too; the commit hook leaves
# them out.
uv run pytest --cov

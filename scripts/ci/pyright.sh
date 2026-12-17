#!/bin/sh
# The pyright job: the types of the code and of the tests, with the settings of
# pyproject.toml. The commit hook runs the same command. The CI workflow calls
# it after installing from uv.lock.
set -eu
cd "$(dirname "$0")/../.."

# Over src/ and tests/, as pyproject.toml has it.
uv run pyright

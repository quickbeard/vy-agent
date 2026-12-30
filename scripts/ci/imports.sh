#!/bin/sh
# The imports job: the core's boundary. vy_agent.core may import no channel SDK, transport
# or vendor client, directly or through another module of Vy (constitution principle III).
# The contract is under [tool.importlinter] in pyproject.toml, and the commit hook runs the
# same command. The CI workflow calls it after installing from uv.lock.
set -eu
cd "$(dirname "$0")/../.."

uv run lint-imports

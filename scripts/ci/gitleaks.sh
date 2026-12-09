#!/bin/sh
# The gitleaks job: secrets in any commit. The rules are in .gitleaks.toml. Called by the
# gitleaks job of .github/workflows/secrets.yml, which downloads gitleaks, puts it on the
# path and checks out every commit, not only the last.
set -eu
cd "$(dirname "$0")/../.."

# --redact: a finding is reported without the value, which a log would keep.
gitleaks git --redact --no-banner .

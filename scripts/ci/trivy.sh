#!/bin/sh
# The trivy job: known vulnerabilities in what uv.lock installs, and mistakes in the
# Dockerfile and Kubernetes manifests once they exist. Secrets are gitleaks' job. Called by
# the trivy job of .github/workflows/scan.yml, which downloads Trivy and puts it on the path.
set -eu
cd "$(dirname "$0")/../.."

# --skip-dirs .venv: the virtual environment holds the installed copies of what uv.lock
# already lists, so scanning it would report each package twice.
trivy fs --scanners vuln,misconfig --severity HIGH,CRITICAL --exit-code 1 --skip-dirs .venv .

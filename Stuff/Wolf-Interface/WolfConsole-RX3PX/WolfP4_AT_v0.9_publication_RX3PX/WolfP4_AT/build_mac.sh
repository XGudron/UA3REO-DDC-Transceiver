#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Override FQBN with your already working board options if needed.
arduino-cli compile --fqbn "${FQBN:-esp32:esp32:esp32p4}" --output-dir build WolfP4_AT

#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
for name in protocol_test bridge_mock_test recovery_test transfer_recovery_test hosted_fault_test no_probe_test reset_trace_test warm_reset_test http_socket_recovery_test; do
  "${CXX:-c++}" -std=c++17 -DWOLF_HOST_TEST -Itests/mock "tests/$name.cpp" -o "$T/$name"
  "$T/$name"
done

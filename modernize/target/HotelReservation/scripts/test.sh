#!/usr/bin/env bash
# Runs unit, integration and coverage tests for the HotelReservation solution.
# Usage: ./scripts/test.sh [configuration]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SOLUTION="${REPO_ROOT}/HotelReservation.sln"
CONFIGURATION="${1:-Release}"
RESULTS_DIR="${REPO_ROOT}/TestResults"

if ! command -v dotnet >/dev/null 2>&1; then
  echo "ERROR: .NET SDK 9.0 is required but 'dotnet' was not found on PATH." >&2
  exit 1
fi

mkdir -p "${RESULTS_DIR}"

echo "Running unit tests (Domain, Application, Infrastructure, API)..."
dotnet test "${SOLUTION}" \
  --configuration "${CONFIGURATION}" \
  --logger "trx;LogFileName=unit-tests.trx" \
  --results-directory "${RESULTS_DIR}" \
  --collect:"XPlat Code Coverage" \
  --filter "FullyQualifiedName!~HotelReservation.IntegrationTests"

echo "Running integration tests (requires SQL Server 2019+ reachable via HOTEL_DB or DefaultConnection)..."
dotnet test "${REPO_ROOT}/tests/HotelReservation.IntegrationTests/HotelReservation.IntegrationTests.csproj" \
  --configuration "${CONFIGURATION}" \
  --logger "trx;LogFileName=integration-tests.trx" \
  --results-directory "${RESULTS_DIR}" \
  --collect:"XPlat Code Coverage"

echo "All tests completed. Results are in ${RESULTS_DIR}."

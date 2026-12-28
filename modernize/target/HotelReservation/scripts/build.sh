#!/usr/bin/env bash
# Build the HotelReservation solution in Release configuration.
# Usage: ./scripts/build.sh [configuration]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SOLUTION="${REPO_ROOT}/HotelReservation.sln"
CONFIGURATION="${1:-Release}"

if ! command -v dotnet >/dev/null 2>&1; then
  echo "ERROR: .NET SDK 9.0 is required but 'dotnet' was not found on PATH." >&2
  exit 1
fi

echo "Using .NET SDK: $(dotnet --version)"
echo "Restoring NuGet packages..."
dotnet restore "${SOLUTION}"

echo "Building solution (${CONFIGURATION})..."
dotnet build "${SOLUTION}" \
  --configuration "${CONFIGURATION}" \
  --no-restore \
  -p:ContinuousIntegrationBuild=true

echo "Build completed successfully."

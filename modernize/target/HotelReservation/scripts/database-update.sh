#!/usr/bin/env bash
# Applies EF Core migrations (write side) and then the Dapper stored procedures (read side).
# Usage: HOTEL_DB="<connection string>" ./scripts/database-update.sh
# The connection string must come from the environment; it is never stored in this script.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
INFRA_PROJECT="${REPO_ROOT}/src/HotelReservation.Infrastructure/HotelReservation.Infrastructure.csproj"
API_PROJECT="${REPO_ROOT}/src/HotelReservation.API/HotelReservation.API.csproj"
SQL_SCRIPT="${SCRIPT_DIR}/sql/apply-stored-procedures.sql"

if [[ -z "${HOTEL_DB:-}" ]]; then
  echo "ERROR: HOTEL_DB environment variable is not set." >&2
  exit 1
fi

if ! command -v dotnet >/dev/null 2>&1; then
  echo "ERROR: .NET SDK 9.0 is required but 'dotnet' was not found on PATH." >&2
  exit 1
fi

echo "Restoring local dotnet tools (dotnet-ef 9.0.5)..."
dotnet tool restore --tool-manifest "${REPO_ROOT}/.config/dotnet-tools.json"

echo "Applying EF Core migrations..."
export ConnectionStrings__DefaultConnection="${HOTEL_DB}"
dotnet tool run dotnet-ef database update \
  --project "${INFRA_PROJECT}" \
  --startup-project "${API_PROJECT}" \
  --configuration Release

if [[ -f "${SQL_SCRIPT}" ]]; then
  if command -v sqlcmd >/dev/null 2>&1; then
    : "${HOTEL_SQL_SERVER:?HOTEL_SQL_SERVER must be set to the SQL Server host, e.g. localhost,1433}"
    echo "Applying Dapper stored procedures..."
    sqlcmd -b -i "${SQL_SCRIPT}" -S "${HOTEL_SQL_SERVER}" -E
  else
    echo "WARNING: sqlcmd not found; skipping ${SQL_SCRIPT}." >&2
  fi
else
  echo "INFO: No stored procedure script at ${SQL_SCRIPT}; skipping."
fi

echo "Database update completed."

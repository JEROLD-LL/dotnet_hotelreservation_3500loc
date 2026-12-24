#!/bin/sh
set -e
cd "$(dirname "$0")"

echo "Hotel Reservation System | .NET Framework 4.8"
echo

if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  echo "Starting SQL Server in Docker..."
  docker compose up -d --wait
  echo "SQL Server is listening on localhost:1433 (sa / Hotel_Res_48!)."
  echo
  echo ".NET Framework 4.8 cannot run in a Linux container."
  echo "On Windows, run start.bat to build the site and open IIS Express on http://localhost:8080"
  echo "That script will reuse this SQL Server container."
  exit 0
fi

echo "Docker is not running."
echo "This stack is Windows-only for the web site (IIS Express / LocalDB)."
echo "On Windows: start Docker Desktop, then run start.bat."
exit 1

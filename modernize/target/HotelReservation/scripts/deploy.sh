#!/usr/bin/env bash
# Deploys the HotelReservation API as a container.
# Usage: ./scripts/deploy.sh [image-tag]
# Required environment variables (never stored in this repository):
#   MSSQL_SA_PASSWORD  SQL Server SA password (only when using the bundled SQL Server container)
#   Jwt__SigningKey    JWT signing key for the target environment
#   HOTEL_DB           Optional. Connection string override for an external SQL Server 2019+
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
IMAGE_TAG="${1:-hotelreservation-api:latest}"
COMPOSE_FILE="${REPO_ROOT}/docker/docker-compose.yml"

for required in docker; do
  if ! command -v "${required}" >/dev/null 2>&1; then
    echo "ERROR: '${required}' is required but was not found on PATH." >&2
    exit 1
  fi
done

if [[ -z "${Jwt__SigningKey:-}" ]]; then
  echo "ERROR: Jwt__SigningKey must be provided through the environment." >&2
  exit 1
fi

echo "Building container image ${IMAGE_TAG}..."
docker build \
  --file "${REPO_ROOT}/docker/Dockerfile" \
  --tag "${IMAGE_TAG}" \
  "${REPO_ROOT}"

echo "Starting services with docker compose..."
docker compose -f "${COMPOSE_FILE}" up -d --build

echo "Deployment completed. API is available on the port configured in docker-compose.yml."

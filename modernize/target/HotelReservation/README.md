# HotelReservation

Clean Architecture migration of the legacy .NET Framework 4.8 ASP.NET MVC + Entity Framework 6 hotel reservation monolith to **.NET 9 ASP.NET Core Web API**.

This repository currently contains project initialization only: solution, project files, package management, configuration, scripts and container files. Application source code is added in later phases.

## Solution layout

```
HotelReservation/
├── src/
│   ├── HotelReservation.API             Presentation layer (ASP.NET Core Web API, JWT, Swagger)
│   ├── HotelReservation.Application     Use cases, contracts, DTOs, validation rules
│   ├── HotelReservation.Domain          Entities, enums, value objects (no package dependencies)
│   └── HotelReservation.Infrastructure  EF Core 9.0.5 writes, Dapper 2.1.66 reads, SQL Server, PDF
├── tests/
│   ├── HotelReservation.API.Tests
│   ├── HotelReservation.Application.Tests
│   ├── HotelReservation.Domain.Tests
│   ├── HotelReservation.Infrastructure.Tests
│   └── HotelReservation.IntegrationTests
├── scripts/                 build, test, database-update, deploy
├── docker/                  Dockerfile, docker-compose.yml, .dockerignore
├── .config/dotnet-tools.json
├── Directory.Build.props    Shared MSBuild settings (net9.0, nullable, analyzers)
├── Directory.Packages.props Central NuGet package version management
└── HotelReservation.sln
```

Dependency direction: `API → Application, Infrastructure`; `Infrastructure → Application, Domain`; `Application → Domain`. The Domain layer has no package dependencies.

## Technology versions

| Component | Version |
|---|---|
| .NET SDK / runtime | 9.0 (`net9.0`) |
| Entity Framework Core (SQL Server, Design) | 9.0.5 |
| Dapper | 2.1.66 |
| System.Data.SqlClient | 4.9.0 |
| Microsoft.AspNetCore.Authentication.JwtBearer | 9.0.5 |
| Microsoft.AspNetCore.OpenApi | 9.0.4 |
| Swashbuckle.AspNetCore (Swagger) | 6.5.0 |
| FluentValidation | 11.11.0 |
| QuestPDF | 2024.12.3 |
| xUnit / Microsoft.NET.Test.Sdk | 2.9.2 / 17.12.0 |
| Database | Microsoft SQL Server 2019+ (2022 image provided) |

## Prerequisites

- .NET SDK 9.0 or later (`dotnet --version`)
- Microsoft SQL Server 2019+ (local instance, or the Docker compose stack)
- Docker Desktop or Docker Engine with Compose v2 (optional, for containers)
- `sqlcmd` (optional, used only to apply stored procedure scripts)

## Configuration

Settings live in `src/HotelReservation.API/appsettings*.json`. **No secrets are committed.** Provide them through environment variables (ASP.NET Core double-underscore notation) or .NET user secrets.

| Setting | Environment variable | Notes |
|---|---|---|
| Connection string | `ConnectionStrings__DefaultConnection` or `HOTEL_DB` | SQL Server 2019+ connection string |
| JWT signing key | `Jwt__SigningKey` | Required. Use at least 32 characters, random per environment |
| JWT issuer / audience | `Jwt__Issuer`, `Jwt__Audience` | Defaults in `appsettings.json` |
| Business time zone | `BusinessTimeZone__Id` | Default `Asia/Kolkata` (legacy `India Standard Time`) |
| CORS origins | `Cors__AllowedOrigins__0` ... | Empty by default |

Set the signing key with user secrets for local development:

```bash
cd src/HotelReservation.API
dotnet user-secrets set "Jwt:SigningKey" "<your-random-32+-character-key>"
dotnet user-secrets set "ConnectionStrings:DefaultConnection" "<your-sql-server-connection-string>"
```

To create a local environment file for Docker, copy `.env.example` (if provided) to `.env`. The `.env` file is git-ignored.

## Build

```bash
# Linux / macOS
./scripts/build.sh            # Release build

# Or with the dotnet CLI directly
dotnet restore HotelReservation.sln
dotnet build HotelReservation.sln -c Release
```

## Database

```bash
# Apply EF Core migrations and stored procedures
export HOTEL_DB="Server=localhost,1433;Database=HotelReservation;User Id=sa;Password=<password>;TrustServerCertificate=True"
export HOTEL_SQL_SERVER="localhost,1433"
./scripts/database-update.sh
```

EF Core tools are pinned in `.config/dotnet-tools.json` (dotnet-ef 9.0.5). Run `dotnet tool restore` once after cloning.

## Run

```bash
cd src/HotelReservation.API
dotnet run --launch-profile http
```

- Swagger UI: `http://localhost:5080/swagger`
- Launch profiles are in `src/HotelReservation.API/Properties/launchSettings.json`.

## Test

```bash
./scripts/test.sh             # Unit, integration and coverage tests
# or
dotnet test HotelReservation.sln -c Release
```

Integration tests need a reachable SQL Server 2019+ instance.

## Docker

```bash
export MSSQL_SA_PASSWORD="<strong-password>"
export Jwt__SigningKey="<random-32+-character-key>"

cd docker
docker compose up -d --build
```

The compose stack starts SQL Server 2022 and the API on `http://localhost:8080`.

Docker picks up `.dockerignore` from the build context root. Because the build context is the solution root, copy `docker/.dockerignore` to `.dockerignore` at the root, or use a BuildKit `docker/Dockerfile.dockerignore` file, before building.

## Deployment

```bash
./scripts/deploy.sh [image-tag]
```

Requires `Jwt__SigningKey` in the environment. Connection and SA password settings are also read from the environment.

## Git and code style

- Line endings are normalized to LF (`.gitattributes`). Shell scripts must stay LF.
- Code style rules are in `.editorconfig`.
- `bin/`, `obj/`, `artifacts/`, `TestResults/`, `.env*` and `secrets/` are ignored (`.gitignore`).

## Migration guidance

- Legacy configuration mapping: `web.config` `hotel.business-timezone` → `BusinessTimeZone:Id`; `HotelDbContext` connection → `ConnectionStrings:DefaultConnection`; `hotel.auth.enabled` → JWT authentication (session state is removed).
- Legacy `packages.config` dependencies are replaced by the central package list in `Directory.Packages.props`.
- Application code (controllers, services, repositories, entities) is not part of this initialization and will be added in later phases.

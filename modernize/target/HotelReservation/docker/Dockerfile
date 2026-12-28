# syntax=docker/dockerfile:1
# Multi-stage build for the HotelReservation ASP.NET Core Web API (.NET 9).
# Build context must be the solution root (see docker/docker-compose.yml).

ARG DOTNET_SDK_IMAGE=mcr.microsoft.com/dotnet/sdk:9.0
ARG DOTNET_ASPNET_IMAGE=mcr.microsoft.com/dotnet/aspnet:9.0

# ---------- Build stage ----------
FROM ${DOTNET_SDK_IMAGE} AS build
WORKDIR /src

# Copy solution-level and central package files first to maximise layer caching
COPY HotelReservation.sln ./
COPY Directory.Build.props Directory.Packages.props ./
COPY src/HotelReservation.Domain/HotelReservation.Domain.csproj src/HotelReservation.Domain/
COPY src/HotelReservation.Application/HotelReservation.Application.csproj src/HotelReservation.Application/
COPY src/HotelReservation.Infrastructure/HotelReservation.Infrastructure.csproj src/HotelReservation.Infrastructure/
COPY src/HotelReservation.API/HotelReservation.API.csproj src/HotelReservation.API/

RUN dotnet restore src/HotelReservation.API/HotelReservation.API.csproj

# Copy the remaining source for the API dependency graph
COPY src/ src/

RUN dotnet publish src/HotelReservation.API/HotelReservation.API.csproj \
    --configuration Release \
    --no-restore \
    --output /app/publish \
    -p:UseAppHost=false \
    -p:ContinuousIntegrationBuild=true

# ---------- Runtime stage ----------
FROM ${DOTNET_ASPNET_IMAGE} AS final
WORKDIR /app

ENV ASPNETCORE_URLS=http://+:8080 \
    ASPNETCORE_ENVIRONMENT=Production \
    DOTNET_RUNNING_IN_CONTAINER=true \
    DOTNET_EnableDiagnostics=0

EXPOSE 8080

# Run as the non-root user provided by the official ASP.NET 9 image
USER app

COPY --from=build --chown=app:app /app/publish .

ENTRYPOINT ["dotnet", "HotelReservation.API.dll"]

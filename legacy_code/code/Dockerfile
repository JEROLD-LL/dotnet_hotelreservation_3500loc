# escape=`
# Windows container image for the ASP.NET MVC 5 site (IIS + .NET Framework 4.8).
# Build and run only with Docker Desktop in Windows container mode.
# Official SQL Server images are Linux-only, so point HOTEL_DB at a reachable SQL Server
# (for example SQL Express on the host via host.docker.internal,1433).

FROM mcr.microsoft.com/dotnet/framework/sdk:4.8 AS build
WORKDIR C:\src
COPY nuget.config .
COPY HotelReservation.sln .
COPY HotelReservation\packages.config HotelReservation\
COPY HotelReservation.Tests\packages.config HotelReservation.Tests\
COPY HotelReservation\HotelReservation.csproj HotelReservation\
COPY HotelReservation.Tests\HotelReservation.Tests.csproj HotelReservation.Tests\
RUN nuget restore HotelReservation.sln -NonInteractive
COPY . .
RUN msbuild HotelReservation\HotelReservation.csproj /p:Configuration=Release /v:minimal

FROM mcr.microsoft.com/dotnet/framework/aspnet:4.8
WORKDIR /inetpub/wwwroot
COPY --from=build C:\src\HotelReservation\ .
RUN powershell -NoProfile -Command "if (Test-Path obj) { Remove-Item -Recurse -Force obj }"
EXPOSE 80

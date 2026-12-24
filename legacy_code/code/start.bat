@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo.
echo Hotel Reservation System  ^|  .NET Framework 4.8 / ASP.NET MVC 5
echo.

if not exist ".tools" mkdir ".tools"
if not exist ".tools\nuget.exe" (
  echo Downloading nuget.exe...
  powershell -NoProfile -Command "Invoke-WebRequest -Uri https://dist.nuget.org/win-x86-commandline/latest/nuget.exe -OutFile '%~dp0.tools\nuget.exe'"
  if errorlevel 1 exit /b 1
)

echo [1/4] Restoring NuGet packages...
".tools\nuget.exe" restore HotelReservation.sln -NonInteractive
if errorlevel 1 exit /b 1

set "MSBUILD="
if exist "%ProgramFiles%\dotnet\dotnet.exe" (
  echo [2/4] Building with dotnet SDK...
  "%ProgramFiles%\dotnet\dotnet.exe" build HotelReservation.sln -c Debug --no-restore
  if errorlevel 1 exit /b 1
) else (
  if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\2019\BuildTools\MSBuild\Current\Bin\MSBuild.exe" set "MSBUILD=%ProgramFiles(x86)%\Microsoft Visual Studio\2019\BuildTools\MSBuild\Current\Bin\MSBuild.exe"
  if exist "%ProgramFiles%\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe" set "MSBUILD=%ProgramFiles%\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe"
  if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\2019\Community\MSBuild\Current\Bin\MSBuild.exe" set "MSBUILD=%ProgramFiles(x86)%\Microsoft Visual Studio\2019\Community\MSBuild\Current\Bin\MSBuild.exe"
  if not defined MSBUILD if exist "%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\MSBuild.exe" set "MSBUILD=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\MSBuild.exe"
  if not defined MSBUILD (
    echo ERROR: MSBuild was not found.
    exit /b 1
  )
  echo [2/4] Building with MSBuild...
  "%MSBUILD%" HotelReservation.sln /p:Configuration=Debug /v:minimal
  if errorlevel 1 exit /b 1
)

set "HOTEL_DB="
echo [3/4] Starting the database...
where docker >nul 2>&1
if errorlevel 1 goto try_localdb
docker info >nul 2>&1
if errorlevel 1 (
  echo     Docker Desktop is installed but the engine is not running. Trying LocalDB...
  goto try_localdb
)
echo     Docker engine is up. Starting SQL Server container...
docker compose up -d --wait
if errorlevel 1 (
  echo     Docker SQL Server did not become healthy. Trying LocalDB...
  goto try_localdb
)
set "HOTEL_DB=Server=127.0.0.1,1433;Database=HotelReservation;User Id=sa;Password=Hotel_Res_48!;MultipleActiveResultSets=True;Encrypt=False"
echo     SQL Server is ready on localhost,1433
goto launch

:try_localdb
echo     Docker SQL is not available. Trying LocalDB...
sqllocaldb start MSSQLLocalDB >nul 2>&1
set "SQLCMD="
for %%P in (
  "%ProgramFiles%\Microsoft SQL Server\Client SDK\ODBC\170\Tools\Binn\SQLCMD.EXE"
  "%ProgramFiles%\Microsoft SQL Server\Client SDK\ODBC\130\Tools\Binn\SQLCMD.EXE"
  "%ProgramFiles(x86)%\Microsoft SQL Server\150\Tools\Binn\SQLCMD.EXE"
) do if exist %%~P set "SQLCMD=%%~P"
if defined SQLCMD (
  "%SQLCMD%" -S "(localdb)\MSSQLLocalDB" -Q "IF DB_ID('HotelReservation') IS NULL CREATE DATABASE [HotelReservation];"
  "%SQLCMD%" -S "(localdb)\MSSQLLocalDB" -d HotelReservation -i "HotelReservation\Sql\schema.sql"
  "%SQLCMD%" -S "(localdb)\MSSQLLocalDB" -d HotelReservation -i "HotelReservation\Sql\seed.sql"
  echo     LocalDB HotelReservation is ready.
) else (
  echo     sqlcmd not found; the app will create and seed the database on first start if SQL is reachable.
)

:launch
set "IIS="
if exist "%ProgramFiles%\IIS Express\iisexpress.exe" set "IIS=%ProgramFiles%\IIS Express\iisexpress.exe"
if not defined IIS if exist "%ProgramFiles(x86)%\IIS Express\iisexpress.exe" set "IIS=%ProgramFiles(x86)%\IIS Express\iisexpress.exe"
if not defined IIS (
  echo ERROR: IIS Express was not found. Install IIS Express, then run start.bat again.
  echo SQL Server may already be running in Docker. The site still needs IIS Express on Windows
  echo because .NET Framework 4.8 cannot host in a Linux container.
  echo To run IIS in Docker, switch Docker Desktop to Windows containers and use docker-compose.windows.yml.
  exit /b 1
)

echo [4/4] Launching IIS Express on http://localhost:8080
echo     Leave this window open. Press Ctrl+C to stop.
echo     Demo staff: admin/admin123  manager/manager123  user/user123
echo.
"%IIS%" /path:"%~dp0HotelReservation" /port:8080 /clr:v4.0
endlocal

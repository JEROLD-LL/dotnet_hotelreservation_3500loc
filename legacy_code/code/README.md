# Hotel Reservation System — runner (.NET Framework 4.8)

Monolithic ASP.NET MVC 5 app. Canonical services live in one IIS / IIS Express process and one SQL Server database.

## Start (Docker + IIS Express)

.NET Framework 4.8 cannot run in a Linux container. Docker Desktop’s default Linux engine therefore runs **SQL Server**; `start.bat` runs the **website** on IIS Express and points it at that container. No `Web.config` edit is required.

1. Start **Docker Desktop** (Linux containers — the default).
2. Open `C:\Users\vempa\hotel-reservation-system\dotnet`
3. Double-click `start.bat` and **leave the window open**.
4. Open http://localhost:8080 — you should see the **login** page.

`start.bat` restores NuGet, builds the site, runs `docker compose up -d --wait`, then launches IIS Express on port 8080. Schema and seed run on first app start.

To start only the database:

```
docker compose up -d --wait
```

SQL Server: `localhost,1433` / `sa` / `Hotel_Res_48!` / database `HotelReservation`.

If Docker is not running, `start.bat` falls back to SQL Server LocalDB.

Press `Ctrl+C` in the start window to stop IIS Express. `docker compose down` stops SQL Server (add `-v` to drop the volume).

### Windows containers (IIS in Docker)

Official SQL Server images are Linux-only. Docker Desktop cannot mix Linux and Windows containers in one engine.

1. Run SQL Server somehow on port 1433 (SQL Express on the host, or the Linux compose file while still in Linux-engine mode).
2. Switch Docker Desktop to **Windows containers**.
3. From `dotnet/`: `docker compose -f docker-compose.windows.yml up --build`
4. Open http://localhost:8080

The Windows image sets `HOTEL_DB` to `host.docker.internal,1433`.

Staff UI architecture and diagrams: [`docs/frontend/README.md`](../docs/frontend/README.md).

Demo staff logins:

| username | password | home |
|----------|----------|------|
| admin | admin123 | Rooms + Users |
| manager | manager123 | RoomType, RatePlan, SeasonalRate |
| user | user123 | Front desk (guests, bookings, invoices) |

Seed data: guests Ada / Grace / Alan, rooms 101–104 / 201–202 / 301, rate plans, seasonal windows.

## Verification checklist

- [ ] LocalDB (or Docker SQL Server) is up; app reachable on port 8080
- [ ] Login as admin / manager / user opens three different homes
- [ ] USER cannot open `/admin/rooms`; MANAGER cannot open `/reservations`
- [ ] Seed RoomType / Room / Guest rows visible under the matching role screens
- [ ] Availability search returns 101 and 102 (AVAILABLE) and 103 (OCCUPIED) for a future non-overlapping range; 104 (MAINTENANCE) is absent
- [ ] createReservation → PENDING → confirm → check-in (on or after check_in_date) → check-out creates one Invoice
- [ ] Invoice PDF (FR-015) downloads and does not create a second invoice
- [ ] recordPayment with amount greater than remaining is rejected and no Payment row appears
- [ ] Overlapping stay on the same room_id is rejected
- [ ] confirm from CHECKED_IN (or check-in from PENDING) shows InvalidStateException

## Tests

From `dotnet/` after a restore + build:

```
packages\NUnit.ConsoleRunner.3.16.3\tools\nunit3-console.exe HotelReservation.Tests\bin\Debug\HotelReservation.Tests.dll
```

If the `dotnet` SDK is installed, `dotnet test` also works. Workflow tests use SQL Server LocalDB catalog `HotelReservation_Test` (or `HOTEL_DB` if that environment variable is set). Role-gate and validator tests do not need a database.

Coverage: overlap, occupied-but-future bookable, maintenance rejection, illegal transitions, checkout invoice uniqueness, payment remaining / overpay, pricing tax, login hashes, and role gates (`LoginInterceptorTest`, `AuthMvcTest`).

## Layout

`HotelReservation/` — entities, repositories, booking service classes plus `AuthService`, MVC controllers, Razor views, iTextSharp folio helper.

## Line count (first-party)

Counted `.cs` / `.cshtml` / `.sql` / `.css` / `.js` under `dotnet/`, excluding `packages/`, `bin/`, `obj/`, `.tools/`.

| Area | Lines |
|------|------:|
| `HotelReservation/` (app) | 5902 |
| `HotelReservation.Tests/` | 616 |
| **Total** | **6518** |
| `.cs` | 4393 |
| `.cshtml` | 1231 |
| `.css` | 552 |
| `.sql` | 219 |
| `.js` | 123 |

C# 5 + Razor + EF6 attributes is more verbose than the Java 8 reference; CSS/JS are kept in lockstep with `docs/frontend`. The extra lines are real screens, SQL CHECKs, and tests — not padding.

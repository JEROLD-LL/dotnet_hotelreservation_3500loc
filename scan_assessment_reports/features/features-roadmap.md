# Product Roadmap

> **Auto-generated** — do not edit the endpoint lines by hand.
> Re-run `features` to refresh this file.
> Tick a checkbox once the corresponding API endpoint is implemented.

1. [ ] **Platform** — Verifies authentication and role-based access control for demo users, checking that valid credentials produce the correct role, invalid credentials are rejected, and cross-role URL prefixes are forbidden. `XL`
   - [ ] GET '/api/roomtype' (HotelReservation.Data.HotelDbContext.OnModelCreating.1.DbModelBuilder)
   - [ ] `HotelReservation.Web.LoginGateFilter.OnActionExecuting.1.ActionExecutingContext`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Web.CurrentUserFilter.OnActionExecuting.1.ActionExecutingContext`
     *(no data operation found in the MCM for this method)*

2. [ ] **Staff Authentication** — Provides the web endpoints for the user login and logout flow: it renders the login form, authenticates submitted credentials, and manages the user's session state. `XS` *(depends on F01-platform)*
   - [ ] `HotelReservation.Controllers.LoginController.LoginForm.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.LoginController.Logout.0`
     *(no data operation found in the MCM for this method)*
   *(uses `HotelReservation.Controllers.HotelApiController.Create.0` from F03-admin-controller: HotelReservation.Controllers.LoginController.Login.0)*

3. [ ] **Reservations, Billing and Master Data** — Provides admin screens and form-handling endpoints for maintaining hotel master data: room types, rooms, rate plans, and seasonal rates. `XL` *(depends on F01-platform, F02-authentication)*
   - [ ] GET '/api/reservation' (HotelReservation.Controllers.AdminController.SaveSeasonal.0, HotelReservation.Controllers.AdminController.SaveRoom.0, HotelReservation.Controllers.AdminController.SaveGuest.0, HotelReservation.Controllers.AdminController.SaveRatePlan.0, HotelReservation.Controllers.AdminController.SaveRoomType.0, HotelReservation.Controllers.FrontDeskController.Pay.1.long, HotelReservation.Controllers.FrontDeskController.ShowInvoice.1.long, HotelReservation.Controllers.FrontDeskController.ShowReservation.1.long, HotelReservation.Controllers.FrontDeskController.PrintInvoice.1.long, HotelReservation.Controllers.FrontDeskController.Confirm.1.long, HotelReservation.Controllers.FrontDeskController.Cancel.1.long, HotelReservation.Controllers.FrontDeskController.Pdf.1.long, HotelReservation.Controllers.HotelApiController.Cancel.1.long, HotelReservation.Controllers.HotelApiController.Availability.0, HotelReservation.Controllers.HotelApiController.Confirm.1.long, HotelReservation.Controllers.HotelApiController.Pay.1.long, HotelReservation.Controllers.UserAdminController.Save.0)
   - [ ] `HotelReservation.Controllers.AdminController.Seasonal.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.AdminController.RoomTypes.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.AdminController.Guests.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.AdminController.Rooms.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.AdminController.RatePlans.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.FrontDeskController.AvailabilityForm.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.FrontDeskController.CreateReservation.0`
     *(no data operation found in the MCM for this method)*
   - [ ] PUT '/api/hoteldbcontext' (HotelReservation.Controllers.FrontDeskController.CheckOut.1.long, HotelReservation.Controllers.FrontDeskController.CheckIn.1.long, HotelReservation.Controllers.HotelApiController.CheckOut.1.long, HotelReservation.Controllers.HotelApiController.CheckIn.1.long)
   - [ ] `HotelReservation.Controllers.FrontDeskController.ListReservations.0`
     *(no data operation found in the MCM for this method)*
   - [ ] GET '/api/room-type' (HotelReservation.Controllers.FrontDeskController.CheckAvailability.0, HotelReservation.Controllers.HotelApiController.Price.0)
   - [ ] `HotelReservation.Controllers.HomeController.ErrorPage.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.HomeController.Index.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.HomeController.Forbidden.0`
     *(no data operation found in the MCM for this method)*
   - [ ] `HotelReservation.Controllers.HotelApiController.Create.0`
     *(no data operation found in the MCM for this method)*
     *(also called by: HotelReservation.Controllers.LoginController.Login.0)*
   - [ ] `HotelReservation.Controllers.InvoiceListController.List.0`
     *(no data operation found in the MCM for this method)*

4. [ ] **Application Startup** — Configures URL routing for the ASP. `S` *(depends on F02-authentication)*
   *(no endpoint methods — platform / UI-only feature)*

5. [ ] **User Administration** — Provides an administrative web endpoint for listing existing users and creating or updating user accounts, including role assignment, active status, and password setting, under the /admin/users route. `XS` *(depends on F01-platform, F02-authentication)*
   - [ ] `HotelReservation.Controllers.UserAdminController.List.0`
     *(no data operation found in the MCM for this method)*
   *(uses GET '/api/reservation' from F03-admin-controller: HotelReservation.Controllers.UserAdminController.Save.0)*

6. [ ] **Operations Help** — Serves the help page at the /help route by rendering the 'Ops' view. `XS` *(depends on F02-authentication)*
   - [ ] `HotelReservation.Controllers.HelpController.Index.0`
     *(no data operation found in the MCM for this method)*

## Endpoint consistency

Endpoint methods come from `modernize/endpoints_qualified_names.json`: 44 listed, 44 on the roadmap (4 endpoint lines, 19 without a verb/path, 1 grouped as triggers), 0 excluded by override, 0 not on any feature.

**Call edges corrected from source code** — the MCM links these calls to a same-named method of another class:

- `HotelReservation.Services.ReservationService.ConfirmReservation.1.long` → `HotelReservation.Services.ReservationStateMachine.Confirm.1.BookingStatus` (MCM: `HotelReservation.Services.OperationAuditLog.Confirm.1.long`)
- `HotelReservation.Services.ReservationService.CancelReservation.1.long` → `HotelReservation.Services.ReservationStateMachine.Cancel.1.BookingStatus` (MCM: `HotelReservation.Services.OperationAuditLog.Cancel.1.long`)
- `HotelReservation.Services.CheckInService.ProcessCheckIn.1.long` → `HotelReservation.Services.ReservationStateMachine.CheckIn.1.BookingStatus` (MCM: `HotelReservation.Services.OperationAuditLog.CheckIn.1.long`)
- `HotelReservation.Services.CheckInService.ProcessCheckOut.1.long` → `HotelReservation.Services.ReservationStateMachine.CheckOut.1.BookingStatus` (MCM: `HotelReservation.Services.OperationAuditLog.CheckOut.2.long.long`)

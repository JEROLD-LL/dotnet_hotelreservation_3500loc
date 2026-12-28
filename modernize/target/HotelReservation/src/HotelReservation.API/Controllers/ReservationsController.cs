using HotelReservation.Application.Mappings;
using HotelReservation.Application.FrontDesk;
// NEW IMPORTS WILL BE ADDED HERE
using System.Globalization;
using System.Net;
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Reservation endpoints of the front-desk workflow.
/// This class currently exposes the reservation detail endpoint migrated from the legacy
/// <c>FrontDeskController.ShowReservation</c> action (<c>[HttpGet] [Route("reservations/{reservation_id:long}")]</c>).
/// The confirm endpoint is migrated from the legacy <c>HotelApiController.Confirm</c> (<c>POST api/reservations/{reservation_id:long}/confirm</c>); the other reservation actions are migrated separately.
/// </summary>
[Route("api/reservations")]
public sealed class ReservationsController : ApiControllerBase
{
    /// <summary>Reason phrase for HTTP 400 responses of the reservation detail endpoint.</summary>
    private const string BadRequestReason = "Bad Request";

    /// <summary>Reason phrase for HTTP 409 responses of the reservation detail endpoint.</summary>
    private const string ConflictReason = "Conflict";

    /// <summary>Reason phrase for HTTP 500 responses of the reservation detail endpoint.</summary>
    private const string InternalServerErrorReason = "Internal Server Error";

    /// <summary>Message returned for unhandled failures of the create reservation endpoint (legacy 500 contract).</summary>
    private const string CreateReservationFailedMessage = "An unexpected error occurred.";

    /// <summary>Message returned for unhandled failures of the list reservations endpoint (500 contract).</summary>
    private const string ListReservationsFailedMessage = "An unexpected error occurred.";

    // NEW CONSTANTS GO HERE

    /// <summary>Message returned when the reservation identifier is not a valid 64-bit integer.</summary>
    private const string InvalidReservationIdMessage = "reservation_id must be a valid 64-bit integer";

    /// <summary>Error type reported for unhandled failures.</summary>
    private const string InternalServerErrorType = "InternalServerError";

    /// <summary>Message returned for unhandled failures.</summary>
    private const string UnexpectedErrorMessage = "An unexpected error occurred";

    // NEW ATTRIBUTES GO HERE

    private readonly IReservationService _reservationService;
    private readonly ICheckInService _checkInService;
    private readonly ILogger<ReservationsController> _logger;

    /// <summary>
    /// Initializes the controller with the reservation use case, the front-desk check-in/check-out use case and logger resolved through dependency injection.
    /// </summary>
    /// <param name="reservationService">Reservation lifecycle use case (reservation detail lookup).</param>
    /// <param name="checkInService">Front-desk check-in and check-out use case.</param>
    /// <param name="logger">Logger used to record unexpected failures.</param>
    public ReservationsController(
        IReservationService reservationService,
        ICheckInService checkInService,
        ILogger<ReservationsController> logger)
    {
        _reservationService = reservationService ?? throw new ArgumentNullException(nameof(reservationService));
        _checkInService = checkInService ?? throw new ArgumentNullException(nameof(checkInService));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    /// <summary>
    /// Get reservation detail (front desk): the reservation with its guest and room, and the invoice generated for the stay.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>FrontDeskController.ShowReservation(long reservation_id)</c>:
    /// the reservation is loaded by identifier with its guest and room (<c>FindById</c>); when it does not exist
    /// a <c>ValidationException</c> with the message <c>Reservation not found</c> is raised and returned as HTTP 404.
    /// Otherwise the invoice of the reservation is loaded (<c>FindByReservationId</c>); <c>invoice</c> is <c>null</c>
    /// when the stay has not been checked out yet.
    /// A <c>reservation_id</c> that is not a valid 64-bit integer is returned as HTTP 400.
    /// </remarks>
    /// <param name="reservationId">Identifier of the reservation (legacy route parameter <c>reservation_id</c>, 64-bit integer).</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Reservation found. Returns the reservation detail with its guest, room and the invoice (<c>invoice</c> is <c>null</c> if none exists yet).</response>
    /// <response code="400">Validation failure. <c>reservation_id</c> is not a valid 64-bit integer.</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access reservations.</response>
    /// <response code="404">Reservation not found (message <c>Reservation not found</c>).</response>
    /// <response code="500">Unhandled server error while loading the reservation or its invoice.</response>
    [HttpGet("{reservation_id}")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(ReservationDetailResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status404NotFound)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> ShowReservation(
        [FromRoute(Name = "reservation_id")] string reservationId,
        CancellationToken cancellationToken)
    {
        // Legacy route constraint reservation_id:long. The identifier is parsed here so that a value that is not
        // a 64-bit integer is reported as HTTP 400 with the contract message instead of a routing miss.
        if (!long.TryParse(reservationId, NumberStyles.Integer, CultureInfo.InvariantCulture, out long id))
        {
            return BadRequest(new ApiErrorResponse(nameof(ValidationException), InvalidReservationIdMessage));
        }

        try
        {
            // Legacy: Reservation reservation = App.Reservations.FindById(reservation_id);
            //         if (reservation == null) throw new ValidationException("Reservation not found");
            //         ViewBag.invoice = App.Invoices.FindByReservationId(reservation_id);
            ReservationDetailDto detail = await _reservationService.GetReservationDetailAsync(id, cancellationToken);

            // Legacy: return View("~/Views/Reservations/Detail.cshtml"); the API returns the same data as JSON.
            return Ok(ToReservationDetailResponse(detail));
        }
        catch (ValidationException ex)
        {
            // Legacy: ValidationException("Reservation not found") is the only validation failure of this flow;
            // the API contract returns it as HTTP 404 with the same error type and message.
            return NotFound(new ApiErrorResponse(nameof(ValidationException), ex.Message));
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Unexpected error while loading reservation {ReservationId}.", id);
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new ApiErrorResponse(InternalServerErrorType, UnexpectedErrorMessage));
        }
    }

    /// <summary>
    /// Maps the reservation detail DTO to the snake_case API response model.
    /// The guest full name is the given name followed by the family name.
    /// </summary>
    private static ReservationDetailResponse ToReservationDetailResponse(ReservationDetailDto detail)
    {
        var guest = new GuestSummaryResponse(
            detail.Guest.GuestId,
            $"{detail.Guest.FirstName} {detail.Guest.LastName}");

        var room = new RoomSummaryResponse(
            detail.Room.RoomId,
            detail.Room.RoomNumber,
            detail.Room.RoomStatus.ToString());

        var reservation = new ReservationResponse(
            detail.ReservationId,
            detail.Guest.GuestId,
            detail.Room.RoomId,
            detail.RatePlanId,
            detail.CheckInDate,
            detail.CheckOutDate,
            detail.BookingStatusCode,
            detail.NightlyRate,
            detail.TotalAmount,
            detail.Version,
            guest,
            room);

        InvoiceResponse? invoice = detail.Invoice is null
            ? null
            : new InvoiceResponse(
                detail.Invoice.InvoiceId,
                detail.Invoice.ReservationId,
                detail.Invoice.InvoiceDate,
                detail.Invoice.Subtotal,
                detail.Invoice.TaxAmount,
                detail.Invoice.TotalAmount,
                detail.Invoice.InvoiceStatusCode);

        return new ReservationDetailResponse(reservation, invoice);
    }

    /// <summary>
    /// Confirm a pending reservation: transitions its <c>bookingStatus</c> from <c>PENDING</c> to <c>CONFIRMED</c>.
    /// </summary>
    /// <remarks>
    /// Migrated from legacy <c>HotelApiController.Confirm(long reservation_id)</c> (<c>[HttpPost] [Route("api/reservations/{reservation_id:long}/confirm")]</c>)
    /// and its <c>ApiState(delegate { return App.ReservationsSvc.ConfirmReservation(reservation_id); })</c> wrapper.
    /// The operation runs inside a transaction: the reservation is loaded, the PENDING guard is applied, the reservation is saved
    /// and an audit entry is recorded before the transaction completes (see <c>ConfirmReservationAsync</c>).
    /// A reservation that does not exist is a validation failure (HTTP 400, error <c>ValidationException</c>, message <c>Reservation not found: {id}</c>);
    /// a reservation that is not PENDING is an invalid state (HTTP 409, error <c>InvalidStateException</c>).
    /// Any other failure is rethrown and surfaces as HTTP 500. The request has no body.
    /// </remarks>
    /// <param name="reservationId">Identifier of the reservation to confirm (legacy route parameter <c>reservation_id</c>, 64-bit integer).</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Reservation confirmed. Returns the saved reservation with <c>bookingStatus</c> set to <c>CONFIRMED</c>.</response>
    /// <response code="400">Validation failure. The reservation does not exist (<c>Reservation not found: {id}</c>).</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access reservations.</response>
    /// <response code="409">Invalid state transition. The reservation is not in <c>PENDING</c> status.</response>
    /// <response code="500">Unhandled server error while confirming the reservation.</response>
    [HttpPost("{reservation_id:long}/confirm")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(Reservation), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(Dictionary<string, string>), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(Dictionary<string, string>), StatusCodes.Status409Conflict)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> Confirm(
        [FromRoute(Name = "reservation_id")] long reservationId,
        CancellationToken cancellationToken)
    {
        // Legacy: return ApiState(delegate { return App.ReservationsSvc.ConfirmReservation(reservation_id); });
        // ApiState maps ValidationException -> 400 and InvalidStateException -> 409 and serializes the saved reservation.
        return await ApiState(() => _reservationService.ConfirmReservationAsync(reservationId, cancellationToken));
    }

    /// <summary>
    /// Cancel a reservation: transitions the reservation to <c>CANCELLED</c>.
    /// </summary>
    /// <remarks>
    /// Migrated from legacy <c>HotelApiController.Cancel(long reservation_id)</c> (<c>[HttpPost] [Route("api/reservations/{reservation_id:long}/cancel")]</c>)
    /// and its <c>ApiState(delegate { return App.ReservationsSvc.CancelReservation(reservation_id); })</c> wrapper.
    /// Only reservations in PENDING or CONFIRMED status can be cancelled (guard in <c>CancelReservationAsync</c>).
    /// The status change and save run inside one local transaction and an audit entry is written on success.
    /// A reservation that does not exist is a validation failure (HTTP 400, error <c>ValidationException</c>);
    /// a reservation in any other status is an invalid state (HTTP 409, error <c>InvalidStateException</c>).
    /// Any other failure is returned as HTTP 500. The request has no body. Authentication and authorization are not enforced, as in the legacy controller.
    /// </remarks>
    /// <param name="reservationId">Identifier of the reservation to cancel (legacy route parameter <c>reservation_id</c>, 64-bit integer).</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Reservation cancelled. Returns the reservation with <c>bookingStatus</c> set to <c>CANCELLED</c>.</response>
    /// <response code="400">Validation failure. The reservation does not exist (<c>Reservation not found: {id}</c>).</response>
    /// <response code="409">Invalid state transition. The reservation is not in <c>PENDING</c> or <c>CONFIRMED</c> status.</response>
    /// <response code="500">Unhandled server error while cancelling the reservation.</response>
    [HttpPost("{reservation_id}/cancel")]
    [ProducesResponseType(typeof(ReservationSummaryDto), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(Dictionary<string, string>), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(typeof(Dictionary<string, string>), StatusCodes.Status409Conflict)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> Cancel(
        [FromRoute(Name = "reservation_id")] long reservationId,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: ApiState(delegate { return App.ReservationsSvc.CancelReservation(reservation_id); });
            // ApiState serializes the saved reservation as JSON; the API returns the reservation state contract.
            var saved = await _reservationService.CancelReservationAsync(reservationId, cancellationToken);

            return JsonNet(ApplicationMappingProfile.ToSummaryDto(saved));
        }
        catch (ValidationException ex)
        {
            // Legacy ApiState: ValidationException -> ApiError(400, "ValidationException", message).
            return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
        }
        catch (InvalidStateException ex)
        {
            // Legacy ApiState: InvalidStateException -> ApiError(409, "InvalidStateException", message).
            return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
        }
    }

    /// <summary>
    /// Create a reservation: creates a PENDING reservation for a guest in a room using a rate plan for the given stay dates.
    /// </summary>
    /// <remarks>
    /// Migrated from legacy <c>HotelApiController.Create()</c> (<c>[HttpPost] [Route("api/reservations")]</c>).
    /// The form fields are read as in the legacy action: <c>guest_id</c>, <c>room_id</c> and <c>rate_plan_id</c> with
    /// <c>FormLong(...).Value</c>, and <c>check_in_date</c> / <c>check_out_date</c> with <c>FormDate(...)</c>, without fallback.
    /// A missing or unparseable value throws and is reported as HTTP 500, as in the legacy code.
    /// The reservation service applies the business rules of <c>ReservationService.CreateReservation</c> (stay dates, guest,
    /// rate plan and room lookups, maintenance and out-of-service rules, rate plan applicability, double-booking check),
    /// saves the reservation as PENDING and writes the audit entry inside a transaction.
    /// On success the saved reservation is returned as JSON (HTTP 200), as in the legacy <c>JsonNet(created)</c>.
    /// <c>ValidationException</c> is returned as HTTP 400 and <c>InvalidStateException</c> as HTTP 409, both with the
    /// <c>{ error, message }</c> body of the legacy <c>ApiError</c>.
    /// </remarks>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Reservation created successfully. The reservation is returned in <c>PENDING</c> status.</response>
    /// <response code="400">Validation failure (invalid stay dates, guest, rate plan or room not found, room under maintenance or out of service, rate plan not applicable to the room, or double booking).</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access reservations.</response>
    /// <response code="409">Invalid state. Raised when an <c>InvalidStateException</c> occurs during reservation creation.</response>
    /// <response code="500">Unhandled server error, including missing or unparseable <c>guest_id</c>, <c>room_id</c>, <c>rate_plan_id</c>, <c>check_in_date</c> or <c>check_out_date</c>.</response>
    [HttpPost]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(Reservation), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status409Conflict)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> CreateReservation(CancellationToken cancellationToken)
    {
        try
        {
            // Form values must be buffered before the synchronous FormLong / FormDate lookups.
            await Request.ReadFormAsync(cancellationToken);

            // Legacy: Reservation created = App.ReservationsSvc.CreateReservation(FormLong("guest_id").Value, FormLong("room_id").Value,
            //         FormLong("rate_plan_id").Value, FormDate("check_in_date"), FormDate("check_out_date"));
            // Arguments are evaluated left to right; a missing numeric field throws InvalidOperationException (HTTP 500).
            CreateReservationCommand command = new CreateReservationCommand(
                FormLong("guest_id").Value,
                FormLong("room_id").Value,
                FormLong("rate_plan_id").Value,
                FormDate("check_in_date"),
                FormDate("check_out_date"));

            Reservation created = await _reservationService.CreateReservationAsync(command, cancellationToken);

            // Legacy: return JsonNet(created);
            return JsonNet(created);
        }
        catch (ValidationException ex)
        {
            // Legacy: catch (ValidationException ex) { return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message); }
            return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
        }
        catch (InvalidStateException ex)
        {
            // Legacy: catch (InvalidStateException ex) { return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message); }
            return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
        }
        catch (Exception ex)
        {
            // Unhandled failures are not caught by the legacy action; the API reports them as HTTP 500 with the contract body.
            _logger.LogError(ex, "Unexpected error while creating a reservation.");
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new ApiErrorResponse(InternalServerErrorType, CreateReservationFailedMessage));
        }
    }

    /// <summary>
    /// Check out a checked-in reservation: transitions its <c>bookingStatus</c> from <c>CHECKED_IN</c> to <c>CHECKED_OUT</c>,
    /// sets the assigned room to <c>AVAILABLE</c> and generates the invoice of the stay.
    /// </summary>
    /// <remarks>
    /// Migrated from legacy <c>FrontDeskController.CheckOut(long reservation_id)</c> (<c>[HttpPost] [Route("reservations/{reservation_id:long}/check-out")]</c>).
    /// The legacy action called <c>App.CheckIn.ProcessCheckOut(reservation_id)</c> and redirected to <c>/invoices/{invoiceId}</c>
    /// with the flash message <c>Checked out. invoice_id={invoiceId}</c>; the API returns the generated invoice as the response body instead.
    /// The operation runs inside one transaction (see <c>ICheckInService.ProcessCheckOutAsync</c>): the reservation is loaded
    /// (missing reservation is a validation failure, HTTP 400, message <c>Reservation not found: {id}</c>), the <c>CHECKED_IN</c> guard
    /// is applied (HTTP 409, <c>InvalidStateException</c>), the room and reservation are saved, the invoice is generated
    /// (an invoice may be generated only once per reservation, HTTP 409) and the check-out is audited before the commit.
    /// Any other failure is not handled by the action and surfaces as HTTP 500. The request has no body.
    /// </remarks>
    /// <param name="reservationId">Identifier of the reservation to check out (legacy route parameter <c>reservation_id</c>, 64-bit integer).</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Reservation checked out. Returns the generated invoice (<c>invoiceId</c>, <c>reservationId</c>, <c>invoiceDate</c>, <c>subtotal</c>, <c>taxAmount</c>, <c>totalAmount</c>, <c>invoiceStatus</c>, <c>lineItems</c>, <c>payments</c>, <c>reservation</c>).</response>
    /// <response code="400">Validation failure. The reservation was not found (<c>Reservation not found: {id}</c>).</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access reservations.</response>
    /// <response code="409">Invalid state. The reservation is not in <c>CHECKED_IN</c> status, or an invoice already exists for the reservation.</response>
    /// <response code="500">Unhandled server error while checking out the reservation.</response>
    [HttpPost("{reservation_id:long}/check-out")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(CheckOutInvoiceDto), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status409Conflict)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> CheckOut(
        [FromRoute(Name = "reservation_id")] long reservationId,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: Invoice invoice = App.CheckIn.ProcessCheckOut(reservation_id);
            Invoice invoice = await _checkInService.ProcessCheckOutAsync(reservationId, cancellationToken);

            // Legacy: return RedirectWithSuccess("/invoices/" + invoice.InvoiceId, "Checked out. invoice_id=" + invoice.InvoiceId);
            // The API returns the generated invoice as the response body (same data the redirect pointed to).
            return JsonNet(InvoiceMapper.ToCheckOutDto(invoice));
        }
        catch (InvalidStateException ex)
        {
            // Legacy: catch (InvalidStateException ex) { return RedirectWithError("/reservations/" + reservation_id, ex.Message); }
            // The API contract reports the invalid state as HTTP 409 with the legacy error type and message.
            return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
        }
        catch (ValidationException ex)
        {
            // Legacy: catch (ValidationException ex) { return RedirectWithError("/reservations/" + reservation_id, ex.Message); }
            // The API contract reports the validation failure (reservation not found) as HTTP 400.
            return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
        }
    }

    /// <summary>
    /// Check in a confirmed reservation: transitions its <c>bookingStatus</c> from <c>CONFIRMED</c> to <c>CHECKED_IN</c>
    /// and sets the assigned room to <c>OCCUPIED</c>.
    /// </summary>
    /// <remarks>
    /// Migrated from legacy <c>HotelApiController.CheckIn(long reservation_id)</c> (<c>[HttpPost] [Route("api/reservations/{reservation_id:long}/check-in")]</c>)
    /// and its <c>ApiState(delegate { return App.CheckIn.ProcessCheckIn(reservation_id); })</c> wrapper.
    /// The operation runs inside a single transaction (see <c>ICheckInService.ProcessCheckInAsync</c>): the reservation is loaded
    /// (missing reservation is a validation failure, message <c>Reservation not found: {id}</c>), the <c>CONFIRMED</c> guard is applied,
    /// the room must be <c>AVAILABLE</c>, the business date must be within <c>[check_in_date, check_out_date)</c>, and the reservation
    /// and room are saved with the check-in audit entry. A <c>ValidationException</c> is returned as HTTP 400 and an
    /// <c>InvalidStateException</c> as HTTP 409 (both by <c>ApiState</c>). Any other failure surfaces as HTTP 500. The request has no body.
    /// </remarks>
    /// <param name="reservationId">Identifier of the reservation to check in (legacy route parameter <c>reservation_id</c>, 64-bit integer).</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Reservation checked in successfully. Returns the saved reservation with <c>bookingStatus</c> set to <c>CHECKED_IN</c>.</response>
    /// <response code="400">Validation failure. The reservation does not exist (<c>Reservation not found: {id}</c>).</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to check in reservations.</response>
    /// <response code="409">Invalid state. The reservation is not CONFIRMED, the room is not AVAILABLE, or the business date is outside the stay.</response>
    /// <response code="500">Unexpected error while checking in the reservation.</response>
    [HttpPost("{reservation_id:long}/check-in")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(Reservation), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(Dictionary<string, string>), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(Dictionary<string, string>), StatusCodes.Status409Conflict)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> CheckIn(
        [FromRoute(Name = "reservation_id")] long reservationId,
        CancellationToken cancellationToken)
    {
        // Legacy: return ApiState(delegate { return App.CheckIn.ProcessCheckIn(reservation_id); });
        // ApiState maps ValidationException -> 400 and InvalidStateException -> 409 and serializes the saved reservation.
        return await ApiState(() => _checkInService.ProcessCheckInAsync(reservationId, cancellationToken));
    }

    /// <summary>
    /// List all reservations (front desk): returns every reservation with its guest, room (with room type) and rate plan,
    /// ordered by reservation identifier descending (newest first).
    /// </summary>
    /// <remarks>
    /// Migrated from <c>FrontDeskController.ListReservations()</c> (<c>[HttpGet] [Route("reservations")]</c>):
    /// the reservations are loaded with <c>App.Reservations.FindAll()</c> (guest, room with room type and rate plan included,
    /// ordered by <c>reservationId</c> descending) and returned as the list. An empty list is returned when no reservation exists.
    /// The legacy action rendered the <c>~/Views/Reservations/Index.cshtml</c> view; the API returns the same list as JSON.
    /// </remarks>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">The list of reservations, ordered by reservationId descending. An empty array is returned when no reservations exist.</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access reservations.</response>
    /// <response code="500">Unhandled server error while reading reservations from the data store.</response>
    [HttpGet]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(IReadOnlyList<ReservationListItemDto>), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ReservationListErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> ListReservations(CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: ViewBag.reservations = App.Reservations.FindAll();
            List<Reservation> reservations = await _reservationService.FindAllReservationsAsync(cancellationToken);

            // Legacy: return View("~/Views/Reservations/Index.cshtml"); the API returns the same list as JSON.
            return JsonNet(reservations.Select(reservation => ApplicationMappingProfile.ToListItemDto(reservation)).ToList());
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Unexpected error while listing reservations.");
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new ReservationListErrorResponse(
                    StatusCodes.Status500InternalServerError,
                    InternalServerErrorReason,
                    ListReservationsFailedMessage));
        }
    }

    // NEW METHODS GO HERE
}

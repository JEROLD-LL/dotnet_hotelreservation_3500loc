using HotelReservation.Application.MasterData;
using HotelReservation.Application.Pricing;
using System.Globalization;
// NEW IMPORTS WILL BE ADDED HERE
using System.Net;
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.Availability;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Mappings;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Availability endpoint (migrated from the legacy <c>HotelApiController.Availability</c> action,
/// <c>[HttpGet] [Route("api/availability")]</c>).
/// Query parameters are read exactly as in the legacy action: <c>room_type_id</c>, <c>check_in_date</c> and
/// <c>check_out_date</c>. Missing or invalid values are not validated here and fail as unhandled exceptions (HTTP 500).
/// The availability search form (legacy <c>FrontDeskController.AvailabilityForm</c>) is exposed as <c>GET api/availability/form</c>.
/// </summary>
[Route("api/availability")]
public sealed class AvailabilityController : ApiControllerBase
{
    /// <summary>Legacy date format of the check-in and check-out values (<c>ToString("yyyy-MM-dd")</c>).</summary>
    private const string LegacyDateFormat = "yyyy-MM-dd";

    // NEW CONSTANTS GO HERE

    /// <summary>Error type reported for stay-date validation failures (legacy literal "ValidationException").</summary>
    private const string ValidationErrorType = "ValidationException";

    // NEW ATTRIBUTES GO HERE

    private readonly IAvailabilityService _availabilityService;
    private readonly IMasterDataService _masterDataService;
    private readonly IPricingEngine _pricingEngine;

    /// <summary>
    /// Initializes the controller with the use cases resolved through dependency injection.
    /// </summary>
    /// <param name="availabilityService">Availability use case (legacy <c>App.Availability</c>).</param>
    /// <param name="masterDataService">Master data use case (legacy <c>App.MasterData</c>), used by the availability search form and rate plan lookup.</param>
    /// <param name="pricingEngine">Pricing use case (legacy <c>App.Pricing</c>), used to quote the first rate plan of the search.</param>
    public AvailabilityController(
        IAvailabilityService availabilityService,
        IMasterDataService masterDataService,
        IPricingEngine pricingEngine)
    {
        _availabilityService = availabilityService ?? throw new ArgumentNullException(nameof(availabilityService));
        _masterDataService = masterDataService ?? throw new ArgumentNullException(nameof(masterDataService));
        _pricingEngine = pricingEngine ?? throw new ArgumentNullException(nameof(pricingEngine));
    }

    /// <summary>
    /// Check room availability by room type and stay dates.
    /// </summary>
    /// <remarks>
    /// Returns the rooms of the requested room type that are free for the stay window <c>[check_in_date, check_out_date)</c>.
    /// Query parameters:
    /// <list type="bullet">
    /// <item><description><c>room_type_id</c> (int64, required): identifier of the room type to check.</description></item>
    /// <item><description><c>check_in_date</c> (date, required): check-in date of the stay (inclusive).</description></item>
    /// <item><description><c>check_out_date</c> (date, required): check-out date of the stay (exclusive), must be later than <c>check_in_date</c>.</description></item>
    /// </list>
    /// Only rooms in AVAILABLE or OCCUPIED status are candidates, and rooms with an active reservation
    /// (PENDING, CONFIRMED, CHECKED_IN) overlapping the window are excluded. Results are ordered by room number.
    /// Migrated from <c>HotelApiController.Availability</c>: <c>ValidationException</c> is returned as HTTP 400 with
    /// <c>{"error": "ValidationException", "message": ...}</c>; any other failure propagates as HTTP 500.
    /// </remarks>
    /// <response code="200">List of rooms available for the stay. Returns an empty array when no room is available.</response>
    /// <response code="400">Validation failure: <c>check_out_date</c> is not after <c>check_in_date</c>.</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access <c>/api/*</c> (only the USER role).</response>
    /// <response code="500">Unhandled server error (for example a missing or non-numeric <c>room_type_id</c>, or a missing or unparseable date).</response>
    [HttpGet]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(IEnumerable<AvailableRoomResponse>), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> Availability(CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: List<Room> rooms = App.Availability.CheckAvailability(
            //     FormLong("room_type_id").Value, FormDate("check_in_date"), FormDate("check_out_date"));
            IReadOnlyList<Room> rooms = await _availabilityService.CheckAvailabilityAsync(
                FormLong("room_type_id").Value,
                FormDate("check_in_date"),
                FormDate("check_out_date"),
                cancellationToken);

            // Legacy: return JsonNet(rooms);
            List<AvailableRoomResponse> body = rooms.Select(ToResponse).ToList();
            return JsonNet(body);
        }
        catch (ValidationException ex)
        {
            // Legacy: return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            return ApiError(HttpStatusCode.BadRequest, ValidationErrorType, ex.Message);
        }
    }

    /// <summary>
    /// Maps a free room entity to the HTTP response, using the room and room type DTO mappers.
    /// </summary>
    /// <param name="room">Room entity with its loaded room type.</param>
    /// <returns>The availability response item for the room.</returns>
    private static AvailableRoomResponse ToResponse(Room room)
    {
        RoomDto roomDto = RoomMapper.ToDto(room);
        RoomTypeDto roomTypeDto = RoomTypeMapper.ToDto(room.RoomType);

        return new AvailableRoomResponse(
            roomDto.RoomId,
            roomTypeDto.RoomTypeId,
            new RoomTypeResponse(
                roomTypeDto.RoomTypeId,
                roomTypeDto.Name,
                roomTypeDto.Description,
                roomTypeDto.Capacity,
                roomTypeDto.BaseRate),
            roomDto.RoomNumber,
            roomDto.Floor,
            room.RoomStatusCode,
            roomDto.RoomStatus);
    }

    /// <summary>
    /// Shows the availability search form and lists every room type so the user can select one before searching
    /// (migrated from legacy <c>FrontDeskController.AvailabilityForm</c>, <c>[HttpGet] [Route("availability")]</c>).
    /// </summary>
    /// <remarks>
    /// Read-only operation without request input. Legacy behaviour is preserved:
    /// <c>ViewBag.roomTypes = App.MasterData.ListRoomTypes()</c> is executed once and the room types are returned.
    /// Migrated to the REST contract as JSON (the legacy Razor view <c>~/Views/Availability/Index.cshtml</c> is not retained).
    /// Access is restricted to the USER role (legacy <c>LoginGateFilter</c> rule for <c>/availability</c>).
    /// No exception handling is added, so unexpected data store failures propagate as HTTP 500 (legacy: no catch).
    /// </remarks>
    /// <response code="200">The list of room types (roomTypeId, name, description, capacity, baseRate).</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access the availability search (only the USER role).</response>
    /// <response code="500">Unexpected error while loading room types from the data store.</response>
    [HttpGet("form")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(IEnumerable<RoomTypeResponse>), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> AvailabilityForm(CancellationToken cancellationToken)
    {
        // Legacy: ViewBag.roomTypes = App.MasterData.ListRoomTypes();
        IReadOnlyList<RoomTypeDto> roomTypes = await _masterDataService.ListRoomTypesAsync(cancellationToken);

        // Legacy: return View("~/Views/Availability/Index.cshtml"). Migrated: the room types are returned as JSON.
        List<RoomTypeResponse> body = roomTypes.Select(ToRoomTypeResponse).ToList();
        return JsonNet(body);
    }

    /// <summary>
    /// Maps a room type DTO to the HTTP response contract used by the availability search form.
    /// </summary>
    /// <param name="roomType">Room type DTO returned by the master data use case.</param>
    /// <returns>The room type response item.</returns>
    private static RoomTypeResponse ToRoomTypeResponse(RoomTypeDto roomType)
    {
        return new RoomTypeResponse(
            roomType.RoomTypeId,
            roomType.Name,
            roomType.Description,
            roomType.Capacity,
            roomType.BaseRate);
    }

    /// <summary>
    /// Searches the rooms of a room type that are free for a stay and returns the availability page data with the
    /// price quote (migrated from legacy <c>FrontDeskController.CheckAvailability</c>, <c>[HttpPost] [Route("availability")]</c>).
    /// </summary>
    /// <remarks>
    /// Form fields (read with the legacy <c>FormLong</c> / <c>FormDate</c> lookups):
    /// <list type="bullet">
    /// <item><description><c>room_type_id</c> (int64, required): a missing or non-numeric value fails as HTTP 500.</description></item>
    /// <item><description><c>check_in_date</c> (date, required): parsed with <c>DateTime.Parse</c>, date part only; failure is HTTP 500.</description></item>
    /// <item><description><c>check_out_date</c> (date, required): parsed the same way; must be later than <c>check_in_date</c> (validated by the availability use case).</description></item>
    /// </list>
    /// Legacy flow, kept in the same order: rooms are checked for the stay; the rate plans of the room type are loaded;
    /// when at least one rate plan exists the quote is calculated for the first plan (otherwise the quote is <c>null</c>);
    /// then the guests and the room types are loaded for the page.
    /// A <c>ValidationException</c> redirects back to <c>/availability</c> with the message in <c>TempData["error"]</c> (HTTP 302).
    /// The operation does not persist any data.
    /// </remarks>
    /// <response code="200">Availability results: rooms, rate plans, quote (or null), submitted dates, guests and room types.</response>
    /// <response code="302">A ValidationException was raised; redirected to /availability with the error message.</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to run an availability search (only the USER role).</response>
    /// <response code="500">Unhandled error, for example a missing or non-numeric room_type_id or a missing or unparseable date.</response>
    [HttpPost]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(AvailabilitySearchResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status302Found)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> CheckAvailability(CancellationToken cancellationToken)
    {
        try
        {
            // Form values must be buffered before the synchronous FormLong / FormDate lookups.
            await Request.ReadFormAsync(cancellationToken);

            // Legacy: long roomTypeId = FormLong("room_type_id").Value;
            long roomTypeId = FormLong("room_type_id").Value;

            // Legacy: DateTime checkIn = FormDate("check_in_date");
            DateTime checkIn = FormDate("check_in_date");

            // Legacy: DateTime checkOut = FormDate("check_out_date");
            DateTime checkOut = FormDate("check_out_date");

            // Legacy: List<Room> rooms = App.Availability.CheckAvailability(roomTypeId, checkIn, checkOut);
            IReadOnlyList<Room> rooms = await _availabilityService.CheckAvailabilityAsync(
                roomTypeId,
                checkIn,
                checkOut,
                cancellationToken);

            // Legacy: List<RatePlan> plans = App.RatePlans.FindByRoomTypeId(roomTypeId);
            IReadOnlyList<RatePlanDto> plans = await _masterDataService.FindRatePlansByRoomTypeIdAsync(
                roomTypeId,
                cancellationToken);

            // Legacy: PricingBreakdown quote = null;
            PriceBreakdownResponse? quote = null;

            // Legacy: if (plans.Count > 0) { quote = App.Pricing.CalculateReservationPrice(roomTypeId, plans[0].RatePlanId, checkIn, checkOut); }
            if (plans.Count > 0)
            {
                PriceBreakdownDto breakdown = await _pricingEngine.CalculateReservationPriceAsync(
                    roomTypeId,
                    plans[0].RatePlanId,
                    checkIn,
                    checkOut,
                    cancellationToken);
                quote = ToQuoteResponse(breakdown);
            }

            // Legacy: ViewBag.guests = App.MasterData.ListGuests();
            IReadOnlyList<GuestDto> guests = await _masterDataService.ListGuestsAsync(cancellationToken);

            // Legacy: ViewBag.roomTypes = App.MasterData.ListRoomTypes();
            IReadOnlyList<RoomTypeDto> roomTypes = await _masterDataService.ListRoomTypesAsync(cancellationToken);

            // Legacy: ViewBag.rooms, ratePlans, quote, room_type_id, check_in_date, check_out_date (yyyy-MM-dd), guests, roomTypes
            // and return View("~/Views/Availability/Index.cshtml"). Migrated: the same page data is returned as JSON.
            AvailabilitySearchResponse body = new AvailabilitySearchResponse(
                rooms.Select(ToResponse).ToList(),
                plans.Select(ToRatePlanResponse).ToList(),
                quote,
                roomTypeId,
                checkIn.ToString(LegacyDateFormat, CultureInfo.InvariantCulture),
                checkOut.ToString(LegacyDateFormat, CultureInfo.InvariantCulture),
                guests.Select(ToGuestResponse).ToList(),
                roomTypes.Select(ToRoomTypeResponse).ToList());

            return JsonNet(body);
        }
        catch (ValidationException ex)
        {
            // Legacy: return RedirectWithError("/availability", ex.Message);
            return RedirectWithError("/availability", ex.Message);
        }
    }

    /// <summary>
    /// Maps the application price breakdown to the HTTP quote contract (legacy <c>PricingBreakdown</c> members).
    /// </summary>
    /// <param name="breakdown">Price breakdown returned by the pricing use case.</param>
    /// <returns>The price quote response.</returns>
    private static PriceBreakdownResponse ToQuoteResponse(PriceBreakdownDto breakdown)
    {
        return new PriceBreakdownResponse(
            breakdown.Nights,
            breakdown.NightlyRate,
            breakdown.Subtotal,
            breakdown.TaxAmount,
            breakdown.TotalAmount,
            breakdown.NightRates);
    }

    /// <summary>
    /// Maps a rate plan DTO (with its loaded room type) to the HTTP response contract.
    /// </summary>
    /// <param name="dto">Rate plan DTO.</param>
    /// <returns>The rate plan response.</returns>
    private static RatePlanResponse ToRatePlanResponse(RatePlanDto dto)
    {
        return new RatePlanResponse(
            dto.RatePlanId,
            dto.RoomTypeId,
            ToRoomTypeResponse(dto.RoomType),
            dto.Name,
            dto.Description,
            dto.DiscountPercentage);
    }

    /// <summary>
    /// Maps a guest DTO to the HTTP response contract. The full name is the given name and family name joined by a single space.
    /// </summary>
    /// <param name="dto">Guest DTO.</param>
    /// <returns>The guest response.</returns>
    private static GuestResponse ToGuestResponse(GuestDto dto)
    {
        return new GuestResponse(
            dto.GuestId,
            dto.FirstName,
            dto.LastName,
            $"{dto.FirstName} {dto.LastName}",
            dto.Email,
            dto.Phone,
            dto.Address);
    }

    // NEW METHODS GO HERE
}

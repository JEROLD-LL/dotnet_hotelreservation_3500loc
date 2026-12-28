// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Requests;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Mappings;
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Seasonal rate maintenance endpoints (migrated from the legacy <c>AdminController</c> seasonal rate actions).
/// Requires an authenticated user with the MANAGER role.
/// </summary>
[Route("api/admin/seasonal-rates")]
public sealed class SeasonalRatesController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    private readonly IMasterDataService _masterDataService;

    /// <summary>
    /// Initializes the controller with the master data use case resolved through dependency injection.
    /// </summary>
    /// <param name="masterDataService">Hotel reference data maintenance use case.</param>
    public SeasonalRatesController(IMasterDataService masterDataService)
    {
        _masterDataService = masterDataService ?? throw new ArgumentNullException(nameof(masterDataService));
    }

    /// <summary>
    /// Create or update a seasonal rate.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.SaveSeasonal</c> (<c>[HttpPost] [Route("admin/seasonal-rates")]</c>).
    /// When <c>seasonalRateId</c> identifies an existing seasonal rate it is updated; otherwise a new seasonal rate is created.
    /// The room type is looked up first (unknown room type is rejected), then the legacy rules of
    /// <c>MasterDataService.SaveSeasonalRate</c> apply: end date on or after start date, multiplier greater than 0,
    /// and no overlap with another seasonal rate of the same room type. Dates are calendar dates (time component ignored).
    /// Validation failures return HTTP 400; any other failure is returned as HTTP 500.
    /// </remarks>
    /// <response code="200">The existing seasonal rate was updated and saved successfully.</response>
    /// <response code="201">A new seasonal rate was created and saved successfully.</response>
    /// <response code="400">Validation failure (unknown room type, end date before start date, multiplier not greater than 0, or overlapping window).</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the MANAGER role.</response>
    /// <response code="500">Unexpected internal error while saving the seasonal rate.</response>
    [HttpPost]
    [Authorize(Roles = nameof(UserRole.MANAGER))]
    [Consumes("application/json")]
    [ProducesResponseType(typeof(SaveSeasonalRateResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(SaveSeasonalRateResponse), StatusCodes.Status201Created)]
    [ProducesResponseType(typeof(ErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> SaveSeasonalRate(
        [FromBody] SaveSeasonalRateRequest request,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: FormDate(...) returned DateTime.Date; DateOnly.ToDateTime(TimeOnly.MinValue) is the same calendar date.
            var command = new SaveSeasonalRateCommand(
                request.SeasonalRateId,
                request.RoomTypeId!.Value,
                request.StartDate!.Value.ToDateTime(TimeOnly.MinValue),
                request.EndDate!.Value.ToDateTime(TimeOnly.MinValue),
                request.RateMultiplier!.Value);

            // Legacy: App.MasterData.SaveSeasonalRate(entity) (lookup and validation are performed by the use case).
            var (seasonalRate, isNew) = await _masterDataService.SaveSeasonalRateFromCommandAsync(command, cancellationToken);

            SeasonalRateDto dto = ApplicationMappingProfile.ToDto(seasonalRate);
            var body = new SaveSeasonalRateResponse("SeasonalRate saved", ToResponse(dto));

            return isNew ? StatusCode(StatusCodes.Status201Created, body) : Ok(body);
        }
        catch (ValidationException ex)
        {
            // Legacy: CatchDesk handled ValidationException by redirecting back with the error message.
            // Non-validation exceptions are not caught here and are rethrown to the global 500 handler (legacy rethrow).
            return BadRequest(new ErrorResponse(StatusCodes.Status400BadRequest, ex.Message));
        }
    }

    /// <summary>
    /// Maps the application seasonal rate DTO to the HTTP response contract.
    /// </summary>
    private static SeasonalRateResponse ToResponse(SeasonalRateDto dto)
    {
        return new SeasonalRateResponse(
            dto.SeasonalRateId,
            dto.RoomTypeId,
            dto.RoomType,
            DateOnly.FromDateTime(dto.StartDate),
            DateOnly.FromDateTime(dto.EndDate),
            dto.RateMultiplier);
    }

    /// <summary>
    /// Get seasonal rates and room types.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.Seasonal</c> (<c>[HttpGet] [Route("admin/seasonal-rates")]</c>).
    /// Legacy loaded the seasonal rates (<c>ViewBag.items</c>) and then the room types (<c>ViewBag.roomTypes</c>)
    /// and rendered the <c>SeasonalRates</c> view. Migrated: the same two use case calls are made in the same order
    /// and returned as JSON. Seasonal rates are ordered by start date ascending; room types by room type identifier ascending.
    /// Empty arrays are returned when no data exists. No exception handling is added here, so unexpected failures
    /// propagate to the global error handler (legacy behaviour: no catch in <c>Seasonal</c>).
    /// </remarks>
    /// <response code="200">The seasonal rate windows and room types were retrieved successfully.</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the MANAGER role.</response>
    /// <response code="500">Internal server error while reading seasonal rates or room types from the data store.</response>
    [HttpGet]
    [Authorize(Roles = nameof(UserRole.MANAGER))]
    [ProducesResponseType(typeof(SeasonalRatesResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> GetSeasonalRates(CancellationToken cancellationToken)
    {
        // Legacy: ViewBag.items = App.MasterData.ListSeasonalRates();
        var seasonalRates = await _masterDataService.ListSeasonalRatesAsync(cancellationToken);

        // Legacy: ViewBag.roomTypes = App.MasterData.ListRoomTypes();
        var roomTypes = await _masterDataService.ListRoomTypesAsync(cancellationToken);

        var body = new SeasonalRatesResponse(
            seasonalRates
                .Select(seasonalRate => ToResponse(ApplicationMappingProfile.ToDto(seasonalRate)))
                .ToList(),
            roomTypes
                .Select(roomType => ToRoomTypeResponse(roomType))
                .ToList());

        return Ok(body);
    }

    /// <summary>
    /// Maps the application room type DTO to the HTTP response contract.
    /// </summary>
    private static RoomTypeResponse ToRoomTypeResponse(RoomTypeDto dto)
    {
        return new RoomTypeResponse(
            dto.RoomTypeId,
            dto.Name,
            dto.Description,
            dto.Capacity,
            dto.BaseRate);
    }

    // NEW METHODS GO HERE
}

// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Requests;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Rate plan maintenance endpoint (migrated from the legacy <c>AdminController.SaveRatePlan</c> action).
/// Covers the legacy RatePlans page data (GET, <c>AdminController.RatePlans</c>) and the create/update action (POST, <c>AdminController.SaveRatePlan</c>).
/// Requires an authenticated user with the MANAGER role.
/// </summary>
[Route("api/admin/rate-plans")]
public sealed class RatePlansController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    /// <summary>Legacy redirect target after a rate plan is saved or rejected.</summary>
    private const string AdminRatePlansUrl = "/admin/rate-plans";

    /// <summary>Legacy flash message stored by <c>RedirectWithSuccess</c>.</summary>
    private const string RatePlanSavedMessage = "RatePlan saved";

    // NEW ATTRIBUTES GO HERE

    private readonly IMasterDataService _masterDataService;

    /// <summary>
    /// Initializes the controller with the master data use case resolved through dependency injection.
    /// </summary>
    /// <param name="masterDataService">Hotel reference data maintenance use case.</param>
    public RatePlansController(IMasterDataService masterDataService)
    {
        _masterDataService = masterDataService ?? throw new ArgumentNullException(nameof(masterDataService));
    }

    /// <summary>
    /// Create or update a rate plan.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.SaveRatePlan</c> (<c>[HttpPost] [Route("admin/rate-plans")]</c>).
    /// When <c>rate_plan_id</c> is provided and matches an existing rate plan, that plan is updated; otherwise a new
    /// rate plan is created. <c>room_type_id</c> must reference an existing room type (<c>RoomType not found</c>),
    /// and <c>discount_percentage</c> must be a decimal number within 0-100.
    /// On success the client is redirected to <c>/admin/rate-plans</c> with the flash message <c>RatePlan saved</c>.
    /// Business-rule failures are redirected to <c>/admin/rate-plans</c> with the validation message as the error flash message.
    /// Unexpected failures (for example a missing or non-numeric <c>room_type_id</c> or <c>discount_percentage</c>) are
    /// not handled and result in an internal server error, as in the legacy action.
    /// </remarks>
    /// <response code="302">Rate plan saved, or a business-rule failure occurred. Redirects to <c>/admin/rate-plans</c>.</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the MANAGER role.</response>
    /// <response code="500">Unexpected internal error (missing or non-numeric room_type_id or discount_percentage, or a failure while saving).</response>
    [HttpPost]
    [Authorize(Roles = nameof(UserRole.MANAGER))]
    [Consumes("application/x-www-form-urlencoded")]
    [ProducesResponseType(StatusCodes.Status302Found)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> SaveRatePlan(
        [FromForm] SaveRatePlanRequest request,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: reads rate_plan_id, room_type_id, name, description and discount_percentage from the posted form.
            var command = new SaveRatePlanCommand(
                FormLong("rate_plan_id"),
                FormLong("room_type_id"),
                Form("name"),
                Form("description"),
                Form("discount_percentage"));

            // Legacy: App.MasterData.SaveRatePlan(entity); lookups, copying of values and validation run in the use case.
            await _masterDataService.SaveRatePlanFromCommandAsync(command, cancellationToken);

            // Legacy: return RedirectWithSuccess("/admin/rate-plans", "RatePlan saved");
            return RedirectWithSuccess(AdminRatePlansUrl, RatePlanSavedMessage);
        }
        catch (Exception ex)
        {
            // Legacy: return CatchDesk(ex, "/admin/rate-plans");
            // Business-rule failures (InvalidStateException, ValidationException) redirect with the error message;
            // any other exception is rethrown and handled by the global exception pipeline (HTTP 500).
            return CatchDesk(ex, AdminRatePlansUrl);
        }
    }

    /// <summary>
    /// Get rate plans and room types.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.RatePlans</c> (<c>[HttpGet] [Route("admin/rate-plans")]</c>).
    /// Legacy loaded the rate plans (<c>ViewBag.items</c>) and then the room types (<c>ViewBag.roomTypes</c>)
    /// and rendered the <c>RatePlans</c> view. Migrated: the same two use case calls are made in the same order
    /// and returned as JSON. Rate plans are ordered by rate plan identifier ascending; room types by room type
    /// identifier ascending. Empty arrays are returned when no data exists. No exception handling is added here,
    /// so unexpected failures propagate to the global error handler (legacy behaviour: no catch in <c>RatePlans</c>).
    /// </remarks>
    /// <response code="200">The rate plans and room types were retrieved successfully.</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the MANAGER role.</response>
    /// <response code="500">Internal server error while reading rate plans or room types from the data store.</response>
    [HttpGet]
    [Authorize(Roles = nameof(UserRole.MANAGER))]
    [ProducesResponseType(typeof(RatePlansResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> GetRatePlans(CancellationToken cancellationToken)
    {
        // Legacy: ViewBag.items = App.MasterData.ListRatePlans();
        var ratePlans = await _masterDataService.ListRatePlansAsync(cancellationToken);

        // Legacy: ViewBag.roomTypes = App.MasterData.ListRoomTypes();
        var roomTypes = await _masterDataService.ListRoomTypesAsync(cancellationToken);

        var body = new RatePlansResponse(
            ratePlans
                .Select(ratePlan => ToRatePlanResponse(ratePlan))
                .ToList(),
            roomTypes
                .Select(roomType => ToRoomTypeResponse(roomType))
                .ToList());

        return Ok(body);
    }

    /// <summary>
    /// Maps the application rate plan DTO (with its loaded room type) to the HTTP response contract.
    /// </summary>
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

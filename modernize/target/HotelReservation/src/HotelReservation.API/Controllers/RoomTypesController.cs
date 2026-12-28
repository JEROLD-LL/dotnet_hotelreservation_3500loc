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
using Microsoft.Extensions.Logging;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Room type maintenance endpoint (migrated from the legacy <c>AdminController.SaveRoomType</c> action).
/// Exposes the room type list (GET, migrated from <c>AdminController.RoomTypes</c>) and the create/update (POST) actions. Requires an authenticated user with the MANAGER role
/// (legacy <c>LoginGateFilter.RoleAllows</c> rule for <c>/admin/room-types</c>).
/// </summary>
[Route("api/admin/room-types")]
public sealed class RoomTypesController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    /// <summary>Message returned for unexpected failures while saving a room type.</summary>
    private const string UnexpectedErrorMessage = "An unexpected error occurred while saving the room type.";

    // NEW ATTRIBUTES GO HERE

    private readonly IMasterDataService _masterDataService;
    private readonly ILogger<RoomTypesController> _logger;

    /// <summary>
    /// Initializes the controller with the master data use case and logger resolved through dependency injection.
    /// </summary>
    /// <param name="masterDataService">Hotel reference data maintenance use case.</param>
    /// <param name="logger">Logger used to record unexpected failures.</param>
    public RoomTypesController(IMasterDataService masterDataService, ILogger<RoomTypesController> logger)
    {
        _masterDataService = masterDataService ?? throw new ArgumentNullException(nameof(masterDataService));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    /// <summary>
    /// Create or update a room type.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.SaveRoomType</c> (<c>[HttpPost] [Route("admin/room-types")]</c>).
    /// When <c>roomTypeId</c> is supplied and matches an existing room type, that room type is updated (HTTP 200).
    /// When <c>roomTypeId</c> is omitted, or supplied but no room type with that id exists, a new room type is created
    /// with a database-generated id (HTTP 201). <c>capacity</c> must be at least 1 and <c>baseRate</c> must be zero or greater;
    /// otherwise the request is rejected with HTTP 400 and the legacy validation message.
    /// </remarks>
    /// <response code="200">An existing room type was updated. The saved room type is returned.</response>
    /// <response code="201">A new room type was created. The saved room type, including its generated roomTypeId, is returned.</response>
    /// <response code="400">Validation failure or malformed input (for example capacity below 1, negative baseRate, or missing name, description, capacity or baseRate).</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the MANAGER role.</response>
    /// <response code="500">Unexpected internal error while saving the room type.</response>
    [HttpPost]
    [Authorize(Roles = nameof(UserRole.MANAGER))]
    [Consumes("application/json")]
    [ProducesResponseType(typeof(RoomTypeResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(RoomTypeResponse), StatusCodes.Status201Created)]
    [ProducesResponseType(typeof(SaveRoomTypeErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(SaveRoomTypeErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> SaveRoomType(
        [FromBody] SaveRoomTypeRequest request,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: long? id = FormLong("room_type_id"); name, description, capacity and base_rate are read from the form.
            // Required fields are guaranteed by model validation before this action runs, so the nullable values are present.
            var command = new SaveRoomTypeCommand(
                request.RoomTypeId,
                request.Name,
                request.Description,
                request.Capacity!.Value,
                request.BaseRate!.Value);

            // Legacy: lookup (FindById or new), field assignment and App.MasterData.SaveRoomType(entity) are performed by the use case.
            var (roomType, isNew) = await _masterDataService.SaveRoomTypeFromCommandAsync(command, cancellationToken);

            RoomTypeDto dto = RoomTypeMapper.ToDto(roomType);
            RoomTypeResponse body = ToResponse(dto);

            // Legacy: redirect with "RoomType saved". Migrated: 201 when created, 200 when an existing room type was updated.
            return isNew ? StatusCode(StatusCodes.Status201Created, body) : Ok(body);
        }
        catch (ValidationException ex)
        {
            // Legacy: catch (ValidationException ex) { return RedirectWithError("/admin/room-types", ex.Message); }
            // The API contract returns the validation message as HTTP 400.
            return BadRequest(new SaveRoomTypeErrorResponse(ex.Message));
        }
        catch (Exception ex)
        {
            // Legacy: any other exception was not handled and propagated. The API contract returns it as HTTP 500 and logs it.
            _logger.LogError(ex, "Unexpected error while saving room type {RoomTypeId}.", request.RoomTypeId);
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new SaveRoomTypeErrorResponse(UnexpectedErrorMessage));
        }
    }

    /// <summary>
    /// Maps the application room type DTO to the HTTP response contract.
    /// </summary>
    private static RoomTypeResponse ToResponse(RoomTypeDto dto)
    {
        return new RoomTypeResponse(
            dto.RoomTypeId,
            dto.Name,
            dto.Description,
            dto.Capacity,
            dto.BaseRate);
    }

    /// <summary>
    /// List all room types.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.RoomTypes</c> (<c>[HttpGet] [Route("admin/room-types")]</c>).
    /// Legacy loaded the list through <c>App.MasterData.ListRoomTypes()</c> (<c>ViewBag.items</c>) and rendered the
    /// <c>RoomTypes</c> view. Migrated: the same use case call is made and the list is returned as JSON, ordered by
    /// <c>roomTypeId</c> ascending. An empty array is returned when no room types exist. No request input is accepted
    /// and the operation has no side effects. No exception handling is added here, so unexpected failures propagate
    /// to the global error handler (legacy behaviour: no catch in <c>RoomTypes</c>).
    /// </remarks>
    /// <response code="200">The list of room types, ordered by roomTypeId.</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the MANAGER role.</response>
    /// <response code="500">Internal server error while reading room types from the data store.</response>
    [HttpGet]
    [Authorize(Roles = nameof(UserRole.MANAGER))]
    [ProducesResponseType(typeof(IReadOnlyList<RoomTypeResponse>), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> GetRoomTypes(CancellationToken cancellationToken)
    {
        // Legacy: ViewBag.items = App.MasterData.ListRoomTypes();
        var roomTypes = await _masterDataService.ListRoomTypesAsync(cancellationToken);

        // Legacy: return View("RoomTypes"). Migrated: the list is returned as JSON.
        var body = roomTypes
            .Select(roomType => ToResponse(roomType))
            .ToList();

        return Ok(body);
    }

    // NEW METHODS GO HERE
}

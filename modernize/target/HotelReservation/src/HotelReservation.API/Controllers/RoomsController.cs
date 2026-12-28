using Microsoft.Extensions.Logging;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Mappings;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Requests;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.MasterData;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Room maintenance endpoint (migrated from the legacy <c>AdminController.SaveRoom</c> action).
/// The legacy action performs no authentication or role check, so none is applied here.
/// </summary>
[Route("api/admin/rooms")]
public sealed class RoomsController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    /// <summary>Legacy redirect target after a room is saved or rejected.</summary>
    private const string AdminRoomsUrl = "/admin/rooms";

    /// <summary>Legacy flash message stored by <c>RedirectWithSuccess</c>.</summary>
    private const string RoomSavedMessage = "Room saved";

    /// <summary>Message returned for unexpected failures while saving a room.</summary>
    private const string UnexpectedErrorMessage = "An unexpected error occurred while saving the room.";

    // NEW ATTRIBUTES GO HERE

    private readonly IMasterDataService _masterDataService;
    private readonly ILogger<RoomsController> _logger;

    /// <summary>
    /// Initializes the controller with the master data use case and logger resolved through dependency injection.
    /// </summary>
    /// <param name="masterDataService">Hotel reference data maintenance use case.</param>
    /// <param name="logger">Logger used to record unexpected failures.</param>
    public RoomsController(IMasterDataService masterDataService, ILogger<RoomsController> logger)
    {
        _masterDataService = masterDataService ?? throw new ArgumentNullException(nameof(masterDataService));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    /// <summary>
    /// Create or update a room.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.SaveRoom</c> (<c>[HttpPost] [Route("admin/rooms")]</c>).
    /// When <c>room_id</c> is provided and matches an existing room, that room is updated; a missing, non-numeric or
    /// unknown <c>room_id</c> creates a new room. <c>room_type_id</c> must reference an existing room type,
    /// <c>floor</c> must be an integer and <c>room_status</c> is parsed case-sensitively against the <c>RoomStatus</c> enum.
    /// On success the client is redirected to <c>/admin/rooms</c> with the flash message <c>Room saved</c>.
    /// </remarks>
    /// <response code="302">Room saved successfully. Redirects to <c>/admin/rooms</c>.</response>
    /// <response code="400">Validation failure (missing or unknown room type, non-integer floor, or missing or invalid room status).</response>
    /// <response code="500">Unexpected internal error while saving the room.</response>
    [HttpPost]
    [Consumes("application/x-www-form-urlencoded")]
    [ProducesResponseType(StatusCodes.Status302Found)]
    [ProducesResponseType(typeof(SaveRoomErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(typeof(SaveRoomErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> SaveRoom(
        [FromForm] SaveRoomRequest request,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: long? id = FormLong("room_id"); long roomTypeId = FormLong("room_type_id").Value;
            // Legacy: entity.RoomNumber = Form("room_number"); entity.Floor = int.Parse(Form("floor"));
            // Legacy: entity.RoomStatus = StatusCodec.ParseRoom(Form("room_status"));
            var command = new SaveRoomCommand(
                FormLong("room_id"),
                FormLong("room_type_id"),
                Form("room_number"),
                Form("floor"),
                Form("room_status"));

            // Legacy: App.MasterData.SaveRoom(entity) (lookups, validation and save are performed by the use case).
            await _masterDataService.SaveRoomFromCommandAsync(command, cancellationToken);

            // Legacy: return RedirectWithSuccess("/admin/rooms", "Room saved");
            return RedirectWithSuccess(AdminRoomsUrl, RoomSavedMessage);
        }
        catch (Exception ex) when (ex is ValidationException || ex is InvalidStateException)
        {
            // Legacy: CatchDesk(ex, "/admin/rooms") handled ValidationException and InvalidStateException.
            // The API contract returns them as HTTP 400 with the message and fallback URL.
            return BadRequest(new SaveRoomErrorResponse(ex.Message, AdminRoomsUrl));
        }
        catch (Exception ex)
        {
            // Legacy: CatchDesk rethrew any other exception. The API contract returns it as HTTP 500 and logs it.
            _logger.LogError(ex, "Unexpected error while saving room {RoomId}.", request.RoomId);
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new SaveRoomErrorResponse(UnexpectedErrorMessage, AdminRoomsUrl));
        }
    }

    /// <summary>
    /// Get rooms for administration.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.Rooms</c> (<c>[HttpGet] [Route("admin/rooms")]</c>).
    /// Legacy assigned <c>ViewBag.items</c> (all rooms ordered by room number, each with its room type),
    /// <c>ViewBag.roomTypes</c> (all room types ordered by room type identifier) and <c>ViewBag.statuses</c>
    /// (<c>Enum.GetNames(RoomStatus)</c>) and returned the <c>Rooms</c> view. Migrated: the same three values are
    /// returned as JSON. The action takes no input and performs no write operations. No authentication or role check
    /// is applied, matching the legacy action. No exception handling is added, so unexpected failures propagate to the
    /// global error handler (legacy behaviour: no try/catch).
    /// </remarks>
    /// <response code="200">Rooms, room types and room status names retrieved successfully.</response>
    /// <response code="500">Internal server error while reading rooms or room types from the data store.</response>
    [HttpGet]
    [ProducesResponseType(typeof(AdminRoomsResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> GetRooms(CancellationToken cancellationToken)
    {
        // Legacy: ViewBag.items = App.MasterData.ListRooms();
        var rooms = await _masterDataService.ListRoomsWithRoomTypeAsync(cancellationToken);

        // Legacy: ViewBag.roomTypes = App.MasterData.ListRoomTypes();
        var roomTypes = await _masterDataService.ListRoomTypesAsync(cancellationToken);

        // Legacy: ViewBag.statuses = Enum.GetNames(typeof(RoomStatus));
        var statuses = Enum.GetNames<RoomStatus>();

        // Legacy: return View("Rooms"). Migrated: the three values are returned as JSON.
        var body = new AdminRoomsResponse(
            rooms.Select(room => ToAdminRoomResponse(room)).ToList(),
            roomTypes.Select(roomType => ToRoomTypeResponse(roomType)).ToList(),
            statuses);

        return Ok(body);
    }

    /// <summary>
    /// Maps a room entity (with its room type loaded) to the admin room item contract.
    /// Legacy serialized the <c>Room</c> entity: <c>roomStatus</c> is the <c>RoomStatus</c> getter parsed from the
    /// persisted <c>RoomStatusCode</c> through <c>StatusCodec</c> (via <see cref="RoomMapper"/>).
    /// </summary>
    private static AdminRoomResponse ToAdminRoomResponse(Room room)
    {
        RoomTypeDto roomType = RoomTypeMapper.ToDto(room.RoomType);

        return new AdminRoomResponse(
            room.RoomId,
            roomType.RoomTypeId,
            ToRoomTypeResponse(roomType),
            room.RoomNumber,
            room.Floor,
            room.RoomStatusCode,
            RoomMapper.ToDto(room).RoomStatus.ToString());
    }

    /// <summary>
    /// Maps the application room type DTO to the room type response contract.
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

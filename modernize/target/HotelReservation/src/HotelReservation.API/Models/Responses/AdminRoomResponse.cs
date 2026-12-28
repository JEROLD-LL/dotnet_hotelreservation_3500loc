// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Room item returned by the admin rooms endpoint (schema <c>AdminRoom</c>, migrated from the legacy <c>Room</c> entity
/// serialized into <c>ViewBag.items</c>).
/// </summary>
/// <param name="RoomId">Identifier of the room.</param>
/// <param name="RoomTypeId">Identifier of the room type the room belongs to.</param>
/// <param name="RoomType">Room type of the room, including its details.</param>
/// <param name="RoomNumber">Room number.</param>
/// <param name="Floor">Floor the room is located on.</param>
/// <param name="RoomStatusCode">Persisted room status code, e.g. AVAILABLE or MAINTENANCE.</param>
/// <param name="RoomStatus">Room status name, e.g. AVAILABLE or MAINTENANCE.</param>
public sealed record AdminRoomResponse(
    long RoomId,
    long RoomTypeId,
    RoomTypeResponse RoomType,
    string RoomNumber,
    int Floor,
    string RoomStatusCode,
    string RoomStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES WILL BE ADDED HERE

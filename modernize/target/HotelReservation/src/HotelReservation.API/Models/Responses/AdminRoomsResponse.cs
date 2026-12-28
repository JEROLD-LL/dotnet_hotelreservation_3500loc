// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Response of the admin rooms endpoint (migrated from the legacy <c>AdminController.Rooms</c> ViewBag values:
/// <c>items</c>, <c>roomTypes</c> and <c>statuses</c>).
/// </summary>
/// <param name="Items">All rooms ordered by room number, each including its room type.</param>
/// <param name="RoomTypes">All room types ordered by room type identifier.</param>
/// <param name="Statuses">Names of the valid room statuses (<c>RoomStatus</c> enum).</param>
public sealed record AdminRoomsResponse(
    IReadOnlyList<AdminRoomResponse> Items,
    IReadOnlyList<RoomTypeResponse> RoomTypes,
    IReadOnlyList<string> Statuses)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES WILL BE ADDED HERE

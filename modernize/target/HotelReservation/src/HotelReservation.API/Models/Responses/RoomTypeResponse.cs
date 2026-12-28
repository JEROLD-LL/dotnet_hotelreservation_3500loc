// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Room type representation returned by the room type maintenance endpoint (schema <c>RoomType</c>).
/// </summary>
/// <param name="RoomTypeId">Identifier of the room type.</param>
/// <param name="Name">Display name of the room type.</param>
/// <param name="Description">Description of the room type.</param>
/// <param name="Capacity">Guest capacity of the room type.</param>
/// <param name="BaseRate">Base nightly rate of the room type.</param>
public sealed record RoomTypeResponse(
    long RoomTypeId,
    string Name,
    string Description,
    int Capacity,
    decimal BaseRate)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

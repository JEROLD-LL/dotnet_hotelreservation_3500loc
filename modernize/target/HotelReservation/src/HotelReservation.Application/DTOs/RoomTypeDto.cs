// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Room type data (migrated from legacy <c>Domain/RoomType.cs</c>).
/// </summary>
/// <param name="RoomTypeId">Identifier of the room type (legacy column "room_type_id").</param>
/// <param name="Name">Display name of the room type.</param>
/// <param name="Description">Description of the room type.</param>
/// <param name="Capacity">Maximum number of guests.</param>
/// <param name="BaseRate">Base nightly rate.</param>
public sealed record RoomTypeDto(
    long RoomTypeId,
    string Name,
    string Description,
    int Capacity,
    decimal BaseRate)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

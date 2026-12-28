// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Room data with status (migrated from legacy <c>Domain/Room.cs</c>).
/// </summary>
/// <param name="RoomId">Identifier of the room (legacy column "room_id").</param>
/// <param name="RoomNumber">Room number.</param>
/// <param name="Floor">Floor the room is located on.</param>
/// <param name="RoomStatus">Current room status (AVAILABLE, OCCUPIED, MAINTENANCE).</param>
public sealed record RoomDto(
    long RoomId,
    string RoomNumber,
    int Floor,
    RoomStatus RoomStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

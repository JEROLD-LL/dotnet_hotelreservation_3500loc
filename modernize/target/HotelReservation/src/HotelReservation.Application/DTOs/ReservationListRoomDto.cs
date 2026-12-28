// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Room data embedded in a reservation list item, with the loaded room type
/// (migrated from legacy <c>Domain/Room.cs</c> and its <c>Include("Room.RoomType")</c> navigation).
/// </summary>
/// <param name="RoomId">Identifier of the room (legacy column "room_id").</param>
/// <param name="RoomTypeId">Identifier of the room type the room belongs to (legacy column "room_type_id").</param>
/// <param name="RoomType">Room type loaded with the room.</param>
/// <param name="RoomNumber">Room number.</param>
/// <param name="Floor">Floor the room is located on.</param>
/// <param name="RoomStatus">Current room status (AVAILABLE, OCCUPIED, MAINTENANCE).</param>
public sealed record ReservationListRoomDto(
    long RoomId,
    long RoomTypeId,
    RoomTypeDto RoomType,
    string RoomNumber,
    int Floor,
    RoomStatus RoomStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

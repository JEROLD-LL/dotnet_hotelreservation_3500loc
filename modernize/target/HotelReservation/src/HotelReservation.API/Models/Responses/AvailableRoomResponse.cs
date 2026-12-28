// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Enums;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Free room returned by the availability endpoint (legacy <c>List&lt;Room&gt;</c> item of <c>HotelApiController.Availability</c>).
/// </summary>
/// <param name="RoomId">Identifier of the room (<c>roomId</c>).</param>
/// <param name="RoomTypeId">Identifier of the room type the room belongs to (<c>roomTypeId</c>).</param>
/// <param name="RoomType">Room type of the room (<c>roomType</c>).</param>
/// <param name="RoomNumber">Room number (<c>roomNumber</c>).</param>
/// <param name="Floor">Floor the room is located on (<c>floor</c>).</param>
/// <param name="RoomStatusCode">Persisted room status code, e.g. AVAILABLE or OCCUPIED (<c>roomStatusCode</c>).</param>
/// <param name="RoomStatus">Room status enum value serialized as its name (<c>roomStatus</c>).</param>
public sealed record AvailableRoomResponse(
    long RoomId,
    long RoomTypeId,
    RoomTypeResponse RoomType,
    string RoomNumber,
    int Floor,
    string RoomStatusCode,
    RoomStatus RoomStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

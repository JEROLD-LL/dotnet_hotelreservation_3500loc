// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Room summary embedded in <see cref="ReservationResponse"/> (legacy <c>Room</c> of the reservation).
/// </summary>
/// <param name="RoomId">Identifier of the room (<c>room_id</c>).</param>
/// <param name="RoomNumber">Room number (<c>room_number</c>).</param>
/// <param name="RoomStatus">Current room status, e.g. AVAILABLE, OCCUPIED or MAINTENANCE (<c>room_status</c>).</param>
public sealed record RoomSummaryResponse(
    [property: JsonPropertyName("room_id")] long RoomId,
    [property: JsonPropertyName("room_number")] string RoomNumber,
    [property: JsonPropertyName("room_status")] string RoomStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Domain.Entities;

/// <summary>
/// Room entity (legacy table "Room", legacy <c>Domain/Room.cs</c>).
/// Persistence mapping lives in Infrastructure, not in the Domain layer.
/// </summary>
public class Room
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Primary key (legacy column "room_id").
    /// </summary>
    public long RoomId { get; set; }

    /// <summary>
    /// Navigation to the room type (legacy virtual property <c>RoomType</c>, loaded by <c>Include("Room.RoomType")</c>).
    /// The room type foreign key (legacy column "room_type_id") is resolved through this navigation.
    /// </summary>
    public RoomType RoomType { get; set; } = new();

    /// <summary>
    /// Room number (legacy column "room_number", required, max length 20).
    /// </summary>
    public string RoomNumber { get; set; } = string.Empty;

    /// <summary>
    /// Floor the room is located on (legacy column "floor").
    /// </summary>
    public int Floor { get; set; }

    /// <summary>
    /// Persisted room status code (legacy column "room_status", required, max length 32).
    /// </summary>
    public string RoomStatusCode { get; set; } = string.Empty;

    // NEW METHODS GO HERE
}

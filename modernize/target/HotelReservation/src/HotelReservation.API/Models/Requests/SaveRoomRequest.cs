// NEW IMPORTS WILL BE ADDED HERE
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Models.Requests;

/// <summary>
/// Create or update payload for a room, submitted as <c>application/x-www-form-urlencoded</c>.
/// Equivalent of the legacy <c>AdminController.SaveRoom</c> form fields <c>room_id</c>, <c>room_type_id</c>,
/// <c>room_number</c>, <c>floor</c> and <c>room_status</c>.
/// The values are kept as text so that the legacy parsing rules apply unchanged: a missing, empty or non-numeric
/// <c>room_id</c> creates a new room, while a non-integer <c>floor</c> or an unknown <c>room_status</c> is reported as a validation failure.
/// </summary>
public sealed class SaveRoomRequest
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Identifier of an existing room to update (legacy <c>room_id</c>). Missing, non-numeric or unknown identifiers create a new room.
    /// </summary>
    [FromForm(Name = "room_id")]
    public string? RoomId { get; init; }

    /// <summary>
    /// Identifier of the room type the room belongs to (legacy <c>room_type_id</c>). Must reference an existing room type.
    /// </summary>
    [FromForm(Name = "room_type_id")]
    public string? RoomTypeId { get; init; }

    /// <summary>
    /// Room number (legacy <c>room_number</c>).
    /// </summary>
    [FromForm(Name = "room_number")]
    public string? RoomNumber { get; init; }

    /// <summary>
    /// Floor the room is located on (legacy <c>floor</c>). Must be an integer.
    /// </summary>
    [FromForm(Name = "floor")]
    public string? Floor { get; init; }

    /// <summary>
    /// Room status name (legacy <c>room_status</c>), parsed case-sensitively against the <c>RoomStatus</c> enum
    /// (for example <c>AVAILABLE</c>, <c>OCCUPIED</c>, <c>MAINTENANCE</c>).
    /// </summary>
    [FromForm(Name = "room_status")]
    public string? RoomStatus { get; init; }

    // NEW METHODS GO HERE
}

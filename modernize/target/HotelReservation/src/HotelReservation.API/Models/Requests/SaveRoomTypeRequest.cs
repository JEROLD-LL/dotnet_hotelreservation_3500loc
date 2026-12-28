// NEW IMPORTS WILL BE ADDED HERE
using System.ComponentModel.DataAnnotations;

namespace HotelReservation.API.Models.Requests;

/// <summary>
/// Create or update payload for a room type, submitted as JSON.
/// Equivalent of the legacy <c>AdminController.SaveRoomType</c> form fields <c>room_type_id</c>, <c>name</c>,
/// <c>description</c>, <c>capacity</c> and <c>base_rate</c>.
/// Data annotations enforce presence and length rules at the HTTP boundary. The business rules
/// (capacity at least 1, base rate not negative) are enforced by the application use case, so they keep their legacy messages.
/// </summary>
public sealed class SaveRoomTypeRequest
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Identifier of an existing room type to update (legacy <c>room_type_id</c>). Omit to create a new room type.
    /// </summary>
    public long? RoomTypeId { get; init; }

    /// <summary>
    /// Display name of the room type (legacy <c>name</c>, required column, maximum 120 characters).
    /// </summary>
    [Required(AllowEmptyStrings = false)]
    [StringLength(120)]
    public string Name { get; init; } = string.Empty;

    /// <summary>
    /// Free-text description of the room type (legacy <c>description</c>, required column, maximum 500 characters).
    /// </summary>
    [Required(AllowEmptyStrings = false)]
    [StringLength(500)]
    public string Description { get; init; } = string.Empty;

    /// <summary>
    /// Guest capacity of the room type (legacy <c>capacity</c>). Required; must be at least 1 (business rule).
    /// </summary>
    [Required]
    public int? Capacity { get; init; }

    /// <summary>
    /// Base nightly rate of the room type (legacy <c>base_rate</c>). Required; must be zero or greater (business rule).
    /// </summary>
    [Required]
    public decimal? BaseRate { get; init; }

    // NEW METHODS GO HERE
}

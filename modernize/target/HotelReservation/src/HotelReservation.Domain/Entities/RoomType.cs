// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Domain.Entities;

/// <summary>
/// Room type entity (legacy table "RoomType", legacy <c>Domain/RoomType.cs</c>).
/// Persistence mapping lives in Infrastructure, not in the Domain layer.
/// </summary>
public class RoomType
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Primary key (legacy column "room_type_id").
    /// </summary>
    public long RoomTypeId { get; set; }

    /// <summary>
    /// Display name (legacy column "name", required, max length 120).
    /// </summary>
    public string Name { get; set; } = string.Empty;

    /// <summary>
    /// Description (legacy column "description", required, max length 500).
    /// </summary>
    public string Description { get; set; } = string.Empty;

    /// <summary>
    /// Maximum number of guests (legacy column "capacity").
    /// </summary>
    public int Capacity { get; set; }

    /// <summary>
    /// Base nightly rate (legacy column "base_rate").
    /// </summary>
    public decimal BaseRate { get; set; }

    // NEW METHODS GO HERE
}

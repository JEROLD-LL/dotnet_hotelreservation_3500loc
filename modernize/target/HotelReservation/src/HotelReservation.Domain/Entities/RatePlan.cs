// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Domain.Entities;

/// <summary>
/// Rate plan entity (legacy table "RatePlan", legacy <c>Domain/RatePlan.cs</c>).
/// Persistence mapping lives in Infrastructure, not in the Domain layer.
/// </summary>
public class RatePlan
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Primary key (legacy column "rate_plan_id").
    /// </summary>
    public long RatePlanId { get; set; }

    /// <summary>
    /// Foreign key to the room type (legacy column "room_type_id").
    /// </summary>
    public long RoomTypeId { get; set; }

    /// <summary>
    /// Navigation to the room type (legacy virtual property <c>RoomType</c>, loaded by <c>Include("RoomType")</c>).
    /// </summary>
    public RoomType RoomType { get; set; } = new();

    /// <summary>
    /// Display name (legacy column "name", required, max length 120).
    /// </summary>
    public string Name { get; set; } = string.Empty;

    /// <summary>
    /// Description (legacy column "description", required, max length 500).
    /// </summary>
    public string Description { get; set; } = string.Empty;

    /// <summary>
    /// Discount percentage applied to the nightly price (legacy column "discount_percentage").
    /// </summary>
    public decimal DiscountPercentage { get; set; }

    // NEW METHODS GO HERE
}

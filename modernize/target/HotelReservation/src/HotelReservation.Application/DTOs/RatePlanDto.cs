// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Rate plan data including the loaded room type (migrated from legacy <c>Domain/RatePlan.cs</c>).
/// </summary>
/// <param name="RatePlanId">Identifier of the rate plan (legacy column "rate_plan_id").</param>
/// <param name="RoomTypeId">Identifier of the room type the plan belongs to.</param>
/// <param name="Name">Display name of the rate plan.</param>
/// <param name="Description">Description of the rate plan.</param>
/// <param name="DiscountPercentage">Discount percentage applied to the nightly price.</param>
/// <param name="RoomType">Room type loaded with the rate plan (legacy <c>Include("RoomType")</c>).</param>
public sealed record RatePlanDto(
    long RatePlanId,
    long RoomTypeId,
    string Name,
    string Description,
    decimal DiscountPercentage,
    RoomTypeDto RoomType)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

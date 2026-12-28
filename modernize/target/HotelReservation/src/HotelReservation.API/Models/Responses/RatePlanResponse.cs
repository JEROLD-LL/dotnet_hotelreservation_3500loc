// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Rate plan returned by the rate plan admin endpoint, including its related room type
/// (migrated from the legacy <c>RatePlans</c> view item; <c>RatePlan</c> with <c>Include("RoomType")</c>).
/// </summary>
/// <param name="RatePlanId">Identifier of the rate plan.</param>
/// <param name="RoomTypeId">Identifier of the room type the plan belongs to.</param>
/// <param name="RoomType">Related room type.</param>
/// <param name="Name">Display name of the rate plan.</param>
/// <param name="Description">Description of the rate plan.</param>
/// <param name="DiscountPercentage">Discount percentage applied to the nightly price.</param>
public sealed record RatePlanResponse(
    long RatePlanId,
    long RoomTypeId,
    RoomTypeResponse RoomType,
    string Name,
    string Description,
    decimal DiscountPercentage)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Rate plan data embedded in a reservation list item (migrated from legacy <c>Domain/RatePlan.cs</c>
/// as loaded by <c>ReservationRepository.FindAll</c> with <c>Include("RatePlan")</c>).
/// </summary>
/// <param name="RatePlanId">Identifier of the rate plan (legacy column "rate_plan_id").</param>
/// <param name="RoomTypeId">Identifier of the room type the plan belongs to.</param>
/// <param name="Name">Display name of the rate plan.</param>
/// <param name="Description">Description of the rate plan.</param>
/// <param name="DiscountPercentage">Discount percentage applied to the nightly price.</param>
public sealed record ReservationListRatePlanDto(
    long RatePlanId,
    long RoomTypeId,
    string Name,
    string Description,
    decimal DiscountPercentage)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Command carrying the rate plan values submitted by the caller (legacy <c>AdminController.SaveRatePlan</c> form fields).
/// Identifiers are kept as the values read through the legacy FormLong helper, and the discount is kept as the raw
/// submitted text so that it is parsed by the use case in the same order as the legacy action
/// (rate plan lookup first, then room type lookup, then name and description, then discount).
/// </summary>
/// <param name="RatePlanId">Identifier of the rate plan to update, or null to create a new rate plan (legacy <c>rate_plan_id</c> read through FormLong).</param>
/// <param name="RoomTypeId">Identifier of the room type (legacy <c>room_type_id</c> read through FormLong).</param>
/// <param name="Name">Rate plan name (legacy <c>name</c>).</param>
/// <param name="Description">Rate plan description (legacy <c>description</c>).</param>
/// <param name="DiscountPercentage">Raw discount text (legacy <c>discount_percentage</c>, parsed as a decimal).</param>
public sealed record SaveRatePlanCommand(
    long? RatePlanId,
    long? RoomTypeId,
    string? Name,
    string? Description,
    string? DiscountPercentage)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

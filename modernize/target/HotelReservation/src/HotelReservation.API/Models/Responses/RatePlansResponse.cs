// NEW IMPORTS WILL BE ADDED HERE
using System.Collections.Generic;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Response body of the rate plan admin page endpoint: every rate plan together with every room type
/// (migrated from the legacy <c>AdminController.RatePlans</c> view data <c>ViewBag.items</c> and <c>ViewBag.roomTypes</c>).
/// </summary>
/// <param name="Items">Rate plans ordered by rate plan identifier ascending (empty when none exist).</param>
/// <param name="RoomTypes">Room types ordered by room type identifier ascending (empty when none exist).</param>
public sealed record RatePlansResponse(
    IReadOnlyList<RatePlanResponse> Items,
    IReadOnlyList<RoomTypeResponse> RoomTypes)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW IMPORTS WILL BE ADDED HERE
using System.Collections.Generic;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Response body of the seasonal rate list endpoint: every seasonal rate window together with every room type.
/// </summary>
/// <param name="Items">Seasonal rate windows ordered by start date ascending (empty when none exist).</param>
/// <param name="RoomTypes">Room types ordered by room type identifier ascending (empty when none exist).</param>
public sealed record SeasonalRatesResponse(
    IReadOnlyList<SeasonalRateResponse> Items,
    IReadOnlyList<RoomTypeResponse> RoomTypes)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

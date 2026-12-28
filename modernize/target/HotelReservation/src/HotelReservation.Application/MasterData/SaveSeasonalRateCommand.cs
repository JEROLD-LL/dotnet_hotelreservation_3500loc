// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Command carrying the seasonal rate values submitted by the caller (legacy <c>AdminController.SaveSeasonal</c> form fields).
/// Dates are calendar dates; the time component must already be removed (legacy <c>FormDate</c> returned <c>DateTime.Date</c>).
/// </summary>
/// <param name="SeasonalRateId">Identifier of the seasonal rate to update, or null to create a new one (legacy <c>seasonal_rate_id</c>).</param>
/// <param name="RoomTypeId">Identifier of the room type (legacy <c>room_type_id</c>).</param>
/// <param name="StartDate">First date (inclusive) of the seasonal window (legacy <c>start_date</c>).</param>
/// <param name="EndDate">Last date (inclusive) of the seasonal window (legacy <c>end_date</c>).</param>
/// <param name="RateMultiplier">Nightly multiplier of the seasonal window (legacy <c>rate_multiplier</c>).</param>
public sealed record SaveSeasonalRateCommand(
    long? SeasonalRateId,
    long RoomTypeId,
    DateTime StartDate,
    DateTime EndDate,
    decimal RateMultiplier)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

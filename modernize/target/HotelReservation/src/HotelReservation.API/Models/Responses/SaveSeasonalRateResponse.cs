// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Success body of the save seasonal rate endpoint. The <c>Message</c> carries the legacy success text
/// <c>SeasonalRate saved</c>.
/// </summary>
/// <param name="Message">Legacy success message.</param>
/// <param name="SeasonalRate">The saved seasonal rate.</param>
public sealed record SaveSeasonalRateResponse(
    string Message,
    SeasonalRateResponse SeasonalRate)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

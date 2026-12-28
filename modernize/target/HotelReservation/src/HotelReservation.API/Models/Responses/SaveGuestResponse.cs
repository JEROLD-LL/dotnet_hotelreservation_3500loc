// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Success body of the save guest endpoint. The <c>Message</c> carries the legacy success text <c>Guest saved</c>.
/// </summary>
/// <param name="Message">Legacy success message.</param>
/// <param name="Guest">The saved guest.</param>
public sealed record SaveGuestResponse(
    string Message,
    GuestResponse Guest)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

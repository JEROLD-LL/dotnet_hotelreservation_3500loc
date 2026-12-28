// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body for the save room type endpoint, shaped as <c>{ "message": ... }</c>.
/// Returned for validation failures (HTTP 400) and unexpected internal errors (HTTP 500).
/// </summary>
/// <param name="Message">Human-readable reason for the failure.</param>
public sealed record SaveRoomTypeErrorResponse(
    string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

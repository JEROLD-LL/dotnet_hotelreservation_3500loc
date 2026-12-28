// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body for the guest directory endpoint (GET /api/admin/guests), shaped as <c>{ "message": ..., "status": ... }</c>.
/// Returned for unexpected internal errors while reading guests from the data store (HTTP 500).
/// </summary>
/// <param name="Message">Human-readable reason for the failure.</param>
/// <param name="Status">HTTP status code of the response.</param>
public sealed record GuestListErrorResponse(
    string Message,
    int Status)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

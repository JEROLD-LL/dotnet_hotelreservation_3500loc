// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body for the save user endpoint, shaped as <c>{ "status": ..., "message": ... }</c> as defined by the API contract.
/// Returned for validation or business rule failures (HTTP 400) and unexpected internal errors (HTTP 500).
/// </summary>
/// <param name="Status">HTTP status code of the response.</param>
/// <param name="Message">Human-readable reason for the failure.</param>
public sealed record SaveUserErrorResponse(
    int Status,
    string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

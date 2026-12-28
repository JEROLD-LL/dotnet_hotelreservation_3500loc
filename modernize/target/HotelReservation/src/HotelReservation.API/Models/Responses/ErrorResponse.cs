// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body for handled business failures (HTTP 400), shaped as <c>{ "statusCode": ..., "message": ... }</c>.
/// </summary>
/// <param name="StatusCode">HTTP status code of the response.</param>
/// <param name="Message">Human-readable reason for the failure.</param>
public sealed record ErrorResponse(
    int StatusCode,
    string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

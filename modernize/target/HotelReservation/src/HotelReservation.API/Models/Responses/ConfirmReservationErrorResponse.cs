// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body returned by the confirm reservation endpoint for HTTP 400 (reservation not found),
/// HTTP 409 (invalid state transition) and HTTP 500 (unhandled error).
/// Shape: <c>{ "status": ..., "error": ..., "message": ... }</c> as defined by the API contract.
/// </summary>
/// <param name="Status">HTTP status code of the response.</param>
/// <param name="Error">Reason phrase, for example <c>Bad Request</c>, <c>Conflict</c> or <c>Internal Server Error</c>.</param>
/// <param name="Message">Human-readable reason for the failure.</param>
public sealed record ConfirmReservationErrorResponse(
    int Status,
    string Error,
    string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

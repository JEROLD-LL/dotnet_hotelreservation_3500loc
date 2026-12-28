// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body returned by the record-payment endpoint for HTTP 400 (billing rule failure) and HTTP 500 (unhandled error).
/// Shape: <c>{ "status": ..., "error": ..., "message": ... }</c> as defined by the API contract.
/// </summary>
/// <param name="Status">HTTP status code of the response.</param>
/// <param name="Error">Error type or name, for example <c>ValidationException</c> or <c>InternalServerError</c>.</param>
/// <param name="Message">Human-readable reason for the failure.</param>
public sealed record RecordPaymentErrorResponse(
    int Status,
    string Error,
    string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

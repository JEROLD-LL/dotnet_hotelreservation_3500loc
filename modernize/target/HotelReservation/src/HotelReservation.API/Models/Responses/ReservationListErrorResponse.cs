// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body of the list reservations endpoint (HTTP 500), shaped as
/// <c>{ "status": 500, "error": "Internal Server Error", "message": "An unexpected error occurred." }</c>
/// as defined by the reservations collection API specification.
/// </summary>
/// <param name="Status">HTTP status code of the response.</param>
/// <param name="Error">Reason phrase of the HTTP status code.</param>
/// <param name="Message">Human-readable description of the failure.</param>
public sealed record ReservationListErrorResponse(
    int Status,
    string Error,
    string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Standard error body returned by the API (mapped from ProblemDetails for 401 and 500 responses).
/// </summary>
/// <param name="Error">Machine-readable error code, e.g. <c>unauthorized</c>.</param>
/// <param name="Message">Human-readable error message.</param>
public sealed record ApiErrorResponse(string Error, string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

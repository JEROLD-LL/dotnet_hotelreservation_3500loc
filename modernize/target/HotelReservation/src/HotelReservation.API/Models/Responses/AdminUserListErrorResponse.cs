// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body for the admin users list endpoint (GET /api/admin/users), shaped as <c>{ "message": ... }</c>.
/// Returned for unexpected internal errors while reading staff users from the data store (HTTP 500).
/// </summary>
/// <param name="Message">Human-readable reason for the failure.</param>
public sealed record AdminUserListErrorResponse(
    string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES WILL BE ADDED HERE

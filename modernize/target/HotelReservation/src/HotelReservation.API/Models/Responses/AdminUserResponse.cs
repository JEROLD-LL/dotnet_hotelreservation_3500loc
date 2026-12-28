// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Staff user item returned by the admin users endpoint (GET /api/admin/users).
/// The password hash is never part of this response.
/// </summary>
/// <param name="UserId">Identifier of the user.</param>
/// <param name="Username">Login name of the user.</param>
/// <param name="DisplayName">Name shown in the user interface.</param>
/// <param name="UserRole">Role name of the user (ADMIN, MANAGER or USER).</param>
/// <param name="Active">Active flag of the user account.</param>
public sealed record AdminUserResponse(
    int UserId,
    string Username,
    string DisplayName,
    string UserRole,
    bool Active)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES WILL BE ADDED HERE

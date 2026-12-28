// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Sanitized data of the user held in the current session (legacy <c>User</c> without the password hash).
/// The password hash is never exposed through this DTO.
/// </summary>
/// <param name="UserId">Identifier of the user (legacy column "id").</param>
/// <param name="Username">Login name of the user.</param>
/// <param name="DisplayName">Name shown in the user interface.</param>
/// <param name="UserRoleCode">Role code of the user (ADMIN, MANAGER, USER).</param>
/// <param name="Active">Active flag of the user account.</param>
public sealed record UserDto(
    int UserId,
    string Username,
    string DisplayName,
    string UserRoleCode,
    bool Active)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

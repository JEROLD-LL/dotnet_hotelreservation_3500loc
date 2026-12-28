// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Result of the staff user list use case (migrated from the legacy <c>UserAdminController.List</c> ViewBag values:
/// <c>items</c> from <c>App.Users.FindAll()</c> and <c>roles</c> from <c>System.Enum.GetNames(typeof(UserRole))</c>).
/// </summary>
/// <param name="Items">Sanitized staff users ordered by username (the password hash is never included).</param>
/// <param name="Roles">Names of the roles that can be assigned to a staff user (ADMIN, MANAGER, USER).</param>
public sealed record AdminUserListDto(
    IReadOnlyList<UserDto> Items,
    IReadOnlyList<string> Roles)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES WILL BE ADDED HERE

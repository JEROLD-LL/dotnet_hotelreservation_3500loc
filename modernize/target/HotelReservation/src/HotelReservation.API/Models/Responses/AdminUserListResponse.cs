// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Response of the admin users list endpoint (GET /api/admin/users).
/// Migrated from the legacy <c>UserAdminController.List</c> ViewBag values <c>items</c> and <c>roles</c>.
/// </summary>
/// <param name="Items">Staff users ordered by username. Empty when no staff users exist.</param>
/// <param name="Roles">Role names that can be assigned to a staff user (ADMIN, MANAGER, USER).</param>
public sealed record AdminUserListResponse(
    IReadOnlyList<AdminUserResponse> Items,
    IReadOnlyList<string> Roles)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES WILL BE ADDED HERE

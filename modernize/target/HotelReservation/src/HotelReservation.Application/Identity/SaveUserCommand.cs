// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Identity;

/// <summary>
/// Command for creating or updating a user (migrated from the form values read by the legacy
/// <c>UserAdminController.Save</c>). The values are passed as received; the use case applies the
/// same trimming, role parsing, password and new-user rules as the legacy code.
/// </summary>
/// <param name="UserId">Identifier of the user to update (legacy form field <c>user_id</c>); <c>null</c> for a new user.</param>
/// <param name="Username">Login name (legacy form field <c>username</c>).</param>
/// <param name="DisplayName">Display name (legacy form field <c>display_name</c>).</param>
/// <param name="UserRole">Role code text (legacy form field <c>user_role</c>).</param>
/// <param name="Active">Active flag (legacy form field <c>active</c>; present means active).</param>
/// <param name="Password">Plain-text password (legacy form field <c>password</c>); empty keeps the stored hash.</param>
public sealed record SaveUserCommand(
    long? UserId,
    string? Username,
    string? DisplayName,
    string? UserRole,
    bool Active,
    string? Password);

// NEW METHODS GO HERE

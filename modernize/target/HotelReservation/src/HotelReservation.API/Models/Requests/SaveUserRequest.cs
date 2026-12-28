// NEW IMPORTS WILL BE ADDED HERE
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Models.Requests;

/// <summary>
/// Create or update payload for a staff user, submitted as <c>application/x-www-form-urlencoded</c>.
/// Equivalent of the legacy <c>UserAdminController.Save</c> form fields <c>user_id</c>, <c>username</c>,
/// <c>display_name</c>, <c>user_role</c>, <c>active</c> and <c>password</c>.
/// The fields are bound as raw text so the legacy rules keep their exact behaviour: the application use case
/// trims values, parses the role, treats the <c>active</c> field as a presence flag, keeps the stored hash for a
/// blank password on update and raises the same validation messages. No data annotations are applied here,
/// because they would change the legacy error order and messages.
/// </summary>
public sealed class SaveUserRequest
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Identifier of an existing user to update (legacy <c>user_id</c>). Absent, blank, non-numeric or unknown values
    /// create a new user. The controller reads this value with the legacy <c>FormLong</c> rule.
    /// </summary>
    [FromForm(Name = "user_id")]
    public string? UserId { get; init; }

    /// <summary>
    /// Login name of the user (legacy <c>username</c>). Trimmed by the use case before it is stored.
    /// </summary>
    [FromForm(Name = "username")]
    public string? Username { get; init; }

    /// <summary>
    /// Display name of the user (legacy <c>display_name</c>). Trimmed by the use case before it is stored.
    /// </summary>
    [FromForm(Name = "display_name")]
    public string? DisplayName { get; init; }

    /// <summary>
    /// Role code (legacy <c>user_role</c>): one of <c>ADMIN</c>, <c>MANAGER</c> or <c>USER</c>.
    /// </summary>
    [FromForm(Name = "user_role")]
    public string? UserRole { get; init; }

    /// <summary>
    /// Checkbox-style active flag (legacy <c>active</c>). When the field is present in the form, whatever its value,
    /// the user is activated; when it is absent, the user is deactivated.
    /// </summary>
    [FromForm(Name = "active")]
    public string? Active { get; init; }

    /// <summary>
    /// Plain-text password (legacy <c>password</c>). Required for a new user; a blank value keeps the existing hash on update.
    /// </summary>
    [FromForm(Name = "password")]
    public string? Password { get; init; }

    // NEW METHODS GO HERE
}

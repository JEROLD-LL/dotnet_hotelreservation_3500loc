// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Enums;

namespace HotelReservation.Domain.Entities;

/// <summary>
/// User entity (legacy table "User"). Migrated members: <see cref="UserId"/>, <see cref="Username"/>,
/// <see cref="PasswordHash"/>, <see cref="DisplayName"/>, <see cref="UserRole"/>, <see cref="Active"/> and <see cref="IsActive"/>.
/// Persistence mapping lives in Infrastructure (UserConfiguration), not in the Domain layer.
/// </summary>
public class User
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Primary key (legacy column "user_id").
    /// </summary>
    public long UserId { get; set; }

    /// <summary>
    /// Login name (legacy column "username", required, max length 80).
    /// </summary>
    public string Username { get; set; } = string.Empty;

    /// <summary>
    /// Hashed password (legacy column "password_hash", required, max length 128).
    /// </summary>
    public string PasswordHash { get; set; } = string.Empty;

    /// <summary>
    /// Display name (legacy column "display_name", required, max length 120).
    /// </summary>
    public string DisplayName { get; set; } = string.Empty;

    /// <summary>
    /// Role of the user (legacy column "user_role", stored as the role code text, max length 32).
    /// </summary>
    public UserRole UserRole { get; set; }

    /// <summary>
    /// Active flag (legacy column "active").
    /// </summary>
    public bool Active { get; set; }

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns whether the user account is active.
    /// Migrated from legacy User.IsActive().
    /// </summary>
    /// <returns>True when the user is active; otherwise false.</returns>
    public bool IsActive()
    {
        return this.Active;
    }
}

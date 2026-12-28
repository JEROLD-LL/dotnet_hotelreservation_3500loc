namespace HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

/// <summary>
/// Application user roles. Values mirror the legacy <c>HotelReservation.Domain.UserRole</c> enum
/// so that role-based URL access rules stay identical after migration.
/// </summary>
public enum UserRole
{
    ADMIN,
    MANAGER,
    USER
}

// NEW ENUMS WILL BE ADDED HERE

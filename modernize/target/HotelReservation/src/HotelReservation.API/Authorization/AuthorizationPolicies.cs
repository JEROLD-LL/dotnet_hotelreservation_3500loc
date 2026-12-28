using HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Authorization;

/// <summary>
/// Authorization policy helpers. Replaces the path-based public-route rules of the legacy
/// LoginGateFilter (Web/LoginGateFilter.cs). Stateless and used internally by the API pipeline;
/// this class does not expose any HTTP endpoint.
/// </summary>
public static class AuthorizationPolicies
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Determines whether the request path is publicly accessible without authentication.
    /// Migrated from LoginGateFilter.IsPublic.
    /// </summary>
    /// <param name="path">The request path to evaluate (for example "/login" or "/css/site.css").</param>
    /// <returns>True when the path is one of the public routes; otherwise false.</returns>
    public static bool IsPublic(string path)
    {
        ArgumentNullException.ThrowIfNull(path);

        return path == "/login"
            || path == "/logout"
            || path == "/error"
            || path.StartsWith("/css/", StringComparison.Ordinal)
            || path.StartsWith("/js/", StringComparison.Ordinal)
            || path.StartsWith("/h2-console", StringComparison.Ordinal);
    }

    /// <summary>
    /// Determines whether a user with the given role may access the given path.
    /// Migrated from the legacy LoginGateFilter.RoleAllows with identical rules.
    /// </summary>
    /// <param name="path">Request path being checked.</param>
    /// <param name="role">Role of the current user.</param>
    /// <returns>True when the role is allowed to access the path; otherwise false.</returns>
    public static bool RoleAllows(string path, UserRole role)
    {
        if (path == "/" || path == "/logout" || path == "/forbidden" || path == "/help")
        {
            return true;
        }

        if (role == UserRole.ADMIN)
        {
            return path.StartsWith("/admin/rooms") || path.StartsWith("/admin/users");
        }

        if (role == UserRole.MANAGER)
        {
            return path.StartsWith("/admin/room-types")
                || path.StartsWith("/admin/rate-plans")
                || path.StartsWith("/admin/seasonal-rates");
        }

        if (role == UserRole.USER)
        {
            return path.StartsWith("/availability")
                || path.StartsWith("/reservations")
                || path.StartsWith("/admin/guests")
                || path.StartsWith("/invoices")
                || path.StartsWith("/api/");
        }

        return false;
    }

    // NEW METHODS GO HERE
}

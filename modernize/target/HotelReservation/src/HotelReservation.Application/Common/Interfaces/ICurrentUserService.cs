// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.Application.Common.Interfaces;

/// <summary>
/// Accessor for the user of the current request (replaces the legacy session value
/// <c>AuthService.SESSION_USER</c> read by <c>CurrentUserFilter</c>).
/// </summary>
public interface ICurrentUserService
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the sanitized user of the current request, or null when no user is authenticated.
    /// Read-only; no side effects.
    /// </summary>
    UserDto? GetCurrentUser();
}

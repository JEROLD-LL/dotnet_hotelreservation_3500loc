// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Identity;

/// <summary>
/// Contract for authentication operations
/// (migrated from the legacy <c>AuthService</c>).
/// </summary>
public interface IAuthService
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Ends the current authentication session.
    /// Legacy <c>AuthService.Logout()</c> has an empty body; the stateless JWT Bearer API
    /// keeps no server-side session, so this operation performs no work.
    /// Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    void Logout();
}

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Identity;

/// <summary>
/// Authentication service (migrated from the legacy <c>AuthService</c>).
/// Only the <c>Logout</c> operation is implemented here.
/// </summary>
public sealed class AuthService : IAuthService
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Ends the current authentication session.
    /// Legacy <c>AuthService.Logout()</c> has an empty body, so this method intentionally performs no work.
    /// The stateless JWT Bearer API has no server-side session to clear, and the operation is not exposed as an HTTP endpoint.
    /// </summary>
    public void Logout()
    {
    }
}

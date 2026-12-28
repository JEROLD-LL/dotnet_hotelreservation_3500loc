// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.Application.Identity;

/// <summary>
/// Contract for reading the session context of the current request
/// (migrated from the legacy <c>CurrentUserFilter.OnActionExecuting</c>).
/// </summary>
public interface ISessionContextService
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the current session user together with any pending flash messages.
    /// Read-only; no side effects.
    /// </summary>
    SessionContextDto GetSessionContext();
}

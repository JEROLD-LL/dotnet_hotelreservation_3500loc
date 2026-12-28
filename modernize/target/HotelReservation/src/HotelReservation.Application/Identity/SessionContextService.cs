// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.DTOs;

namespace HotelReservation.Application.Identity;

/// <summary>
/// Builds the session context (current user and flash messages) for the current request.
/// Migrated from the legacy <c>CurrentUserFilter.OnActionExecuting</c>, which set the ViewBag values
/// <c>currentUser</c>, <c>success</c> and <c>error</c>. The filter never blocks a request, so this service never throws
/// for a missing or anonymous session; it returns a null <c>CurrentUser</c> instead.
/// </summary>
public sealed class SessionContextService : ISessionContextService
{
    // NEW CONSTANTS GO HERE

    private readonly ICurrentUserService _currentUserService;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the service with the current user accessor resolved from DI.
    /// </summary>
    public SessionContextService(ICurrentUserService currentUserService)
    {
        _currentUserService = currentUserService ?? throw new ArgumentNullException(nameof(currentUserService));
    }

    /// <inheritdoc />
    public SessionContextDto GetSessionContext()
    {
        // Legacy: session[AuthService.SESSION_USER] as User (null when there is no session or no user).
        UserDto? currentUser = _currentUserService.GetCurrentUser();

        // Legacy: TempData["success"] and TempData["error"] are read once and then removed.
        // The stateless JWT API has no server-side TempData store, so no flash message is pending.
        string? success = null;
        string? error = null;

        return new SessionContextDto(currentUser, success, error);
    }

    // NEW METHODS GO HERE
}

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Session context returned by GET /session/current-user (migrated from the legacy
/// <c>CurrentUserFilter.OnActionExecuting</c> ViewBag values <c>currentUser</c>, <c>success</c> and <c>error</c>).
/// </summary>
/// <param name="CurrentUser">User held in the current session; null when no user is logged in.</param>
/// <param name="Success">Pending success flash message; null when none is pending.</param>
/// <param name="Error">Pending error flash message; null when none is pending.</param>
public sealed record SessionContextDto(
    UserDto? CurrentUser,
    string? Success,
    string? Error)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

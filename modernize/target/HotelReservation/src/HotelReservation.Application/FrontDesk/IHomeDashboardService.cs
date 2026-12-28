// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.Application.FrontDesk;

/// <summary>
/// Contract for the home dashboard (legacy <c>HomeController.Index</c>): selects the screen for the current caller's role
/// and loads the front-desk lists for anonymous and USER callers.
/// </summary>
public interface IHomeDashboardService
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the home dashboard for the current caller. Read-only; no side effects.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the data loading.</param>
    /// <returns>
    /// The <c>HomeAdmin</c> screen for ADMIN, the <c>HomeManager</c> screen for MANAGER, and the <c>Index</c> screen
    /// with room types, guests and reservations for anonymous and USER callers.
    /// </returns>
    Task<HomeDashboardDto> GetHomeDashboardAsync(CancellationToken cancellationToken);
}

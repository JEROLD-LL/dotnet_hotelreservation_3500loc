// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Common.Interfaces;

/// <summary>
/// Contract for resolving the hotel business date (migrated from legacy HotelReservation.Services.BusinessDateService).
/// </summary>
public interface IBusinessDateService
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns the current hotel business date, computed from the current UTC instant
    /// converted to the configured business time zone.
    /// </summary>
    /// <returns>The business-local calendar date (time component set to zero).</returns>
    DateTime Today();

    // NEW METHODS GO HERE
}

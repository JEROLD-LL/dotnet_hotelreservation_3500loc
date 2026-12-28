// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.Application.Pricing;

/// <summary>
/// Contract for reservation price calculation (from legacy <c>PricingEngine.CalculateReservationPrice</c>).
/// </summary>
public interface IPricingEngine
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Calculates the nightly rate and total amount of a stay for a room type and rate plan.
    /// Migrated from legacy <c>PricingEngine.CalculateReservationPrice</c>.
    /// </summary>
    /// <param name="roomTypeId">Identifier of the room type.</param>
    /// <param name="ratePlanId">Identifier of the rate plan.</param>
    /// <param name="checkInDate">Check-in date.</param>
    /// <param name="checkOutDate">Check-out date.</param>
    /// <param name="cancellationToken">Token used to cancel the calculation.</param>
    /// <returns>The price breakdown of the stay.</returns>
    Task<PriceBreakdownDto> CalculateReservationPriceAsync(
        long roomTypeId,
        long ratePlanId,
        DateTime checkInDate,
        DateTime checkOutDate,
        CancellationToken cancellationToken);
}

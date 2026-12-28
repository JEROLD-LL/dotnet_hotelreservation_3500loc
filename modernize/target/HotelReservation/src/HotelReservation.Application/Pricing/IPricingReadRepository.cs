// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Pricing;

/// <summary>
/// Read-side port for room type, rate plan and seasonal rate lookups
/// (migrated from the legacy <c>RatePlanRepository</c> query methods).
/// Implemented with Dapper in the Infrastructure layer.
/// </summary>
public interface IPricingReadRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns all seasonal rates, each with its room type loaded, ordered by start date.
    /// Migrated from legacy <c>SeasonalRateRepository.FindAll</c>
    /// (<c>db.SeasonalRates.Include("RoomType").OrderBy(s => s.StartDate).ToList()</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>All seasonal rates, including their room type, ordered by start date.</returns>
    Task<IReadOnlyList<SeasonalRate>> FindAllSeasonalRatesAsync(CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns all seasonal rates of a room type, each with its room type loaded,
    /// ordered by start date.
    /// Migrated from legacy <c>SeasonalRateRepository.FindByRoomTypeId</c>
    /// (<c>db.SeasonalRates.Include("RoomType").Where(RoomTypeId == roomTypeId).OrderBy(StartDate).ToList()</c>).
    /// </summary>
    /// <param name="roomTypeId">Identifier of the room type.</param>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>The seasonal rates of the room type, including their room type.</returns>
    Task<IReadOnlyList<SeasonalRate>> FindSeasonalRatesByRoomTypeIdAsync(long roomTypeId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns all rate plans of a room type, each with its room type loaded,
    /// ordered by rate plan identifier.
    /// Migrated from legacy <c>RatePlanRepository.FindByRoomTypeId</c>
    /// (<c>db.RatePlans.Include("RoomType").Where(RoomTypeId == roomTypeId).OrderBy(RatePlanId).ToList()</c>).
    /// </summary>
    /// <param name="roomTypeId">Identifier of the room type.</param>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>The rate plans of the room type, including their room type.</returns>
    Task<IReadOnlyList<RatePlan>> FindRatePlansByRoomTypeIdAsync(long roomTypeId, CancellationToken cancellationToken);
}

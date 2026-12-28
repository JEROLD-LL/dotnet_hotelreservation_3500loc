// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Write-side port for seasonal rate persistence used by hotel reference data maintenance.
/// Implemented with EF Core in the Infrastructure layer (migrated from the legacy <c>SeasonalRateRepository.Save</c>).
/// </summary>
public interface ISeasonalRateRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns the seasonal rate with the given identifier, with its room type loaded, or <c>null</c> when none exists.
    /// The entity is tracked so that a subsequent save updates it.
    /// Migrated from legacy <c>SeasonalRateRepository.FindById</c> (<c>db.SeasonalRates.Include("RoomType").FirstOrDefault(...)</c>).
    /// </summary>
    /// <param name="seasonalRateId">Identifier of the seasonal rate.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The seasonal rate including its room type, or <c>null</c>.</returns>
    Task<SeasonalRate?> FindByIdAsync(long seasonalRateId, CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Persists the seasonal rate. Adds the entity when its identifier is zero (new seasonal rate), then saves changes.
    /// Migrated from legacy <c>SeasonalRateRepository.Save</c>.
    /// </summary>
    /// <param name="entity">The seasonal rate to persist.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The persisted seasonal rate entity.</returns>
    Task<SeasonalRate> SaveAsync(SeasonalRate entity, CancellationToken cancellationToken);
}

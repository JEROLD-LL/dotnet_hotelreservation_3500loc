// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Write-side port for rate plan lookups used by the reservation workflow.
/// Implemented with EF Core in the Infrastructure layer.
/// </summary>
public interface IRatePlanRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns every rate plan ordered by its identifier, each with its room type loaded.
    /// Migrated from legacy <c>RatePlanRepository.FindAll</c> (<c>db.RatePlans.Include("RoomType").OrderBy(p => p.RatePlanId).ToList()</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>All rate plans ordered by <c>RatePlanId</c>.</returns>
    Task<List<RatePlan>> FindAllAsync(CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Persists a rate plan. A rate plan without a stored identifier (<c>RatePlanId == 0</c>) is added as a new record;
    /// the changes are then saved.
    /// Migrated from legacy <c>RatePlanRepository.Save</c> (<c>if (entity.RatePlanId == 0) db.RatePlans.Add(entity); db.SaveChanges(); return entity;</c>).
    /// </summary>
    /// <param name="entity">The rate plan to save.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The saved rate plan.</returns>
    Task<RatePlan> SaveAsync(RatePlan entity, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the rate plan with the given identifier together with its room type, or <c>null</c>.
    /// Migrated from legacy <c>RatePlanRepository.FindById</c>
    /// (<c>db.RatePlans.Include("RoomType").FirstOrDefault(p => p.RatePlanId == ratePlanId)</c>).
    /// </summary>
    /// <param name="ratePlanId">Identifier of the rate plan.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The rate plan with its room type loaded, or <c>null</c>.</returns>
    Task<RatePlan?> FindByIdAsync(long ratePlanId, CancellationToken cancellationToken);
}

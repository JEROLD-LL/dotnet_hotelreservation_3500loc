// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Write-side port for guest lookups used by the reservation workflow.
/// Implemented with EF Core in the Infrastructure layer.
/// </summary>
public interface IGuestRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Persists a guest. A guest without a stored identifier (<c>GuestId == 0</c>) is added as a new record;
    /// the changes are then saved.
    /// Migrated from legacy <c>GuestRepository.Save</c> (<c>if (entity.GuestId == 0) db.Guests.Add(entity); db.SaveChanges(); return entity;</c>).
    /// </summary>
    /// <param name="entity">The guest to save.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The saved guest.</returns>
    Task<Guest> SaveAsync(Guest entity, CancellationToken cancellationToken);

    /// <summary>
    /// Returns every guest ordered by last name and then first name.
    /// Migrated from legacy <c>GuestRepository.FindAll</c> (<c>db.Guests.OrderBy(g => g.LastName).ThenBy(g => g.FirstName).ToList()</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>All guests ordered by <c>LastName</c>, then <c>FirstName</c>.</returns>
    Task<List<Guest>> FindAllAsync(CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the guest with the given identifier, or <c>null</c> when none exists.
    /// Migrated from legacy <c>GuestRepository.FindById</c> (<c>db.Guests.Find(guestId)</c>).
    /// </summary>
    /// <param name="guestId">Identifier of the guest.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The guest, or <c>null</c>.</returns>
    Task<Guest?> FindByIdAsync(long guestId, CancellationToken cancellationToken);
}

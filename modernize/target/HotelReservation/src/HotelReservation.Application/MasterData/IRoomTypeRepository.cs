// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Write-side port for room type lookups used by hotel reference data maintenance.
/// Implemented with EF Core in the Infrastructure layer (migrated from the legacy <c>RoomTypeRepository.FindById</c>).
/// </summary>
public interface IRoomTypeRepository
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns every room type ordered by its identifier.
    /// Migrated from legacy <c>RoomTypeRepository.FindAll</c> (<c>db.RoomTypes.OrderBy(t => t.RoomTypeId).ToList()</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>All room types ordered by <c>RoomTypeId</c>.</returns>
    Task<List<RoomType>> FindAllAsync(CancellationToken cancellationToken);

    /// <summary>
    /// Persists a room type. A room type without a stored identifier (<c>RoomTypeId == 0</c>) is added as a new record;
    /// the changes are then saved.
    /// Migrated from legacy <c>RoomTypeRepository.Save</c> (<c>if (entity.RoomTypeId == 0) db.RoomTypes.Add(entity); db.SaveChanges(); return entity;</c>).
    /// </summary>
    /// <param name="entity">The room type to save.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The saved room type.</returns>
    Task<RoomType> SaveAsync(RoomType entity, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the room type with the given identifier, or <c>null</c> when none exists.
    /// Migrated from legacy <c>RoomTypeRepository.FindById</c> (<c>db.RoomTypes.Find(roomTypeId)</c>).
    /// </summary>
    /// <param name="roomTypeId">Identifier of the room type.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The room type, or <c>null</c>.</returns>
    Task<RoomType?> FindByIdAsync(long roomTypeId, CancellationToken cancellationToken);
}

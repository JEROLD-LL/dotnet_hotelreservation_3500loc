// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Write-side port for room lookups that take a row lock before a booking is created.
/// Implemented with EF Core in the Infrastructure layer.
/// </summary>
public interface IRoomRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Persists the room. Adds the entity when its identifier is zero (new room), then saves changes.
    /// Migrated from legacy <c>RoomRepository.Save</c>.
    /// </summary>
    /// <param name="entity">The room to persist.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The persisted room entity.</returns>
    Task<Room> SaveAsync(Room entity, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the room with its room type loaded, or <c>null</c> when no room has the identifier.
    /// Migrated from legacy <c>RoomRepository.FindById</c> (<c>db.Rooms.Include("RoomType").FirstOrDefault(r => r.RoomId == roomId)</c>).
    /// </summary>
    /// <param name="roomId">Identifier of the room.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The room with its room type, or <c>null</c>.</returns>
    Task<Room?> FindByIdAsync(long roomId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns every room with its room type loaded, ordered by room number.
    /// Migrated from legacy <c>RoomRepository.FindAll</c> (<c>db.Rooms.Include("RoomType").OrderBy(r =&gt; r.RoomNumber).ToList()</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>All rooms ordered by room number.</returns>
    Task<List<Room>> FindAllAsync(CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Takes an update lock on the room row and returns the room with its room type loaded, or <c>null</c>.
    /// Migrated from legacy <c>RoomRepository.LockById</c> (UPDLOCK, ROWLOCK select followed by <c>FindById</c>).
    /// </summary>
    /// <param name="roomId">Identifier of the room.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The locked room with its room type, or <c>null</c>.</returns>
    Task<Room?> LockByIdAsync(long roomId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the rooms of a room type whose status code is one of the supplied statuses, with the room type loaded,
    /// ordered by room number.
    /// Migrated from legacy <c>RoomRepository.FindByRoomTypeIdAndRoomStatusIn</c>
    /// (statuses converted with <c>StatusCodec.Code</c>, <c>Include("RoomType")</c>, <c>Where(RoomTypeId == roomTypeId &amp;&amp; codes.Contains(RoomStatusCode))</c>,
    /// <c>OrderBy(RoomNumber)</c>, <c>ToList()</c>).
    /// </summary>
    /// <param name="roomTypeId">Identifier of the room type.</param>
    /// <param name="statuses">Room statuses to match.</param>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>The matching rooms ordered by room number.</returns>
    Task<IReadOnlyList<Room>> FindByRoomTypeIdAndRoomStatusInAsync(
        long roomTypeId,
        IList<RoomStatus> statuses,
        CancellationToken cancellationToken);
}

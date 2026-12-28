// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for room lookups with a row lock (migrated from legacy <c>RoomRepository.LockById</c>).
/// </summary>
public sealed class RoomRepository : IRoomRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context used for the lock and lookup.</param>
    public RoomRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    /// <inheritdoc />
    public async Task<Room?> FindByIdAsync(long roomId, CancellationToken cancellationToken)
    {
        // Legacy: return this.db.Rooms.Include("RoomType").FirstOrDefault(r => r.RoomId == roomId);
        return await _dbContext.Rooms
            .Include(r => r.RoomType)
            .FirstOrDefaultAsync(r => r.RoomId == roomId, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<Room>> FindByRoomTypeIdAndRoomStatusInAsync(
        long roomTypeId,
        IList<RoomStatus> statuses,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(statuses);

        // Legacy: List<string> codes = new List<string>(); for (i...) codes.Add(StatusCodec.Code(statuses[i]));
        var codes = new List<string>();
        for (var i = 0; i < statuses.Count; i++)
        {
            codes.Add(StatusCodec.Code(statuses[i]));
        }

        // Legacy: return this.db.Rooms.Include("RoomType")
        //     .Where(r => r.RoomTypeId == roomTypeId && codes.Contains(r.RoomStatusCode))
        //     .OrderBy(r => r.RoomNumber).ToList();
        // RoomTypeId is reached through the loaded RoomType navigation (same pattern as ReservationService).
        return await _dbContext.Rooms
            .Include(r => r.RoomType)
            .Where(r => r.RoomType.RoomTypeId == roomTypeId && codes.Contains(r.RoomStatusCode))
            .OrderBy(r => r.RoomNumber)
            .ToListAsync(cancellationToken);
    }

    /// <inheritdoc />
    public async Task<List<Room>> FindAllAsync(CancellationToken cancellationToken)
    {
        // Legacy: return this.db.Rooms.Include("RoomType").OrderBy(r => r.RoomNumber).ToList();
        // Same include, ordering and materialization as the legacy repository.
        return await _dbContext.Rooms
            .Include(r => r.RoomType)
            .OrderBy(r => r.RoomNumber)
            .ToListAsync(cancellationToken);
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<Room?> LockByIdAsync(long roomId, CancellationToken cancellationToken)
    {
        // Legacy: this.db.Database.SqlQuery<long>("SELECT room_id FROM dbo.Room WITH (UPDLOCK, ROWLOCK) WHERE room_id = @p0", roomId).ToList();
        await _dbContext.Database
            .SqlQuery<long>($"SELECT room_id FROM dbo.Room WITH (UPDLOCK, ROWLOCK) WHERE room_id = {roomId}")
            .ToListAsync(cancellationToken);

        // Legacy: return FindById(roomId);  ->  Include("RoomType").FirstOrDefault(r => r.RoomId == roomId)
        return await _dbContext.Rooms
            .Include(r => r.RoomType)
            .FirstOrDefaultAsync(r => r.RoomId == roomId, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<Room> SaveAsync(Room entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.RoomId == 0) { this.db.Rooms.Add(entity); }
        if (entity.RoomId == 0)
        {
            _dbContext.Rooms.Add(entity);
        }

        // Legacy: this.db.SaveChanges();
        await _dbContext.SaveChangesAsync(cancellationToken);

        // Legacy: return entity;
        return entity;
    }
}

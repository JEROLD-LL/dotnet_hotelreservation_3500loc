// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for room type lookups (migrated from legacy <c>RoomTypeRepository.FindById</c>).
/// The lookup is tracked so that a room type loaded here is the same instance used by seasonal rate navigation.
/// </summary>
public sealed class RoomTypeRepository : IRoomTypeRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context used for the lookup.</param>
    public RoomTypeRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<List<RoomType>> FindAllAsync(CancellationToken cancellationToken)
    {
        // Legacy: this.db.RoomTypes.OrderBy(t => t.RoomTypeId).ToList().
        // Same tracked query and ordering as the legacy repository.
        return await _dbContext.Set<RoomType>()
            .OrderBy(t => t.RoomTypeId)
            .ToListAsync(cancellationToken);
    }

    /// <inheritdoc />
    public async Task<RoomType> SaveAsync(RoomType entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.RoomTypeId == 0) { this.db.RoomTypes.Add(entity); }
        if (entity.RoomTypeId == 0)
        {
            _dbContext.Set<RoomType>().Add(entity);
        }

        // Legacy: this.db.SaveChanges();
        await _dbContext.SaveChangesAsync(cancellationToken);

        // Legacy: return entity;
        return entity;
    }

    /// <inheritdoc />
    public async Task<RoomType?> FindByIdAsync(long roomTypeId, CancellationToken cancellationToken)
    {
        // Legacy: this.db.RoomTypes.Find(roomTypeId).
        // HotelDbContext maps RoomType through the SeasonalRate navigation (table "RoomType"), so it is
        // resolved with Set<RoomType>() instead of adding a second mapping for the same table.
        return await _dbContext.Set<RoomType>().FindAsync(new object[] { roomTypeId }, cancellationToken);
    }
}

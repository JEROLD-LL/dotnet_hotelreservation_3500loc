// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for rate plan lookups (migrated from legacy <c>RatePlanRepository.FindById</c>).
/// </summary>
public sealed class RatePlanRepository : IRatePlanRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context used for the lookup.</param>
    public RatePlanRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    /// <inheritdoc />
    public async Task<List<RatePlan>> FindAllAsync(CancellationToken cancellationToken)
    {
        // Legacy: this.db.RatePlans.Include("RoomType").OrderBy(p => p.RatePlanId).ToList()
        // Same query shape as the legacy repository: room type included, ordered by identifier.
        return await _dbContext.RatePlans
            .Include(p => p.RoomType)
            .OrderBy(p => p.RatePlanId)
            .ToListAsync(cancellationToken);
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<RatePlan> SaveAsync(RatePlan entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.RatePlanId == 0) { this.db.RatePlans.Add(entity); }
        if (entity.RatePlanId == 0)
        {
            _dbContext.RatePlans.Add(entity);
        }

        // Legacy: this.db.SaveChanges();
        await _dbContext.SaveChangesAsync(cancellationToken);

        // Legacy: return entity;
        return entity;
    }

    /// <inheritdoc />
    public async Task<RatePlan?> FindByIdAsync(long ratePlanId, CancellationToken cancellationToken)
    {
        // Legacy: this.db.RatePlans.Include("RoomType").FirstOrDefault(p => p.RatePlanId == ratePlanId)
        return await _dbContext.RatePlans
            .Include(p => p.RoomType)
            .FirstOrDefaultAsync(p => p.RatePlanId == ratePlanId, cancellationToken);
    }
}

// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for seasonal rates (migrated from legacy <c>SeasonalRateRepository.Save</c>).
/// Create and update operations go through <see cref="HotelDbContext"/>.
/// </summary>
public sealed class SeasonalRateRepository : ISeasonalRateRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context used for seasonal rate saves.</param>
    public SeasonalRateRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    /// <inheritdoc />
    public async Task<SeasonalRate?> FindByIdAsync(long seasonalRateId, CancellationToken cancellationToken)
    {
        // Legacy: this.db.SeasonalRates.Include("RoomType").FirstOrDefault(s => s.SeasonalRateId == seasonalRateId);
        return await _dbContext.SeasonalRates
            .Include(s => s.RoomType)
            .FirstOrDefaultAsync(s => s.SeasonalRateId == seasonalRateId, cancellationToken);
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<SeasonalRate> SaveAsync(SeasonalRate entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.SeasonalRateId == 0) { this.db.SeasonalRates.Add(entity); }
        if (entity.SeasonalRateId == 0)
        {
            _dbContext.SeasonalRates.Add(entity);
        }

        // Legacy: this.db.SaveChanges();
        await _dbContext.SaveChangesAsync(cancellationToken);

        // Legacy: return entity;
        return entity;
    }
}

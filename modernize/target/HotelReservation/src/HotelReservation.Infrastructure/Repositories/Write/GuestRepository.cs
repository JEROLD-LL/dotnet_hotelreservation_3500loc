// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for guest lookups (migrated from legacy <c>GuestRepository.FindById</c>).
/// </summary>
public sealed class GuestRepository : IGuestRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context used for the lookup.</param>
    public GuestRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    /// <inheritdoc />
    public async Task<Guest> SaveAsync(Guest entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.GuestId == 0) { this.db.Guests.Add(entity); }
        if (entity.GuestId == 0)
        {
            _dbContext.Guests.Add(entity);
        }

        // Legacy: this.db.SaveChanges();
        await _dbContext.SaveChangesAsync(cancellationToken);

        // Legacy: return entity;
        return entity;
    }

    /// <inheritdoc />
    public async Task<List<Guest>> FindAllAsync(CancellationToken cancellationToken)
    {
        // Legacy: this.db.Guests.OrderBy(g => g.LastName).ThenBy(g => g.FirstName).ToList()
        // Same tracked query and ordering as the legacy repository.
        return await _dbContext.Guests
            .OrderBy(g => g.LastName)
            .ThenBy(g => g.FirstName)
            .ToListAsync(cancellationToken);
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<Guest?> FindByIdAsync(long guestId, CancellationToken cancellationToken)
    {
        // Legacy: this.db.Guests.Find(guestId)
        return await _dbContext.Guests.FindAsync(new object[] { guestId }, cancellationToken);
    }
}

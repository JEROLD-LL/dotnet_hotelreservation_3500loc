// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Identity;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Persistence.Contexts;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for users (migrated from legacy <c>UserRepository</c>).
/// Create and update operations go through <see cref="HotelDbContext"/>.
/// </summary>
public sealed class UserRepository : IUserRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context used for user lookups and saves.</param>
    public UserRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<User?> FindByIdAsync(long userId, CancellationToken cancellationToken)
    {
        // Legacy: return this.db.Users.Find(userId);
        return await _dbContext.Users.FindAsync(new object[] { userId }, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<User> SaveAsync(User entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.UserId == 0) { this.db.Users.Add(entity); }
        if (entity.UserId == 0)
        {
            _dbContext.Users.Add(entity);
        }

        // Legacy: this.db.SaveChanges();
        await _dbContext.SaveChangesAsync(cancellationToken);

        // Legacy: return entity;
        return entity;
    }
}

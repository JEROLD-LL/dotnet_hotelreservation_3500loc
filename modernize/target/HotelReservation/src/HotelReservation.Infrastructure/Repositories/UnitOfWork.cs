// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Infrastructure.Persistence.Contexts;
using HotelReservation.Infrastructure.Services.Transactions;

namespace HotelReservation.Infrastructure.Repositories;

/// <summary>
/// EF Core unit of work. Starts a transaction only when none is ambient, matching the legacy
/// <c>LocalTx.Begin</c> (<c>db.Database.CurrentTransaction != null</c> returns no scope).
/// </summary>
public sealed class UnitOfWork : IUnitOfWork
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the unit of work with the EF Core context shared by the repositories.
    /// </summary>
    /// <param name="dbContext">EF Core context of the current request scope.</param>
    public UnitOfWork(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<ILocalTransactionScope?> BeginLocalTransactionAsync(CancellationToken cancellationToken)
    {
        // Legacy: if (db.Database.CurrentTransaction != null) return null;
        if (_dbContext.Database.CurrentTransaction is not null)
        {
            return null;
        }

        // Legacy: return db.Database.BeginTransaction();
        var transaction = await _dbContext.Database.BeginTransactionAsync(cancellationToken);
        return new LocalTransactionScope(transaction);
    }
}

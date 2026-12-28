// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore.Storage;

namespace HotelReservation.Infrastructure.Services.Transactions;

/// <summary>
/// Local transaction scope wrapping an EF Core transaction (replaces the legacy <c>LocalTx</c> scope
/// returned by <c>LocalTx.Begin</c>). Disposing without committing rolls the transaction back.
/// </summary>
public sealed class LocalTransactionScope : ILocalTransactionScope
{
    // NEW CONSTANTS GO HERE

    private readonly IDbContextTransaction _transaction;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the scope with the started EF Core transaction.
    /// </summary>
    /// <param name="transaction">Transaction started by the unit of work.</param>
    public LocalTransactionScope(IDbContextTransaction transaction)
    {
        _transaction = transaction ?? throw new ArgumentNullException(nameof(transaction));
    }

    /// <summary>
    /// Commits the transaction scope when one was started (replaces legacy <c>LocalTx.Complete</c>).
    /// A null scope means an ambient transaction already exists and is committed by its owner, so nothing is done.
    /// </summary>
    /// <param name="scope">Transaction scope returned by the begin step; may be null.</param>
    public static void Complete(IDbContextTransaction? scope)
    {
        if (scope != null)
        {
            scope.Commit();
        }
    }

    /// <summary>
    /// Begins a transaction only when no ambient transaction is already active on the context
    /// (replaces legacy <c>LocalTx.Begin</c>). Returns null when an ambient transaction exists so the
    /// owner of that transaction remains responsible for committing it.
    /// </summary>
    /// <param name="db">EF Core context whose database transaction state is inspected.</param>
    /// <returns>The newly started transaction, or null when an ambient transaction already exists.</returns>
    public static IDbContextTransaction? Begin(HotelDbContext db)
    {
        ArgumentNullException.ThrowIfNull(db);

        if (db.Database.CurrentTransaction != null)
        {
            return null;
        }

        return db.Database.BeginTransaction();
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task CommitAsync(CancellationToken cancellationToken)
    {
        await _transaction.CommitAsync(cancellationToken);
    }

    /// <inheritdoc />
    public async ValueTask DisposeAsync()
    {
        await _transaction.DisposeAsync();
    }
}

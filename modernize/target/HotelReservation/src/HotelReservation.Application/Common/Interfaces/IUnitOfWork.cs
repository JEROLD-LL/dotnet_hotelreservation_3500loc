// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Common.Interfaces;

/// <summary>
/// Unit of work that starts a local transaction only when no ambient transaction exists
/// (replaces the legacy <c>LocalTx.Begin</c>).
/// </summary>
public interface IUnitOfWork
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Begins a transaction when none is ambient. Returns <c>null</c> when a transaction is already
    /// active so that the enclosing transaction owns the commit (legacy <c>LocalTx.Begin</c> returned null).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The local transaction scope, or <c>null</c> when an ambient transaction exists.</returns>
    Task<ILocalTransactionScope?> BeginLocalTransactionAsync(CancellationToken cancellationToken);
}

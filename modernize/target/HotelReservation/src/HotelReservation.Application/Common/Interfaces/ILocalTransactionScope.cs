// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Common.Interfaces;

/// <summary>
/// Local transaction scope (replaces the legacy <c>DbContextTransaction</c> handled by <c>LocalTx</c>).
/// Disposing without a commit rolls the transaction back, matching the legacy <c>using</c> block.
/// </summary>
public interface ILocalTransactionScope : IAsyncDisposable
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Commits the transaction (legacy <c>LocalTx.Complete</c> -> <c>scope.Commit()</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the commit.</param>
    Task CommitAsync(CancellationToken cancellationToken);
}

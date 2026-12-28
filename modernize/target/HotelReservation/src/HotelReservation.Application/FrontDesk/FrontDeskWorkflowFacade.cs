// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.FrontDesk;

/// <summary>
/// Front-desk workflow facade (migrated from the legacy <c>HotelApp</c> class).
/// Owns the persistence context reference and releases it exactly once.
/// Only the <c>Dispose</c> operation is migrated here; other legacy members are migrated separately.
/// This is a backend-only internal component and is not exposed as an HTTP endpoint.
/// </summary>
public class FrontDeskWorkflowFacade : IDisposable
{
    // NEW CONSTANTS GO HERE

    private readonly IDisposable db;
    private bool disposed;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the facade with the persistence context it owns.
    /// </summary>
    /// <param name="db">The persistence context (legacy <c>HotelDbContext</c>) owned by the facade.</param>
    /// <exception cref="ArgumentNullException">Thrown when <paramref name="db"/> is null.</exception>
    public FrontDeskWorkflowFacade(IDisposable db)
    {
        this.db = db ?? throw new ArgumentNullException(nameof(db));
    }

    // NEW METHODS GO HERE

    /// <summary>
    /// Releases the owned persistence context once.
    /// Migrated from legacy <c>HotelApp.Dispose()</c>: if not already disposed, disposes <c>db</c> and marks the facade as disposed.
    /// Repeated calls are no-ops.
    /// </summary>
    public void Dispose()
    {
        if (!this.disposed)
        {
            this.db.Dispose();
            this.disposed = true;
        }
    }
}

// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Billing;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for invoices (migrated from legacy <c>InvoiceRepository.FindById</c> and <c>InvoiceRepository.Save</c>).
/// Invoices are loaded tracked so that status changes are saved by the same <see cref="HotelDbContext"/> that
/// shares the ambient transaction started by <c>IUnitOfWork</c>.
/// </summary>
public sealed class InvoiceRepository : IInvoiceWriteRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context of the current request scope.</param>
    public InvoiceRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<Invoice?> FindByIdAsync(long invoiceId, CancellationToken cancellationToken)
    {
        // Legacy: db.Invoices.Include("LineItems").FirstOrDefault(i => i.InvoiceId == invoiceId).
        // The legacy Include("Reservation...") chain is not mapped on the target Invoice entity and is not required by RecordPayment.
        return await _dbContext.Invoices
            .Include(i => i.LineItems)
            .FirstOrDefaultAsync(i => i.InvoiceId == invoiceId, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<Invoice> SaveAsync(Invoice entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.InvoiceId == 0) this.db.Invoices.Add(entity); this.db.SaveChanges();
        if (entity.InvoiceId == 0)
        {
            _dbContext.Invoices.Add(entity);
        }

        await _dbContext.SaveChangesAsync(cancellationToken);
        return entity;
    }
}

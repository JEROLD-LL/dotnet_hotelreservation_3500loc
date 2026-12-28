// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Billing;

/// <summary>
/// Write-side port for invoice persistence (EF Core in Infrastructure).
/// Migrated from legacy <c>InvoiceRepository.FindById</c> and <c>InvoiceRepository.Save</c>.
/// Internal backend port only: no HTTP endpoint is exposed for it.
/// </summary>
public interface IInvoiceWriteRepository
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the invoice with the given identifier, tracked for update, or <c>null</c> when it does not exist.
    /// Migrated from legacy <c>InvoiceRepository.FindById</c> (<c>db.Invoices.Include("LineItems").FirstOrDefault(i =&gt; i.InvoiceId == invoiceId)</c>).
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice.</param>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>The invoice, or <c>null</c> when not found.</returns>
    Task<Invoice?> FindByIdAsync(long invoiceId, CancellationToken cancellationToken);

    /// <summary>
    /// Inserts a new invoice (identifier 0) and saves the changes. Migrated from legacy <c>InvoiceRepository.Save</c>.
    /// </summary>
    /// <param name="entity">Invoice to persist.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The persisted invoice.</returns>
    Task<Invoice> SaveAsync(Invoice entity, CancellationToken cancellationToken);
}

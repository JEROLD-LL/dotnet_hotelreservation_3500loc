// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Billing;

/// <summary>
/// Read-side port for invoice line item lookups used by the billing use case.
/// Implemented with Dapper in the Infrastructure layer.
/// </summary>
public interface IInvoiceLineItemReadRepository
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the line items of an invoice ordered by their identifier.
    /// Migrated from legacy <c>InvoiceLineItemRepository.FindByInvoiceId(long invoiceId)</c>
    /// (<c>db.InvoiceLineItems.Where(l => l.InvoiceId == invoiceId).OrderBy(l => l.InvoiceLineItemId).ToList();</c>).
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The line items of the invoice ordered by identifier (empty when none match).</returns>
    Task<IReadOnlyList<InvoiceLineItem>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken);
}

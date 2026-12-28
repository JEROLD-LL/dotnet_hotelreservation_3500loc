// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.Billing;

/// <summary>
/// Read-side port for payment lookups used by the billing use case.
/// Implemented with Dapper in the Infrastructure layer.
/// </summary>
public interface IPaymentReadRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns all payments of an invoice ordered by their identifier.
    /// Migrated from legacy <c>PaymentRepository.FindByInvoiceId(long invoiceId)</c>
    /// (<c>db.Payments.Where(p => p.InvoiceId == invoiceId).OrderBy(p => p.PaymentId).ToList();</c>).
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>All payments of the invoice ordered by identifier (empty when none match).</returns>
    Task<IReadOnlyList<Payment>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the payments of an invoice whose payment status matches the given status.
    /// Migrated from legacy <c>PaymentRepository.FindByInvoiceIdAndPaymentStatus</c>
    /// (<c>string code = StatusCodec.Code(status); db.Payments.Where(p => p.InvoiceId == invoiceId &amp;&amp; p.PaymentStatusCode == code).ToList();</c>).
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice.</param>
    /// <param name="status">Payment status to filter by.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The matching payments (empty when none match).</returns>
    Task<IReadOnlyList<Payment>> FindByInvoiceIdAndPaymentStatusAsync(
        long invoiceId,
        PaymentStatus status,
        CancellationToken cancellationToken);
}

// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.Billing;

/// <summary>
/// Contract for invoicing and payment operations of the billing use case.
/// Internal backend service only: no HTTP endpoint is exposed for it.
/// </summary>
public interface IBillingService
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Records a successful payment against an invoice in one local transaction and updates the invoice status.
    /// Migrated from legacy <c>BillingService.RecordPayment(long invoiceId, decimal amount, string paymentMethod)</c>.
    /// Invoice must be UNPAID or PARTIALLY_PAID; the amount must be positive and not exceed the remaining balance;
    /// the invoice becomes PAID when the remaining balance reaches zero, otherwise PARTIALLY_PAID.
    /// </summary>
    /// <param name="command">Invoice identifier, amount and payment method.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The recorded payment as a DTO.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">Thrown when a business rule fails (legacy ValidationException).</exception>
    Task<PaymentDto> RecordPaymentAsync(RecordPaymentCommand command, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the line items of an invoice ordered by their identifier.
    /// Migrated from legacy <c>InvoiceLineItemRepository.FindByInvoiceId(long invoiceId)</c>.
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The line items of the invoice as DTOs ordered by identifier (empty when none match).</returns>
    Task<IReadOnlyList<InvoiceLineItemDto>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns all payments of an invoice ordered by their identifier.
    /// Migrated from legacy <c>PaymentRepository.FindByInvoiceId(long invoiceId)</c>.
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>All payments of the invoice as DTOs ordered by identifier (empty when none match).</returns>
    Task<IReadOnlyList<PaymentDto>> FindPaymentsByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the invoice with its line items, its payments and the remaining balance.
    /// Migrated from legacy <c>FrontDeskController.ShowInvoice</c> data lookup: the invoice is loaded by identifier,
    /// a missing invoice raises <c>ValidationException("Invoice not found")</c>, then the line items, the payments
    /// and <c>RemainingBalance</c> are computed in the legacy order.
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The invoice detail DTO.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">Thrown with "Invoice not found" when the invoice does not exist.</exception>
    Task<InvoiceDetailDto> GetInvoiceDetailAsync(long invoiceId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the invoice of a reservation with its reservation and its line items loaded.
    /// Migrated from legacy <c>InvoiceRepository.FindByReservationId(long reservationId)</c>
    /// (<c>db.Invoices.Include("Reservation").Include("LineItems").FirstOrDefault(i => i.ReservationId == reservationId)</c>).
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation the invoice belongs to.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The first invoice of the reservation as an entity, or <c>null</c> when none exists.</returns>
    Task<Invoice?> FindByReservationIdAsync(long reservationId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the reservation an invoice belongs to, with its guest, room, room type and rate plan loaded.
    /// Migrated from legacy <c>invoice.Reservation</c> navigation used by <c>Views/Invoices/Print.cshtml</c>
    /// (lazy-loaded in the legacy EF6 context), resolved through <c>ReservationReadRepository.FindById</c>.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation referenced by the invoice.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The reservation with its related entities loaded.</returns>
    /// <exception cref="InvalidOperationException">Thrown when the referenced reservation does not exist (legacy NullReferenceException in the view).</exception>
    Task<Reservation> GetInvoiceReservationAsync(long reservationId, CancellationToken cancellationToken);

    /// <summary>
    /// Renders the printable PDF guest folio of an existing invoice (read-only: never creates an invoice or payment).
    /// Migrated from legacy <c>FrontDeskController.Pdf(long invoice_id)</c>: the invoice is loaded by identifier
    /// (<c>App.Invoices.FindById</c>), a missing invoice raises <c>ValidationException("Invoice not found")</c>,
    /// then the line items (<c>App.InvoiceLines.FindByInvoiceId</c>) and the payments (<c>App.Payments.FindByInvoiceId</c>)
    /// are loaded and the folio is rendered with <c>App.Pdf.Generate(invoice, lines, payments)</c>, in that order.
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice to render.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The rendered PDF document as a byte array.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">Thrown with "Invoice not found" when the invoice does not exist.</exception>
    Task<byte[]> GenerateInvoicePdfAsync(long invoiceId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns whether an invoice already exists for the given reservation (internal check, no HTTP endpoint).
    /// Migrated from legacy <c>InvoiceRepository.ExistsByReservationId(long reservationId)</c>, used by
    /// <c>BillingService.GenerateInvoice</c> to prevent a second invoice for the same reservation.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation to check.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns><c>true</c> when at least one invoice references the reservation; otherwise <c>false</c>.</returns>
    Task<bool> ExistsByReservationIdAsync(long reservationId, CancellationToken cancellationToken);

    /// <summary>
    /// Generates the UNPAID invoice of a checked-in or checked-out reservation, one invoice per reservation.
    /// Migrated from legacy <c>BillingService.GenerateInvoice(long reservationId)</c>: the reservation is loaded,
    /// its status must be CHECKED_IN or CHECKED_OUT, no invoice may exist yet for it, the stay is priced through the
    /// pricing engine, one line item is added per night and one for tax, and the invoice is saved and audited.
    /// Internal backend method only: no HTTP endpoint is exposed for it.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation to invoice.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved invoice entity.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">Thrown with "Reservation not found: {id}" when the reservation does not exist.</exception>
    /// <exception cref="HotelReservation.Application.Exceptions.InvalidStateException">Thrown when the reservation is not CHECKED_IN/CHECKED_OUT or an invoice already exists.</exception>
    Task<Invoice> GenerateInvoiceAsync(long reservationId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns every invoice with its remaining balance, ordered by invoice identifier descending.
    /// Migrated from legacy <c>InvoiceListController.List</c> data loop: all invoices are loaded (<c>App.Invoices.FindAll()</c>),
    /// then for each invoice in that order the remaining balance is calculated (<c>App.Billing.RemainingBalance(invoice)</c>)
    /// and the invoice and its balance are added as one row.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>One row per invoice with its remaining balance (empty when no invoice exists).</returns>
    Task<IReadOnlyList<InvoiceRowDto>> ListInvoiceRowsAsync(CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the payments of an invoice whose payment status matches the given status.
    /// Migrated from legacy <c>PaymentRepository.FindByInvoiceIdAndPaymentStatus</c>.
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice.</param>
    /// <param name="status">Payment status to filter by.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The matching payments as DTOs (empty when none match).</returns>
    Task<IReadOnlyList<PaymentDto>> FindByInvoiceIdAndPaymentStatusAsync(
        long invoiceId,
        PaymentStatus status,
        CancellationToken cancellationToken);

    /// <summary>
    /// Returns the remaining balance of an invoice: total amount minus the sum of its SUCCESSFUL payments,
    /// rounded to 2 decimal places.
    /// Migrated from legacy <c>BillingService.RemainingBalance(Invoice invoice)</c>.
    /// </summary>
    /// <param name="invoice">The invoice whose balance is calculated.</param>
    /// <param name="cancellationToken">Token used to cancel the payment lookup.</param>
    /// <returns>The remaining balance rounded to 2 decimal places.</returns>
    Task<decimal> RemainingBalanceAsync(Invoice invoice, CancellationToken cancellationToken);
}

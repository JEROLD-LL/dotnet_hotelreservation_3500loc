using System.Collections.Generic;
using HotelReservation.Domain.Entities;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Billing.Pdf;

/// <summary>
/// Contract for rendering the A4 guest folio (invoice PDF).
/// Migrated from legacy <c>HotelReservation.Pdf.InvoicePdfGenerator.Generate</c>.
/// Internal service call only; no HTTP endpoint is exposed for this contract.
/// The implementation lives in the Infrastructure layer (QuestPDF).
/// </summary>
public interface IInvoicePdfGenerator
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Renders the guest folio for an invoice and returns the PDF bytes.
    /// </summary>
    /// <param name="invoice">The invoice being rendered; its reservation supplies guest and stay details.</param>
    /// <param name="lines">Invoice line items rendered in the Charges table, in order.</param>
    /// <param name="payments">Payments rendered in the Payments table; only SUCCESSFUL payments are shown.</param>
    /// <returns>The rendered PDF document as a byte array.</returns>
    byte[] Generate(Invoice invoice, IList<InvoiceLineItem> lines, IList<Payment> payments);

    // NEW METHODS GO HERE
}

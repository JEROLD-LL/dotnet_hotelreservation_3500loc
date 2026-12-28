// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Collections.Generic;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Invoice returned by the reservation check-out operation (migrated from the legacy <c>Domain/Invoice.cs</c> entity
/// serialized by <c>HotelApiController.CheckOut</c> through <c>JsonNet</c>). Carries the invoice header, its line items,
/// its payments and the reservation the invoice belongs to, matching the API contract <c>Invoice</c> schema.
/// </summary>
/// <param name="InvoiceId">Identifier of the invoice (legacy column "invoice_id").</param>
/// <param name="ReservationId">Identifier of the reservation the invoice belongs to (legacy column "reservation_id").</param>
/// <param name="InvoiceDate">Business date of the invoice (legacy column "invoice_date", type date).</param>
/// <param name="Subtotal">Subtotal before tax (legacy column "subtotal").</param>
/// <param name="TaxAmount">Tax amount (legacy column "tax_amount").</param>
/// <param name="TotalAmount">Total amount billed (legacy column "total_amount").</param>
/// <param name="InvoiceStatus">Persisted invoice status, e.g. UNPAID (legacy column "invoice_status").</param>
/// <param name="LineItems">Invoice line items: one per night plus the tax line.</param>
/// <param name="Payments">Payments recorded against the invoice (empty right after check-out).</param>
/// <param name="Reservation">Reservation state the invoice was generated for.</param>
public sealed record CheckOutInvoiceDto(
    long InvoiceId,
    long ReservationId,
    DateOnly InvoiceDate,
    decimal Subtotal,
    decimal TaxAmount,
    decimal TotalAmount,
    string InvoiceStatus,
    IReadOnlyList<InvoiceLineItemDto> LineItems,
    IReadOnlyList<PaymentDto> Payments,
    ReservationSummaryDto Reservation)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

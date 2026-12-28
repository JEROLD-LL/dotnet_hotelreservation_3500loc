// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Invoice data (migrated from legacy <c>Domain/Invoice.cs</c>).
/// </summary>
/// <param name="InvoiceId">Identifier of the invoice (legacy column "invoice_id").</param>
/// <param name="ReservationId">Identifier of the reservation the invoice belongs to (legacy column "reservation_id").</param>
/// <param name="InvoiceDate">Business date of the invoice (legacy column "invoice_date", type date).</param>
/// <param name="Subtotal">Subtotal before tax (legacy column "subtotal").</param>
/// <param name="TaxAmount">Tax amount (legacy column "tax_amount").</param>
/// <param name="TotalAmount">Total amount billed (legacy column "total_amount").</param>
/// <param name="InvoiceStatusCode">Persisted invoice status code (legacy column "invoice_status").</param>
public sealed record InvoiceDto(
    long InvoiceId,
    long ReservationId,
    DateOnly InvoiceDate,
    decimal Subtotal,
    decimal TaxAmount,
    decimal TotalAmount,
    string InvoiceStatusCode)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

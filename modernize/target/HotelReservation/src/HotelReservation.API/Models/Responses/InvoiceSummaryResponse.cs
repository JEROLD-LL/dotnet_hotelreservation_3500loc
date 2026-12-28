// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Invoice data of one invoice list row (legacy <c>InvoiceRow.Invoice</c> serialized as the invoice list JSON).
/// Property names follow the invoice list API contract (camelCase).
/// </summary>
/// <param name="InvoiceId">Identifier of the invoice (<c>invoiceId</c>).</param>
/// <param name="ReservationId">Identifier of the reservation (<c>reservationId</c>).</param>
/// <param name="InvoiceDate">Business date of the invoice (<c>invoiceDate</c>, yyyy-MM-dd).</param>
/// <param name="Subtotal">Subtotal before tax (<c>subtotal</c>).</param>
/// <param name="TaxAmount">Tax amount (<c>taxAmount</c>).</param>
/// <param name="TotalAmount">Total amount billed (<c>totalAmount</c>).</param>
/// <param name="InvoiceStatus">Invoice status, e.g. UNPAID, PARTIALLY_PAID or PAID (<c>invoiceStatus</c>).</param>
public sealed record InvoiceSummaryResponse(
    [property: JsonPropertyName("invoiceId")] long InvoiceId,
    [property: JsonPropertyName("reservationId")] long ReservationId,
    [property: JsonPropertyName("invoiceDate")] DateOnly InvoiceDate,
    [property: JsonPropertyName("subtotal")] decimal Subtotal,
    [property: JsonPropertyName("taxAmount")] decimal TaxAmount,
    [property: JsonPropertyName("totalAmount")] decimal TotalAmount,
    [property: JsonPropertyName("invoiceStatus")] string InvoiceStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

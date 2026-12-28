// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Invoice header returned by the invoice detail endpoint (legacy <c>ViewBag.invoice</c>).
/// Property names follow the API contract (snake_case).
/// </summary>
/// <param name="InvoiceId">Identifier of the invoice (<c>invoice_id</c>).</param>
/// <param name="ReservationId">Identifier of the reservation (<c>reservation_id</c>).</param>
/// <param name="InvoiceDate">Business date of the invoice (<c>invoice_date</c>, yyyy-MM-dd).</param>
/// <param name="Subtotal">Subtotal before tax (<c>subtotal</c>).</param>
/// <param name="TaxAmount">Tax amount (<c>tax_amount</c>).</param>
/// <param name="TotalAmount">Total amount billed (<c>total_amount</c>).</param>
/// <param name="InvoiceStatus">Invoice status, e.g. UNPAID, PARTIALLY_PAID or PAID (<c>invoice_status</c>).</param>
public sealed record InvoiceResponse(
    [property: JsonPropertyName("invoice_id")] long InvoiceId,
    [property: JsonPropertyName("reservation_id")] long ReservationId,
    [property: JsonPropertyName("invoice_date")] DateOnly InvoiceDate,
    [property: JsonPropertyName("subtotal")] decimal Subtotal,
    [property: JsonPropertyName("tax_amount")] decimal TaxAmount,
    [property: JsonPropertyName("total_amount")] decimal TotalAmount,
    [property: JsonPropertyName("invoice_status")] string InvoiceStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

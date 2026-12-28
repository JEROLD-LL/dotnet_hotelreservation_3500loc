// NEW IMPORTS WILL BE ADDED HERE
using System.Collections.Generic;
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Response body of <c>GET /api/invoices/{invoice_id}</c>: the invoice, its line items, its payments
/// and the remaining unpaid balance (legacy <c>FrontDeskController.ShowInvoice</c> view bag values).
/// Property names follow the API contract (snake_case).
/// </summary>
/// <param name="Invoice">Invoice header (<c>invoice</c>).</param>
/// <param name="Lines">Invoice line items ordered by identifier (<c>lines</c>).</param>
/// <param name="Payments">Payments ordered by identifier (<c>payments</c>).</param>
/// <param name="Remaining">Remaining balance rounded to 2 decimal places (<c>remaining</c>).</param>
public sealed record InvoiceDetailResponse(
    [property: JsonPropertyName("invoice")] InvoiceResponse Invoice,
    [property: JsonPropertyName("lines")] IReadOnlyList<InvoiceLineItemResponse> Lines,
    [property: JsonPropertyName("payments")] IReadOnlyList<PaymentResponse> Payments,
    [property: JsonPropertyName("remaining")] decimal Remaining)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

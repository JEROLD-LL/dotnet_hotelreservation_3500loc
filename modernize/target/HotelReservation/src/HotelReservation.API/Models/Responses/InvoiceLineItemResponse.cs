// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Invoice line item returned by the invoice detail endpoint (legacy <c>ViewBag.lines</c>).
/// Property names follow the API contract (snake_case).
/// </summary>
/// <param name="InvoiceLineItemId">Identifier of the line item (<c>invoice_line_item_id</c>).</param>
/// <param name="InvoiceId">Identifier of the invoice (<c>invoice_id</c>).</param>
/// <param name="Description">Line description (<c>description</c>).</param>
/// <param name="Quantity">Quantity (<c>quantity</c>).</param>
/// <param name="UnitPrice">Unit price (<c>unit_price</c>).</param>
/// <param name="Amount">Line amount (<c>amount</c>).</param>
public sealed record InvoiceLineItemResponse(
    [property: JsonPropertyName("invoice_line_item_id")] long InvoiceLineItemId,
    [property: JsonPropertyName("invoice_id")] long InvoiceId,
    [property: JsonPropertyName("description")] string Description,
    [property: JsonPropertyName("quantity")] int Quantity,
    [property: JsonPropertyName("unit_price")] decimal UnitPrice,
    [property: JsonPropertyName("amount")] decimal Amount)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

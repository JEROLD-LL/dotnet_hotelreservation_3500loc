// NEW IMPORTS WILL BE ADDED HERE
namespace HotelReservation.Application.DTOs;

/// <summary>
/// Invoice line item data (migrated from legacy <c>Domain/InvoiceLineItem.cs</c>).
/// </summary>
/// <param name="InvoiceLineItemId">Identifier of the line item (legacy column "invoice_line_item_id").</param>
/// <param name="InvoiceId">Identifier of the invoice the line item belongs to (legacy column "invoice_id").</param>
/// <param name="Description">Line description (legacy column "description").</param>
/// <param name="Quantity">Quantity of the line item (legacy column "quantity").</param>
/// <param name="UnitPrice">Unit price of the line item (legacy column "unit_price").</param>
/// <param name="Amount">Amount of the line item (legacy column "amount").</param>
public sealed record InvoiceLineItemDto(
    long InvoiceLineItemId,
    long InvoiceId,
    string Description,
    int Quantity,
    decimal UnitPrice,
    decimal Amount)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

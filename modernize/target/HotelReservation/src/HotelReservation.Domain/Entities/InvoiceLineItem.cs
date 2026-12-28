// NEW IMPORTS WILL BE ADDED HERE
namespace HotelReservation.Domain.Entities;

/// <summary>
/// Invoice line item entity (legacy table "InvoiceLineItem", legacy <c>Domain/InvoiceLineItem.cs</c>).
/// Persistence mapping lives in Infrastructure, not in the Domain layer.
/// </summary>
public class InvoiceLineItem
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Primary key (legacy column "invoice_line_item_id", identity).
    /// </summary>
    public long InvoiceLineItemId { get; set; }

    /// <summary>
    /// Foreign key to the invoice (legacy column "invoice_id").
    /// </summary>
    public long InvoiceId { get; set; }

    /// <summary>
    /// Navigation to the invoice (legacy virtual property <c>Invoice</c>, foreign key <c>InvoiceId</c>).
    /// </summary>
    public Invoice Invoice { get; set; } = new();

    /// <summary>
    /// Line description (legacy column "description", required, max length 250).
    /// </summary>
    public string Description { get; set; } = string.Empty;

    /// <summary>
    /// Quantity of the line item (legacy column "quantity").
    /// </summary>
    public int Quantity { get; set; }

    /// <summary>
    /// Unit price of the line item (legacy column "unit_price").
    /// </summary>
    public decimal UnitPrice { get; set; }

    /// <summary>
    /// Amount of the line item (legacy column "amount").
    /// </summary>
    public decimal Amount { get; set; }

    // NEW METHODS GO HERE
}

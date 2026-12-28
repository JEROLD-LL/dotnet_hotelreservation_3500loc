// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// One row of the invoice list: the invoice and its remaining balance (migrated from legacy <c>InvoiceListController.InvoiceRow</c>).
/// </summary>
/// <param name="Invoice">Invoice data (<c>invoice</c>).</param>
/// <param name="Remaining">Remaining balance: total amount minus SUCCESSFUL payments, rounded to 2 decimals (<c>remaining</c>).</param>
public sealed record InvoiceRowResponse(
    [property: JsonPropertyName("invoice")] InvoiceSummaryResponse Invoice,
    [property: JsonPropertyName("remaining")] decimal Remaining)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

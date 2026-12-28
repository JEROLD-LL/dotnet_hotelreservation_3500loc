// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// One row of the invoice list (migrated from legacy <c>InvoiceListController.InvoiceRow</c>).
/// </summary>
/// <param name="Invoice">Invoice data of the row (legacy <c>InvoiceRow.Invoice</c>).</param>
/// <param name="Remaining">Remaining balance of the invoice, rounded to 2 decimals (legacy <c>InvoiceRow.Remaining</c>).</param>
public sealed record InvoiceRowDto(
    InvoiceDto Invoice,
    decimal Remaining)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

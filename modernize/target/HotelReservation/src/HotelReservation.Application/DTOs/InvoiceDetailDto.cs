// NEW IMPORTS WILL BE ADDED HERE
using System.Collections.Generic;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Invoice detail returned by the invoice lookup (migrated from legacy <c>FrontDeskController.ShowInvoice</c>
/// view bag values: <c>invoice</c>, <c>lines</c>, <c>payments</c> and <c>remaining</c>).
/// </summary>
/// <param name="Invoice">The invoice header data.</param>
/// <param name="Lines">The invoice line items ordered by identifier.</param>
/// <param name="Payments">All payments of the invoice ordered by identifier.</param>
/// <param name="Remaining">Remaining balance rounded to 2 decimal places.</param>
public sealed record InvoiceDetailDto(
    InvoiceDto Invoice,
    IReadOnlyList<InvoiceLineItemDto> Lines,
    IReadOnlyList<PaymentDto> Payments,
    decimal Remaining)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

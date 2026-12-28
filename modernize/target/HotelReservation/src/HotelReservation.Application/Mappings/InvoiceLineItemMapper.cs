// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Mappings;

/// <summary>
/// Maps the <see cref="InvoiceLineItem"/> entity to <see cref="InvoiceLineItemDto"/>.
/// </summary>
public static class InvoiceLineItemMapper
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Converts an invoice line item entity into its DTO representation.
    /// The navigation to the invoice is intentionally not copied (legacy JSON ignores it).
    /// </summary>
    /// <param name="entity">Invoice line item entity loaded from the database.</param>
    /// <returns>The invoice line item DTO.</returns>
    public static InvoiceLineItemDto ToDto(InvoiceLineItem entity)
    {
        ArgumentNullException.ThrowIfNull(entity);

        return new InvoiceLineItemDto(
            entity.InvoiceLineItemId,
            entity.InvoiceId,
            entity.Description,
            entity.Quantity,
            entity.UnitPrice,
            entity.Amount);
    }

    // NEW METHODS GO HERE
}

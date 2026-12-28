// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Mappings;

/// <summary>
/// Maps the <see cref="Payment"/> entity to <see cref="PaymentDto"/>.
/// </summary>
public static class PaymentMapper
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Converts a payment entity into its DTO representation.
    /// </summary>
    /// <param name="entity">Payment entity loaded from the database.</param>
    /// <returns>The payment DTO.</returns>
    public static PaymentDto ToDto(Payment entity)
    {
        ArgumentNullException.ThrowIfNull(entity);

        return new PaymentDto(
            entity.PaymentId,
            entity.InvoiceId,
            entity.Amount,
            entity.PaymentMethod,
            entity.PaymentStatusCode,
            entity.PaymentDate,
            entity.TransactionReference);
    }

    // NEW METHODS GO HERE
}

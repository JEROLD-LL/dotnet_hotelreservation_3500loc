namespace HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

/// <summary>
/// Invoice payment status. Member names mirror the legacy
/// <c>HotelReservation.Domain.InvoiceStatus</c> enum so that persisted status codes
/// and <see cref="StatusCodec"/> parsing stay identical after migration.
/// </summary>
public enum InvoiceStatus
{
    UNPAID,
    PARTIALLY_PAID,
    PAID,
    CANCELLED
}

// NEW ENUMS WILL BE ADDED HERE

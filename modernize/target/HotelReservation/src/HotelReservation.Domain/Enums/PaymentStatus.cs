namespace HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

/// <summary>
/// Payment transaction status. Member names mirror the legacy <c>HotelReservation.Domain.PaymentStatus</c>
/// enum so that persisted status codes and <c>StatusCodec.ParsePayment</c> behavior stay identical after migration.
/// </summary>
public enum PaymentStatus
{
    PENDING,
    SUCCESSFUL,
    FAILED,
    REFUNDED
}

// NEW ENUMS WILL BE ADDED HERE

namespace HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

/// <summary>
/// Reservation booking lifecycle status. Member names mirror the legacy
/// <c>HotelReservation.Domain.BookingStatus</c> enum so that persisted status codes
/// and <see cref="StatusCodec"/> parsing stay identical after migration.
/// </summary>
public enum BookingStatus
{
    PENDING,
    CONFIRMED,
    CHECKED_IN,
    CHECKED_OUT,
    CANCELLED
}

// NEW ENUMS WILL BE ADDED HERE

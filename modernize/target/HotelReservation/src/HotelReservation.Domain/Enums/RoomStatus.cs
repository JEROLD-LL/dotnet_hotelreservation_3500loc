namespace HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

/// <summary>
/// Physical/operational status of a hotel room. Member names mirror the legacy
/// <c>HotelReservation.Domain.RoomStatus</c> enum so persisted status codes stay identical.
/// </summary>
public enum RoomStatus
{
    AVAILABLE,
    OCCUPIED,
    MAINTENANCE,
    OUT_OF_SERVICE
}

// NEW ENUMS WILL BE ADDED HERE

using System.Collections.Generic;
using HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Domain.Services;

/// <summary>
/// Domain classification of booking statuses that still occupy a room for overlap checks.
/// Migrated from legacy <c>AvailabilityService.ActiveStatuses()</c>.
/// Active statuses: PENDING, CONFIRMED, CHECKED_IN.
/// </summary>
public static class ActiveBookingStatuses
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns the booking statuses treated as active (occupying) bookings.
    /// Order and content are identical to the legacy implementation.
    /// </summary>
    /// <returns>A new list containing PENDING, CONFIRMED and CHECKED_IN.</returns>
    public static List<BookingStatus> ActiveStatuses()
    {
        List<BookingStatus> active = new List<BookingStatus>();
        active.Add(BookingStatus.PENDING);
        active.Add(BookingStatus.CONFIRMED);
        active.Add(BookingStatus.CHECKED_IN);
        return active;
    }

    // NEW METHODS GO HERE
}

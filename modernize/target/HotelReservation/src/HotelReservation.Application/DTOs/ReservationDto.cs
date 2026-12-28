using HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Reservation data exposed to the application layer (legacy <c>Reservation</c> booking status).
/// Migrated from the legacy <c>Reservation.BookingStatus</c> member.
/// </summary>
/// <param name="BookingStatus">Booking lifecycle status of the reservation.</param>
public sealed record ReservationDto(BookingStatus BookingStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE

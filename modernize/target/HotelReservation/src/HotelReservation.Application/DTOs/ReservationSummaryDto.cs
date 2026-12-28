// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Reservation state data returned after a lifecycle change (for example confirm), without the guest and room navigations.
/// Carries the same fields as the legacy <c>Reservation</c> entity that the API contract exposes.
/// </summary>
/// <param name="ReservationId">Identifier of the reservation.</param>
/// <param name="GuestId">Identifier of the guest linked to the reservation.</param>
/// <param name="RoomId">Identifier of the room linked to the reservation.</param>
/// <param name="RatePlanId">Identifier of the rate plan linked to the reservation.</param>
/// <param name="CheckInDate">Check-in date of the stay.</param>
/// <param name="CheckOutDate">Check-out date of the stay.</param>
/// <param name="BookingStatusCode">Booking status code, e.g. PENDING, CONFIRMED, CHECKED_IN, CHECKED_OUT or CANCELLED.</param>
/// <param name="BookingStatus">Booking status name, mirroring the legacy <c>Reservation.BookingStatus</c> property serialized by the API.</param>
/// <param name="NightlyRate">Nightly rate applied to the reservation.</param>
/// <param name="TotalAmount">Total amount of the reservation.</param>
/// <param name="Version">Row version of the reservation.</param>
public sealed record ReservationSummaryDto(
    long ReservationId,
    long GuestId,
    long RoomId,
    long RatePlanId,
    DateOnly CheckInDate,
    DateOnly CheckOutDate,
    string BookingStatusCode,
    string BookingStatus,
    decimal NightlyRate,
    decimal TotalAmount,
    int Version)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE

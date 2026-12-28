// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Text.Json.Serialization;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Reservation list item returned by the legacy <c>FrontDeskController.ListReservations</c> data lookup
/// (<c>ViewBag.reservations = App.Reservations.FindAll()</c>): the reservation state with its guest, room (with room type)
/// and rate plan.
/// </summary>
/// <param name="ReservationId">Identifier of the reservation (legacy column "reservation_id").</param>
/// <param name="GuestId">Identifier of the guest (legacy column "guest_id").</param>
/// <param name="Guest">Guest linked to the reservation.</param>
/// <param name="RoomId">Identifier of the room (legacy column "room_id").</param>
/// <param name="Room">Room linked to the reservation, with its room type.</param>
/// <param name="RatePlanId">Identifier of the rate plan (legacy column "rate_plan_id").</param>
/// <param name="RatePlan">Rate plan linked to the reservation.</param>
/// <param name="CheckInDate">Check-in date (legacy column "check_in_date", type date).</param>
/// <param name="CheckOutDate">Check-out date (legacy column "check_out_date", type date).</param>
/// <param name="BookingStatusCode">Persisted booking status code (legacy column "booking_status").</param>
/// <param name="NightlyRate">Nightly rate applied to the reservation (legacy column "nightly_rate").</param>
/// <param name="TotalAmount">Total amount of the reservation (legacy column "total_amount").</param>
/// <param name="Version">Row version of the reservation (legacy column "version").</param>
public sealed record ReservationListItemDto(
    long ReservationId,
    long GuestId,
    ReservationListGuestDto Guest,
    long RoomId,
    ReservationListRoomDto Room,
    long RatePlanId,
    ReservationListRatePlanDto RatePlan,
    DateOnly CheckInDate,
    DateOnly CheckOutDate,
    [property: JsonPropertyName("bookingStatus")] string BookingStatusCode,
    decimal NightlyRate,
    decimal TotalAmount,
    int Version)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE

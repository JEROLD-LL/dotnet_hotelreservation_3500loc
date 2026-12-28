// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Reservation detail returned by the legacy <c>FrontDeskController.ShowReservation</c> data lookup:
/// the reservation with its guest and room, and the invoice generated for the stay when one exists.
/// Composed from the <see cref="Domain.Entities.Reservation"/> entity, <see cref="GuestDto"/>, <see cref="RoomDto"/>
/// and <see cref="InvoiceDto"/> (legacy <c>ViewBag.reservation</c> and <c>ViewBag.invoice</c>).
/// </summary>
/// <param name="ReservationId">Identifier of the reservation (legacy column "reservation_id").</param>
/// <param name="RatePlanId">Identifier of the rate plan the reservation uses (legacy column "rate_plan_id").</param>
/// <param name="CheckInDate">Check-in date (legacy column "check_in_date", type date).</param>
/// <param name="CheckOutDate">Check-out date (legacy column "check_out_date", type date).</param>
/// <param name="BookingStatusCode">Persisted booking status code (legacy column "booking_status").</param>
/// <param name="NightlyRate">Nightly rate applied to the reservation (legacy column "nightly_rate").</param>
/// <param name="TotalAmount">Total amount of the reservation (legacy column "total_amount").</param>
/// <param name="Version">Row version of the reservation (legacy column "version").</param>
/// <param name="Guest">Guest linked to the reservation.</param>
/// <param name="Room">Room linked to the reservation.</param>
/// <param name="Invoice">Invoice generated for the stay, or <c>null</c> when none exists yet.</param>
public sealed record ReservationDetailDto(
    long ReservationId,
    long RatePlanId,
    DateOnly CheckInDate,
    DateOnly CheckOutDate,
    string BookingStatusCode,
    decimal NightlyRate,
    decimal TotalAmount,
    int Version,
    GuestDto Guest,
    RoomDto Room,
    InvoiceDto? Invoice)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE

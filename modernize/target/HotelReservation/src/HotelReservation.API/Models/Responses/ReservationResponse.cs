// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Reservation state and details returned inside <see cref="ReservationDetailResponse"/>
/// (legacy <c>ViewBag.reservation</c>). Property names follow the API contract (snake_case).
/// </summary>
/// <param name="ReservationId">Identifier of the reservation (<c>reservation_id</c>).</param>
/// <param name="GuestId">Identifier of the guest (<c>guest_id</c>).</param>
/// <param name="RoomId">Identifier of the room (<c>room_id</c>).</param>
/// <param name="RatePlanId">Identifier of the rate plan (<c>rate_plan_id</c>).</param>
/// <param name="CheckInDate">Check-in date (<c>check_in_date</c>, yyyy-MM-dd).</param>
/// <param name="CheckOutDate">Check-out date (<c>check_out_date</c>, yyyy-MM-dd).</param>
/// <param name="BookingStatus">Booking status, e.g. PENDING, CONFIRMED, CHECKED_IN, CHECKED_OUT or CANCELLED (<c>booking_status</c>).</param>
/// <param name="NightlyRate">Nightly rate applied to the reservation (<c>nightly_rate</c>).</param>
/// <param name="TotalAmount">Total amount of the reservation (<c>total_amount</c>).</param>
/// <param name="Version">Row version of the reservation (<c>version</c>).</param>
/// <param name="Guest">Guest linked to the reservation (<c>guest</c>).</param>
/// <param name="Room">Room linked to the reservation (<c>room</c>).</param>
public sealed record ReservationResponse(
    [property: JsonPropertyName("reservation_id")] long ReservationId,
    [property: JsonPropertyName("guest_id")] long GuestId,
    [property: JsonPropertyName("room_id")] long RoomId,
    [property: JsonPropertyName("rate_plan_id")] long RatePlanId,
    [property: JsonPropertyName("check_in_date")] DateOnly CheckInDate,
    [property: JsonPropertyName("check_out_date")] DateOnly CheckOutDate,
    [property: JsonPropertyName("booking_status")] string BookingStatus,
    [property: JsonPropertyName("nightly_rate")] decimal NightlyRate,
    [property: JsonPropertyName("total_amount")] decimal TotalAmount,
    [property: JsonPropertyName("version")] int Version,
    [property: JsonPropertyName("guest")] GuestSummaryResponse Guest,
    [property: JsonPropertyName("room")] RoomSummaryResponse Room)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

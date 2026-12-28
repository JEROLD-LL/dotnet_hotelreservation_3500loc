// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Reservation object returned by the confirm reservation endpoint (<c>reservation</c> in the response body).
/// Contains the saved reservation state only (no guest or room navigations), property names follow the API contract (camelCase).
/// </summary>
/// <param name="ReservationId">Identifier of the reservation (<c>reservationId</c>).</param>
/// <param name="GuestId">Identifier of the guest (<c>guestId</c>).</param>
/// <param name="RoomId">Identifier of the room (<c>roomId</c>).</param>
/// <param name="RatePlanId">Identifier of the rate plan (<c>ratePlanId</c>).</param>
/// <param name="CheckInDate">Check-in date (<c>checkInDate</c>, yyyy-MM-dd).</param>
/// <param name="CheckOutDate">Check-out date (<c>checkOutDate</c>, yyyy-MM-dd).</param>
/// <param name="BookingStatus">Booking status after the change, e.g. <c>CONFIRMED</c> (<c>bookingStatus</c>).</param>
/// <param name="NightlyRate">Nightly rate applied to the reservation (<c>nightlyRate</c>).</param>
/// <param name="TotalAmount">Total amount of the reservation (<c>totalAmount</c>).</param>
/// <param name="Version">Row version of the reservation (<c>version</c>).</param>
public sealed record ReservationStateResponse(
    [property: JsonPropertyName("reservationId")] long ReservationId,
    [property: JsonPropertyName("guestId")] long GuestId,
    [property: JsonPropertyName("roomId")] long RoomId,
    [property: JsonPropertyName("ratePlanId")] long RatePlanId,
    [property: JsonPropertyName("checkInDate")] DateOnly CheckInDate,
    [property: JsonPropertyName("checkOutDate")] DateOnly CheckOutDate,
    [property: JsonPropertyName("bookingStatus")] string BookingStatus,
    [property: JsonPropertyName("nightlyRate")] decimal NightlyRate,
    [property: JsonPropertyName("totalAmount")] decimal TotalAmount,
    [property: JsonPropertyName("version")] int Version)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

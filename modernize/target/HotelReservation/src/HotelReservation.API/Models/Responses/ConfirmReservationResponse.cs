// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Success body returned by the confirm reservation endpoint (legacy <c>RunState(..., "Confirmed")</c> success message).
/// Shape: <c>{ "message": "Confirmed", "reservation": { ... } }</c> as defined by the API contract.
/// </summary>
/// <param name="Message">Success message (<c>Confirmed</c>).</param>
/// <param name="Reservation">Saved reservation with <c>bookingStatus</c> set to <c>CONFIRMED</c>.</param>
public sealed record ConfirmReservationResponse(
    [property: JsonPropertyName("message")] string Message,
    [property: JsonPropertyName("reservation")] ReservationStateResponse Reservation)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

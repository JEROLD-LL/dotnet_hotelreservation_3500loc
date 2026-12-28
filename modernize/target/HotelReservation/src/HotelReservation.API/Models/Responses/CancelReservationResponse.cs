// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Success body returned by the cancel reservation endpoint (legacy <c>RunState(..., "Cancelled")</c> success message).
/// Shape: <c>{ "message": "Cancelled", "reservationId": 1001 }</c> as defined by the API contract.
/// </summary>
/// <param name="Message">Success message (<c>Cancelled</c>).</param>
/// <param name="ReservationId">Identifier of the reservation that was cancelled.</param>
public sealed record CancelReservationResponse(
    [property: JsonPropertyName("message")] string Message,
    [property: JsonPropertyName("reservationId")] long ReservationId)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body for the room save endpoint, shaped as <c>{ "message": ..., "fallbackUrl": ... }</c>.
/// Returned for validation failures (HTTP 400) and unexpected internal errors (HTTP 500).
/// </summary>
/// <param name="Message">Human-readable reason for the failure.</param>
/// <param name="FallbackUrl">Admin rooms URL the client should continue from (legacy redirect target <c>/admin/rooms</c>).</param>
public sealed record SaveRoomErrorResponse(
    string Message,
    string FallbackUrl)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

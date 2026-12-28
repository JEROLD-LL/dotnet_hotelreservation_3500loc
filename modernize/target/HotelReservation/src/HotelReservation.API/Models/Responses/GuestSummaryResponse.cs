// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Guest summary embedded in <see cref="ReservationResponse"/> (legacy <c>Guest</c> of the reservation).
/// </summary>
/// <param name="GuestId">Identifier of the guest (<c>guest_id</c>).</param>
/// <param name="FullName">Full name of the guest, given name followed by family name (<c>full_name</c>).</param>
public sealed record GuestSummaryResponse(
    [property: JsonPropertyName("guest_id")] long GuestId,
    [property: JsonPropertyName("full_name")] string FullName)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

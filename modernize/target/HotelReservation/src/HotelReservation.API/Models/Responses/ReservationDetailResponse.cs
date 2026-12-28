// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Reservation detail returned by <c>GET /api/reservations/{reservation_id}</c>
/// (migrated from legacy <c>FrontDeskController.ShowReservation</c>, which rendered ViewBag.reservation and ViewBag.invoice).
/// Property names follow the API contract (snake_case).
/// </summary>
/// <param name="Reservation">Reservation with its guest and room (<c>reservation</c>).</param>
/// <param name="Invoice">Invoice generated for the stay, or <c>null</c> when none exists yet (<c>invoice</c>).</param>
public sealed record ReservationDetailResponse(
    [property: JsonPropertyName("reservation")] ReservationResponse Reservation,
    [property: JsonPropertyName("invoice")] InvoiceResponse? Invoice)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

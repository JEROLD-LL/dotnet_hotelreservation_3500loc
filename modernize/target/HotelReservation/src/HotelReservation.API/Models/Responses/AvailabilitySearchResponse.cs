// NEW IMPORTS WILL BE ADDED HERE
using System.Collections.Generic;
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Availability search result (legacy <c>FrontDeskController.CheckAvailability</c> page data carried in <c>ViewBag</c>).
/// Property names keep the legacy ViewBag keys.
/// </summary>
/// <param name="Rooms">Rooms of the requested room type that are free for the stay (<c>rooms</c>).</param>
/// <param name="RatePlans">Rate plans of the requested room type (<c>ratePlans</c>).</param>
/// <param name="Quote">Price quote of the first rate plan, or null when the room type has no rate plan (<c>quote</c>).</param>
/// <param name="RoomTypeId">Requested room type identifier (<c>room_type_id</c>).</param>
/// <param name="CheckInDate">Check-in date in yyyy-MM-dd format (<c>check_in_date</c>).</param>
/// <param name="CheckOutDate">Check-out date in yyyy-MM-dd format (<c>check_out_date</c>).</param>
/// <param name="Guests">All guests (<c>guests</c>).</param>
/// <param name="RoomTypes">All room types (<c>roomTypes</c>).</param>
public sealed record AvailabilitySearchResponse(
    [property: JsonPropertyName("rooms")] IReadOnlyList<AvailableRoomResponse> Rooms,
    [property: JsonPropertyName("ratePlans")] IReadOnlyList<RatePlanResponse> RatePlans,
    [property: JsonPropertyName("quote")] PriceBreakdownResponse? Quote,
    [property: JsonPropertyName("room_type_id")] long RoomTypeId,
    [property: JsonPropertyName("check_in_date")] string CheckInDate,
    [property: JsonPropertyName("check_out_date")] string CheckOutDate,
    [property: JsonPropertyName("guests")] IReadOnlyList<GuestResponse> Guests,
    [property: JsonPropertyName("roomTypes")] IReadOnlyList<RoomTypeResponse> RoomTypes)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

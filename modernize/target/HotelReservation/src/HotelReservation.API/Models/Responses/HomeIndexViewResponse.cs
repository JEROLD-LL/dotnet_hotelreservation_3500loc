// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Front-desk home screen returned to anonymous and USER callers (legacy <c>View("Index")</c>).
/// </summary>
/// <param name="RoomTypes">Room types ordered by roomTypeId ascending (legacy <c>ViewBag.roomTypes</c>).</param>
/// <param name="Guests">Guests ordered by lastName then firstName (legacy <c>ViewBag.guests</c>).</param>
/// <param name="Reservations">Reservations ordered by reservationId descending, with guest, room, room type and rate plan (legacy <c>ViewBag.reservations</c>).</param>
public sealed record HomeIndexViewResponse(
    IReadOnlyList<RoomTypeResponse> RoomTypes,
    IReadOnlyList<GuestResponse> Guests,
    IReadOnlyList<ReservationListItemDto> Reservations) : HomeDashboardViewResponse("Index")
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Reservations;

/// <summary>
/// Command carrying the input of the legacy <c>ReservationService.CreateReservation</c> call
/// (guest, room, rate plan and stay dates).
/// </summary>
/// <param name="GuestId">Identifier of the guest making the booking.</param>
/// <param name="RoomId">Identifier of the room to book.</param>
/// <param name="RatePlanId">Identifier of the rate plan applied to the booking.</param>
/// <param name="CheckInDate">Requested check-in date.</param>
/// <param name="CheckOutDate">Requested check-out date.</param>
public sealed record CreateReservationCommand(
    long GuestId,
    long RoomId,
    long RatePlanId,
    DateTime CheckInDate,
    DateTime CheckOutDate)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE

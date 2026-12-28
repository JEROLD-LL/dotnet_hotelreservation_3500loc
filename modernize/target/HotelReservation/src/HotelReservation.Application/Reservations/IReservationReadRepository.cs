using HotelReservation.Domain.Enums;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Reservations;

/// <summary>
/// Read-side port for reservation lookups (migrated from the legacy <c>ReservationRepository</c> query methods).
/// Implemented with Dapper in the Infrastructure layer.
/// </summary>
public interface IReservationReadRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns the reservations of a room whose booking status is in the supplied list.
    /// Migrated from legacy <c>ReservationRepository.FindByRoomIdAndBookingStatusIn</c>
    /// (<c>codes = Codes(statuses); db.Reservations.Where(r => r.RoomId == roomId &amp;&amp; codes.Contains(r.BookingStatusCode)).ToList()</c>).
    /// Implemented as a Dapper SELECT in the Infrastructure layer.
    /// </summary>
    /// <param name="roomId">Identifier of the room.</param>
    /// <param name="statuses">Booking statuses to match (converted to persisted status codes).</param>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>The matching reservations (empty when none).</returns>
    Task<List<Reservation>> FindByRoomIdAndBookingStatusInAsync(
        long roomId,
        IList<BookingStatus> statuses,
        CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the reservation with the given identifier, together with its guest, room, room type and rate plan,
    /// or <c>null</c> when no reservation matches.
    /// Migrated from legacy <c>ReservationRepository.FindById</c>
    /// (<c>db.Reservations.Include("Guest").Include("Room").Include("Room.RoomType").Include("RatePlan").FirstOrDefault(r => r.ReservationId == reservationId)</c>).
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation.</param>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>The matching reservation with its related entities loaded, or <c>null</c>.</returns>
    Task<Reservation?> FindByIdAsync(long reservationId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns all reservations, each with its guest, room, room type and rate plan loaded, ordered by
    /// reservation identifier in descending order.
    /// Migrated from legacy <c>ReservationRepository.FindAll</c>
    /// (<c>db.Reservations.Include("Guest").Include("Room").Include("Room.RoomType").Include("RatePlan").OrderByDescending(r => r.ReservationId).ToList()</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>All reservations (empty when none exist), newest reservation identifier first.</returns>
    Task<List<Reservation>> FindAllAsync(CancellationToken cancellationToken);
}

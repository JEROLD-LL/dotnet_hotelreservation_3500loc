// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.Reservations;

/// <summary>
/// Write-side port for reservation persistence and overlap locking (EF Core in Infrastructure).
/// Migrated from legacy <c>ReservationRepository.LockOverlapping</c> and <c>ReservationRepository.Save</c>.
/// </summary>
public interface IReservationWriteRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns the reservations of a room whose booking status is in the supplied list.
    /// Migrated from legacy <c>ReservationRepository.FindByRoomIdAndBookingStatusIn</c>
    /// (<c>db.Reservations.Where(r => r.RoomId == roomId &amp;&amp; codes.Contains(r.BookingStatusCode)).ToList()</c>).
    /// </summary>
    /// <param name="roomId">Identifier of the room.</param>
    /// <param name="statuses">Booking statuses to match.</param>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>The matching reservations (empty when none).</returns>
    Task<IReadOnlyList<Reservation>> FindByRoomIdAndBookingStatusInAsync(
        long roomId,
        IList<BookingStatus> statuses,
        CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the reservations of a room whose status is in the supplied list and whose stay overlaps
    /// the requested window, locking the rows (UPDLOCK, ROWLOCK).
    /// Migrated from legacy <c>ReservationRepository.LockOverlapping</c>.
    /// </summary>
    /// <param name="roomId">Identifier of the room.</param>
    /// <param name="checkInDate">Requested check-in date.</param>
    /// <param name="checkOutDate">Requested check-out date.</param>
    /// <param name="statuses">Booking statuses that hold a room.</param>
    /// <param name="cancellationToken">Token used to cancel the query.</param>
    /// <returns>The overlapping reservations (empty when none).</returns>
    Task<IReadOnlyList<Reservation>> LockOverlappingAsync(
        long roomId,
        DateTime checkInDate,
        DateTime checkOutDate,
        IReadOnlyList<BookingStatus> statuses,
        CancellationToken cancellationToken);

    /// <summary>
    /// Inserts a new reservation (identifier 0) or, for an existing one, increments its version,
    /// then saves the changes. Migrated from legacy <c>ReservationRepository.Save</c>.
    /// </summary>
    /// <param name="entity">Reservation to persist.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The persisted reservation.</returns>
    Task<Reservation> SaveAsync(Reservation entity, CancellationToken cancellationToken);
}

// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.FrontDesk;

/// <summary>
/// Contract for the front-desk check-in and check-out workflow.
/// Migrated from the legacy <c>HotelReservation.Services.CheckInService</c> class.
/// Internal backend service only: no HTTP endpoint is exposed for these operations.
/// </summary>
public interface ICheckInService
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Processes the check-in of a reservation inside one local transaction: the reservation is loaded,
    /// its booking status moves from CONFIRMED to CHECKED_IN, the room is set to OCCUPIED, both are saved,
    /// the check-in is audited and the transaction is committed.
    /// Migrated from legacy <c>CheckInService.ProcessCheckIn(long reservationId)</c>.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation being checked in.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved reservation after check-in.</returns>
    Task<Reservation> ProcessCheckInAsync(long reservationId, CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Processes the check-out of a reservation inside one local transaction: the reservation is loaded,
    /// its booking status moves from CHECKED_IN to CHECKED_OUT, the room is set to AVAILABLE, both are saved,
    /// the invoice is generated, the check-out is audited and the transaction is committed.
    /// Migrated from legacy <c>CheckInService.ProcessCheckOut(long reservationId)</c>.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation being checked out.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The invoice generated for the checked-out reservation.</returns>
    Task<Invoice> ProcessCheckOutAsync(long reservationId, CancellationToken cancellationToken);
}

using HotelReservation.Application.DTOs;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Reservations;

/// <summary>
/// Contract for reservation lifecycle use cases. Migrated from legacy <c>ReservationService</c>.
/// Internal service contract only: it is not exposed as an HTTP endpoint.
/// </summary>
public interface IReservationService
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Confirms a reservation: loads it by identifier, guards the PENDING -> CONFIRMED transition,
    /// saves the reservation and records the confirm audit entry, all inside one local transaction.
    /// Migrated from legacy <c>ReservationService.ConfirmReservation</c>. Internal backend method only;
    /// it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation to confirm.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved reservation.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">Thrown when the reservation does not exist.</exception>
    /// <exception cref="HotelReservation.Application.Exceptions.InvalidStateException">Thrown when the reservation is not PENDING.</exception>
    Task<Reservation> ConfirmReservationAsync(long reservationId, CancellationToken cancellationToken);

    /// <summary>
    /// Cancels a reservation: loads it by identifier, guards the cancel transition (allowed only from PENDING or CONFIRMED),
    /// saves the reservation with booking status CANCELLED and records the cancel audit entry, all inside one local transaction.
    /// Migrated from legacy <c>ReservationService.CancelReservation</c>. Internal backend method only;
    /// it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation to cancel.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved reservation.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">Thrown when the reservation does not exist.</exception>
    /// <exception cref="HotelReservation.Application.Exceptions.InvalidStateException">Thrown when the reservation is neither PENDING nor CONFIRMED.</exception>
    Task<Reservation> CancelReservationAsync(long reservationId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns all reservations, each with its guest, room, room type and rate plan loaded, ordered by
    /// reservation identifier in descending order.
    /// Migrated from legacy <c>ReservationRepository.FindAll</c> (called by the legacy controllers as
    /// <c>App.Reservations.FindAll()</c>). Internal backend method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>All reservations (empty when none exist), newest reservation identifier first.</returns>
    Task<List<Reservation>> FindAllReservationsAsync(CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Creates a PENDING reservation after validating the stay dates, the guest, the rate plan and the room,
    /// rejecting maintenance or out-of-service rooms, rate plans that do not apply to the room type and
    /// overlapping active bookings, then prices the stay and records the audit entry.
    /// Migrated from legacy <c>ReservationService.CreateReservation</c>.
    /// </summary>
    /// <param name="command">Guest, room, rate plan and stay dates of the new reservation.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved reservation.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">Input or business rule violation (HTTP 400 at the boundary).</exception>
    Task<Reservation> CreateReservationAsync(CreateReservationCommand command, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the reservation with its guest and room, and the invoice generated for the stay when one exists.
    /// Migrated from legacy <c>FrontDeskController.ShowReservation(long reservation_id)</c>:
    /// the reservation is loaded by identifier (<c>App.Reservations.FindById</c>); when it does not exist
    /// <c>ValidationException("Reservation not found")</c> is raised; otherwise the invoice of the reservation is loaded
    /// (<c>App.Invoices.FindByReservationId</c>) and the invoice is <c>null</c> when the stay has not been invoiced yet.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The reservation detail DTO.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">Thrown with "Reservation not found" when the reservation does not exist.</exception>
    Task<ReservationDetailDto> GetReservationDetailAsync(long reservationId, CancellationToken cancellationToken);
}

using HotelReservation.Application.Exceptions;
using HotelReservation.Domain.Enums;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Reservations;

/// <summary>
/// Stateless guard and classification helpers for the reservation booking lifecycle
/// (PENDING -> CONFIRMED -> CHECKED_IN -> CHECKED_OUT, cancel from PENDING/CONFIRMED).
/// Migrated from the legacy <c>HotelReservation.Services.ReservationStateMachine</c> class.
/// Internal backend helper only; not exposed as an HTTP endpoint.
/// </summary>
public static class ReservationStateMachine
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns true when the booking status occupies a room for overlap purposes
    /// (PENDING, CONFIRMED or CHECKED_IN). CHECKED_OUT and CANCELLED are not active.
    /// </summary>
    /// <param name="status">Current booking status of the reservation.</param>
    /// <returns><c>true</c> if the status is PENDING, CONFIRMED or CHECKED_IN; otherwise <c>false</c>.</returns>
    public static bool IsActiveOverlapStatus(BookingStatus status)
    {
        return status == BookingStatus.PENDING
            || status == BookingStatus.CONFIRMED
            || status == BookingStatus.CHECKED_IN;
    }

    /// <summary>
    /// Guards the check-in transition. Only a CONFIRMED booking may be checked in;
    /// any other status is rejected with an <see cref="InvalidStateException"/> (HTTP 409 at the API boundary).
    /// Migrated from the legacy <c>ReservationStateMachine.CheckIn</c> method.
    /// </summary>
    /// <param name="current">Current booking status of the reservation.</param>
    /// <returns>The new booking status <see cref="BookingStatus.CHECKED_IN"/>.</returns>
    /// <exception cref="InvalidStateException">Thrown when <paramref name="current"/> is not CONFIRMED.</exception>
    public static BookingStatus CheckIn(BookingStatus current)
    {
        if (current != BookingStatus.CONFIRMED)
        {
            throw new InvalidStateException("processCheckIn requires booking_status CONFIRMED, found " + current);
        }

        return BookingStatus.CHECKED_IN;
    }

    /// <summary>
    /// Validates that a reservation can be cancelled and returns the resulting booking status.
    /// Cancel is allowed only from PENDING or CONFIRMED (legacy cancelReservation rule).
    /// </summary>
    /// <param name="current">Current booking status of the reservation.</param>
    /// <returns><see cref="BookingStatus.CANCELLED"/> when the transition is allowed.</returns>
    /// <exception cref="InvalidStateException">Thrown when the current status is neither PENDING nor CONFIRMED.</exception>
    public static BookingStatus Cancel(BookingStatus current)
    {
        if (current != BookingStatus.PENDING && current != BookingStatus.CONFIRMED)
        {
            throw new InvalidStateException("cancelReservation requires PENDING or CONFIRMED, found " + current);
        }

        return BookingStatus.CANCELLED;
    }

    /// <summary>
    /// Guards the check-out transition. Only a CHECKED_IN booking may be checked out.
    /// </summary>
    /// <param name="current">Current booking status of the reservation.</param>
    /// <returns>The next status, <see cref="BookingStatus.CHECKED_OUT"/>.</returns>
    /// <exception cref="InvalidStateException">Thrown when the current status is not CHECKED_IN.</exception>
    public static BookingStatus CheckOut(BookingStatus current)
    {
        if (current != BookingStatus.CHECKED_IN)
        {
            throw new InvalidStateException("processCheckOut requires booking_status CHECKED_IN, found " + current);
        }

        return BookingStatus.CHECKED_OUT;
    }

    /// <summary>
    /// Guards the transition into CONFIRMED. Only a PENDING reservation can be confirmed.
    /// Migrated from legacy <c>ReservationStateMachine.Confirm</c>; internal backend method only (no HTTP endpoint).
    /// </summary>
    /// <param name="current">Current booking status of the reservation.</param>
    /// <returns><see cref="BookingStatus.CONFIRMED"/> when the current status is PENDING.</returns>
    /// <exception cref="InvalidStateException">Thrown when the current status is not PENDING.</exception>
    public static BookingStatus Confirm(BookingStatus current)
    {
        if (current != BookingStatus.PENDING)
        {
            throw new InvalidStateException("confirmReservation requires booking_status PENDING, found " + current);
        }

        return BookingStatus.CONFIRMED;
    }

    // NEW METHODS GO HERE
}

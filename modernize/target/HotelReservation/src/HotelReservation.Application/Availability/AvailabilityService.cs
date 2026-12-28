using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.Common.Validation;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Domain.Services;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Availability;

/// <summary>
/// Availability use case (migrated from legacy <c>HotelReservation.Services.AvailabilityService</c>).
/// Internal backend service only; it intentionally exposes no HTTP endpoint.
/// </summary>
public class AvailabilityService : IAvailabilityService
{
    private readonly IRoomRepository _roomRepository;
    private readonly IReservationReadRepository _reservationRepository;
    private readonly IAuditLog _auditLog;

    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the availability service with its repositories and audit log (injected via DI).
    /// </summary>
    /// <param name="roomRepository">Room lookup by room type and status (legacy <c>roomRepository</c>).</param>
    /// <param name="reservationRepository">Reservation lookup by room and booking status (legacy <c>reservationRepository</c>).</param>
    /// <param name="auditLog">Audit log for availability checks (legacy <c>auditLog</c>).</param>
    public AvailabilityService(
        IRoomRepository roomRepository,
        IReservationReadRepository reservationRepository,
        IAuditLog auditLog)
    {
        _roomRepository = roomRepository ?? throw new ArgumentNullException(nameof(roomRepository));
        _reservationRepository = reservationRepository ?? throw new ArgumentNullException(nameof(reservationRepository));
        _auditLog = auditLog ?? throw new ArgumentNullException(nameof(auditLog));
    }

    /// <summary>
    /// Finds the rooms of a room type that are free for the requested stay.
    /// Migrated from legacy <c>AvailabilityService.CheckAvailability</c>; the control flow is kept identical.
    /// </summary>
    /// <param name="roomTypeId">Identifier of the requested room type.</param>
    /// <param name="checkInDate">Requested check-in date.</param>
    /// <param name="checkOutDate">Requested check-out date.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The free rooms (empty when none).</returns>
    public async Task<IReadOnlyList<Room>> CheckAvailabilityAsync(
        long roomTypeId,
        DateTime checkInDate,
        DateTime checkOutDate,
        CancellationToken cancellationToken)
    {
        ValidateDates(checkInDate, checkOutDate);
        List<RoomStatus> allowed = new List<RoomStatus>();
        allowed.Add(RoomStatus.AVAILABLE);
        allowed.Add(RoomStatus.OCCUPIED);
        IReadOnlyList<Room> candidates = await _roomRepository.FindByRoomTypeIdAndRoomStatusInAsync(roomTypeId, allowed, cancellationToken);
        List<Room> result = new List<Room>();
        List<BookingStatus> active = ActiveBookingStatuses.ActiveStatuses();
        int i;
        for (i = 0; i < candidates.Count; i++)
        {
            Room room = candidates[i];
            List<Reservation> activeRows = await _reservationRepository.FindByRoomIdAndBookingStatusInAsync(room.RoomId, active, cancellationToken);
            if (!ReservationOverlapPolicy.HasOverlap(activeRows, checkInDate, checkOutDate))
            {
                result.Add(room);
            }
        }
        _auditLog.Availability(roomTypeId, checkInDate.ToString("yyyy-MM-dd"), checkOutDate.ToString("yyyy-MM-dd"), result.Count);
        return result;
    }

    /// <summary>
    /// Validates the requested stay dates before any availability lookup.
    /// Delegates to the shared <see cref="CanonicalValidators.RequireStayDates"/> rule
    /// (legacy: <c>CanonicalValidators.RequireStayDates(checkInDate, checkOutDate)</c>).
    /// </summary>
    /// <param name="checkInDate">Requested check-in date.</param>
    /// <param name="checkOutDate">Requested check-out date.</param>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown when a date is missing or check-out is not after check-in.
    /// </exception>
    public static void ValidateDates(DateTime checkInDate, DateTime checkOutDate)
    {
        CanonicalValidators.RequireStayDates(checkInDate, checkOutDate);
    }

    // NEW METHODS GO HERE
}

using HotelReservation.Application.Billing;
using HotelReservation.Application.Mappings;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.Common.Validation;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Pricing;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.Reservations;

/// <summary>
/// Reservation lifecycle use case. Migrated from legacy <c>ReservationService.CreateReservation</c>.
/// Business rules, their order and their error messages are kept identical to the legacy implementation.
/// Data access goes through repository ports; the transaction is handled by <see cref="IUnitOfWork"/>.
/// </summary>
public sealed class ReservationService : IReservationService
{
    // NEW CONSTANTS GO HERE

    private readonly IUnitOfWork _unitOfWork;
    private readonly IGuestRepository _guestRepository;
    private readonly IRoomRepository _roomRepository;
    private readonly IRatePlanRepository _ratePlanRepository;
    private readonly IReservationWriteRepository _reservationRepository;
    private readonly IPricingEngine _pricingEngine;
    private readonly IAuditLog _auditLog;
    private readonly IReservationReadRepository _reservationReadRepository;
    private readonly IBillingService _billingService;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the reservation service with its collaborators (constructor injection).
    /// </summary>
    public ReservationService(
        IUnitOfWork unitOfWork,
        IGuestRepository guestRepository,
        IRoomRepository roomRepository,
        IRatePlanRepository ratePlanRepository,
        IReservationWriteRepository reservationRepository,
        IPricingEngine pricingEngine,
        IAuditLog auditLog,
        IReservationReadRepository reservationReadRepository,
        IBillingService billingService)
    {
        _unitOfWork = unitOfWork ?? throw new ArgumentNullException(nameof(unitOfWork));
        _guestRepository = guestRepository ?? throw new ArgumentNullException(nameof(guestRepository));
        _roomRepository = roomRepository ?? throw new ArgumentNullException(nameof(roomRepository));
        _ratePlanRepository = ratePlanRepository ?? throw new ArgumentNullException(nameof(ratePlanRepository));
        _reservationRepository = reservationRepository ?? throw new ArgumentNullException(nameof(reservationRepository));
        _pricingEngine = pricingEngine ?? throw new ArgumentNullException(nameof(pricingEngine));
        _auditLog = auditLog ?? throw new ArgumentNullException(nameof(auditLog));
        _reservationReadRepository = reservationReadRepository ?? throw new ArgumentNullException(nameof(reservationReadRepository));
        _billingService = billingService ?? throw new ArgumentNullException(nameof(billingService));
    }

    /// <inheritdoc />
    public async Task<ReservationDetailDto> GetReservationDetailAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: Reservation reservation = App.Reservations.FindById(reservation_id);
        Reservation? reservation = await _reservationReadRepository.FindByIdAsync(reservationId, cancellationToken);

        // Legacy: if (reservation == null) { throw new ValidationException("Reservation not found"); }
        if (reservation is null)
        {
            throw new ValidationException("Reservation not found");
        }

        // Legacy: ViewBag.invoice = App.Invoices.FindByReservationId(reservation_id);
        // The invoice is null when the stay has not been checked out yet (no invoice generated).
        Invoice? invoice = await _billingService.FindByReservationIdAsync(reservationId, cancellationToken);

        return ApplicationMappingProfile.ToDetailDto(reservation, invoice);
    }

    /// <summary>
    /// Loads the reservation with the given identifier or fails when it does not exist.
    /// Migrated from legacy private <c>ReservationService.Load</c>; private helper, not exposed as an endpoint.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation to load.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The reservation with its related entities loaded.</returns>
    /// <exception cref="ValidationException">Thrown when no reservation matches the identifier.</exception>
    private async Task<Reservation> LoadAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: Reservation reservation = this.reservationRepository.FindById(reservationId);
        Reservation? reservation = await _reservationReadRepository.FindByIdAsync(reservationId, cancellationToken);

        // Legacy: if (reservation == null) { throw new ValidationException("Reservation not found: " + reservationId); }
        if (reservation is null)
        {
            throw new ValidationException("Reservation not found: " + reservationId);
        }

        // Legacy: return reservation;
        return reservation;
    }

    /// <inheritdoc />
    public async Task<Reservation> ConfirmReservationAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: using (DbContextTransaction scope = LocalTx.Begin(this.db)) { ... }
        // A null scope means an ambient transaction already exists; disposing without commit rolls back (legacy using semantics).
        await using ILocalTransactionScope? scope = await _unitOfWork.BeginLocalTransactionAsync(cancellationToken);

        // Legacy: Reservation reservation = Load(reservationId);
        Reservation reservation = await LoadAsync(reservationId, cancellationToken);

        // Legacy: reservation.BookingStatus = ReservationStateMachine.Confirm(reservation.BookingStatus);
        // BookingStatus is a derived getter over BookingStatusCode, so the code is written back through StatusCodec.
        reservation.BookingStatusCode = StatusCodec.Code(ReservationStateMachine.Confirm(reservation.BookingStatus));

        // Legacy: Reservation saved = this.reservationRepository.Save(reservation);
        Reservation saved = await _reservationRepository.SaveAsync(reservation, cancellationToken);

        // Legacy: this.auditLog.Confirm(reservationId);
        _auditLog.Confirm(reservationId);

        // Legacy: LocalTx.Complete(scope);
        if (scope is not null)
        {
            await scope.CommitAsync(cancellationToken);
        }

        // Legacy: return saved;
        return saved;
    }

    /// <inheritdoc />
    public async Task<Reservation> CancelReservationAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: using (DbContextTransaction scope = LocalTx.Begin(this.db)) { ... }
        // A null scope means an ambient transaction already exists; disposing without commit rolls back (legacy using semantics).
        await using ILocalTransactionScope? scope = await _unitOfWork.BeginLocalTransactionAsync(cancellationToken);

        // Legacy: Reservation reservation = Load(reservationId);
        Reservation reservation = await LoadAsync(reservationId, cancellationToken);

        // Legacy: reservation.BookingStatus = ReservationStateMachine.Cancel(reservation.BookingStatus);
        // BookingStatus is a derived getter over BookingStatusCode, so the code is written back through StatusCodec.
        reservation.BookingStatusCode = StatusCodec.Code(ReservationStateMachine.Cancel(reservation.BookingStatus));

        // Legacy: Reservation saved = this.reservationRepository.Save(reservation);
        Reservation saved = await _reservationRepository.SaveAsync(reservation, cancellationToken);

        // Legacy: this.auditLog.Cancel(reservationId);
        _auditLog.Cancel(reservationId);

        // Legacy: LocalTx.Complete(scope);
        if (scope is not null)
        {
            await scope.CommitAsync(cancellationToken);
        }

        // Legacy: return saved;
        return saved;
    }

    /// <inheritdoc />
    public async Task<List<Reservation>> FindAllReservationsAsync(CancellationToken cancellationToken)
    {
        // Legacy: return App.Reservations.FindAll(); (ReservationRepository.FindAll, no business logic in between).
        return await _reservationReadRepository.FindAllAsync(cancellationToken);
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<Reservation> CreateReservationAsync(CreateReservationCommand command, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(command);

        // Legacy: AvailabilityService.ValidateDates(checkInDate, checkOutDate);  (body = CanonicalValidators.RequireStayDates)
        CanonicalValidators.RequireStayDates(command.CheckInDate, command.CheckOutDate);

        // Legacy: using (DbContextTransaction scope = LocalTx.Begin(this.db)) { ... }
        // A null scope means an ambient transaction already exists; disposing without commit rolls back (legacy using semantics).
        await using ILocalTransactionScope? scope = await _unitOfWork.BeginLocalTransactionAsync(cancellationToken);

        Guest? guest = await _guestRepository.FindByIdAsync(command.GuestId, cancellationToken);
        if (guest is null)
        {
            throw new ValidationException("Guest not found: " + command.GuestId);
        }

        RatePlan? ratePlan = await _ratePlanRepository.FindByIdAsync(command.RatePlanId, cancellationToken);
        if (ratePlan is null)
        {
            throw new ValidationException("RatePlan not found: " + command.RatePlanId);
        }

        Room? room = await _roomRepository.LockByIdAsync(command.RoomId, cancellationToken);
        if (room is null)
        {
            throw new ValidationException("Room not found: " + command.RoomId);
        }

        // Legacy: room.RoomStatus (getter parsed from RoomStatusCode through StatusCodec)
        RoomStatus roomStatus = StatusCodec.ParseRoom(room.RoomStatusCode);
        if (roomStatus == RoomStatus.MAINTENANCE || roomStatus == RoomStatus.OUT_OF_SERVICE)
        {
            throw new ValidationException("Room is " + roomStatus + " and cannot be booked");
        }

        // Legacy: room.RoomTypeId != ratePlan.RoomTypeId  (room type reached through the loaded RoomType navigation)
        if (room.RoomType.RoomTypeId != ratePlan.RoomTypeId)
        {
            throw new ValidationException("RatePlan does not apply to this Room.room_type_id");
        }

        List<BookingStatus> active = new List<BookingStatus>();
        active.Add(BookingStatus.PENDING);
        active.Add(BookingStatus.CONFIRMED);
        active.Add(BookingStatus.CHECKED_IN);

        IReadOnlyList<Reservation> overlapping = await _reservationRepository.LockOverlappingAsync(
            command.RoomId, command.CheckInDate.Date, command.CheckOutDate.Date, active, cancellationToken);
        if (overlapping.Count > 0)
        {
            throw new ValidationException("DoubleBooking: overlapping active Reservation for room_id " + command.RoomId);
        }

        PriceBreakdownDto price = await _pricingEngine.CalculateReservationPriceAsync(
            room.RoomType.RoomTypeId,
            command.RatePlanId,
            command.CheckInDate.Date,
            command.CheckOutDate.Date,
            cancellationToken);

        // Legacy: reservation.GuestId / RoomId / RatePlanId are set from the loaded navigations (EF derives the foreign keys).
        Reservation reservation = new Reservation();
        reservation.Guest = guest;
        reservation.Room = room;
        reservation.RatePlan = ratePlan;
        reservation.CheckInDate = command.CheckInDate.Date;
        reservation.CheckOutDate = command.CheckOutDate.Date;
        reservation.BookingStatusCode = StatusCodec.Code(BookingStatus.PENDING);
        reservation.NightlyRate = price.NightlyRate;
        reservation.TotalAmount = price.TotalAmount;
        reservation.Version = 1;

        Reservation saved = await _reservationRepository.SaveAsync(reservation, cancellationToken);
        _auditLog.CreateReservation(saved.ReservationId, command.RoomId);

        // Legacy: LocalTx.Complete(scope)
        if (scope is not null)
        {
            await scope.CommitAsync(cancellationToken);
        }

        return saved;
    }
}

// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Billing;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.FrontDesk;

/// <summary>
/// Front-desk check-in and check-out workflow.
/// Migrated from legacy HotelReservation.Services.CheckInService.
/// Internal backend service only (no HTTP endpoint is exposed for <see cref="ProcessCheckInAsync"/> or <see cref="ProcessCheckOutAsync"/>).
/// </summary>
public sealed class CheckInService : ICheckInService
{
    // NEW CONSTANTS GO HERE

    private readonly IReservationReadRepository reservationReadRepository;
    private readonly IReservationWriteRepository reservationWriteRepository;
    private readonly IRoomRepository roomRepository;
    private readonly IBillingService billingService;
    private readonly IAuditLog auditLog;
    private readonly IUnitOfWork unitOfWork;
    private readonly IBusinessDateService businessDateService;

    /// <summary>
    /// Initializes a new instance of the <see cref="CheckInService"/> class.
    /// </summary>
    /// <param name="reservationReadRepository">Read repository used to load reservations (replaces legacy reservationRepository.FindById).</param>
    /// <param name="reservationWriteRepository">Write repository used to save reservations (replaces legacy reservationRepository.Save).</param>
    /// <param name="roomRepository">Room repository used to save rooms (replaces legacy roomRepository.Save).</param>
    /// <param name="billingService">Billing service used to generate the checked-out invoice.</param>
    /// <param name="auditLog">Audit log used to record the check-out.</param>
    /// <param name="unitOfWork">Unit of work that starts the local transaction (replaces legacy LocalTx.Begin(db)).</param>
    /// <param name="businessDateService">Business date service used to resolve the hotel business date (replaces legacy businessDateService.Today()).</param>
    public CheckInService(
        IReservationReadRepository reservationReadRepository,
        IReservationWriteRepository reservationWriteRepository,
        IRoomRepository roomRepository,
        IBillingService billingService,
        IAuditLog auditLog,
        IUnitOfWork unitOfWork,
        IBusinessDateService businessDateService)
    {
        this.reservationReadRepository = reservationReadRepository ?? throw new ArgumentNullException(nameof(reservationReadRepository));
        this.reservationWriteRepository = reservationWriteRepository ?? throw new ArgumentNullException(nameof(reservationWriteRepository));
        this.roomRepository = roomRepository ?? throw new ArgumentNullException(nameof(roomRepository));
        this.billingService = billingService ?? throw new ArgumentNullException(nameof(billingService));
        this.auditLog = auditLog ?? throw new ArgumentNullException(nameof(auditLog));
        this.unitOfWork = unitOfWork ?? throw new ArgumentNullException(nameof(unitOfWork));
        this.businessDateService = businessDateService ?? throw new ArgumentNullException(nameof(businessDateService));
    }

    // NEW ATTRIBUTES GO HERE

    /// <inheritdoc />
    public async Task<Invoice> ProcessCheckOutAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: using (DbContextTransaction scope = LocalTx.Begin(this.db)) { ... }
        // A null scope means an ambient transaction already exists; disposing without commit rolls back (legacy using semantics).
        await using ILocalTransactionScope? scope = await unitOfWork.BeginLocalTransactionAsync(cancellationToken);

        // Legacy: Reservation reservation = Load(reservationId);
        Reservation reservation = await LoadAsync(reservationId, cancellationToken);

        // Legacy: reservation.BookingStatus = ReservationStateMachine.CheckOut(reservation.BookingStatus);
        // BookingStatus is a derived getter over BookingStatusCode, so the code is written back through StatusCodec.
        reservation.BookingStatusCode = StatusCodec.Code(ReservationStateMachine.CheckOut(reservation.BookingStatus));

        // Legacy: Room room = reservation.Room;
        Room room = reservation.Room;

        // Legacy: room.RoomStatus = RoomStatus.AVAILABLE;
        // RoomStatus is persisted through RoomStatusCode, so the code is written through StatusCodec.
        room.RoomStatusCode = StatusCodec.Code(RoomStatus.AVAILABLE);

        // Legacy: this.roomRepository.Save(room);
        await roomRepository.SaveAsync(room, cancellationToken);

        // Legacy: this.reservationRepository.Save(reservation);
        await reservationWriteRepository.SaveAsync(reservation, cancellationToken);

        // Legacy: Invoice invoice = this.billingService.GenerateInvoice(reservationId);
        Invoice invoice = await billingService.GenerateInvoiceAsync(reservationId, cancellationToken);

        // Legacy: this.auditLog.CheckOut(reservationId, invoice.InvoiceId);
        auditLog.CheckOut(reservationId, invoice.InvoiceId);

        // Legacy: LocalTx.Complete(scope);
        if (scope is not null)
        {
            await scope.CommitAsync(cancellationToken);
        }

        // Legacy: return invoice;
        return invoice;
    }

    /// <summary>
    /// Loads a reservation by id. Throws a <see cref="ValidationException"/> when the reservation does not exist.
    /// Migrated from legacy <c>private Reservation Load(long reservationId)</c>.
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation to load.</param>
    /// <param name="cancellationToken">Cancellation token for the asynchronous data access call.</param>
    /// <returns>The reservation found for the given identifier.</returns>
    /// <exception cref="ValidationException">Thrown when no reservation exists for <paramref name="reservationId"/>.</exception>
    private async Task<Reservation> LoadAsync(long reservationId, CancellationToken cancellationToken)
    {
        Reservation? reservation = await this.reservationReadRepository.FindByIdAsync(reservationId, cancellationToken);
        if (reservation == null)
        {
            throw new ValidationException("Reservation not found: " + reservationId);
        }

        return reservation;
    }

    /// <inheritdoc />
    public async Task<Reservation> ProcessCheckInAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: using (DbContextTransaction scope = LocalTx.Begin(this.db)) { ... }
        // A null scope means an ambient transaction already exists; disposing without commit rolls back (legacy using semantics).
        await using ILocalTransactionScope? scope = await unitOfWork.BeginLocalTransactionAsync(cancellationToken);

        // Legacy: Reservation reservation = Load(reservationId);
        Reservation reservation = await LoadAsync(reservationId, cancellationToken);

        // Legacy: BookingStatus next = ReservationStateMachine.CheckIn(reservation.BookingStatus);
        BookingStatus next = ReservationStateMachine.CheckIn(reservation.BookingStatus);

        // Legacy: Room room = reservation.Room;
        Room room = reservation.Room;

        // Legacy: if (room.RoomStatus != RoomStatus.AVAILABLE) { throw new InvalidStateException(...); }
        // RoomStatus is persisted through RoomStatusCode, so the code is parsed through StatusCodec.
        RoomStatus currentRoomStatus = StatusCodec.ParseRoom(room.RoomStatusCode);
        if (currentRoomStatus != RoomStatus.AVAILABLE)
        {
            throw new InvalidStateException(
                "processCheckIn requires Room.room_status AVAILABLE, found " + currentRoomStatus);
        }

        // Legacy: DateTime businessDate = this.businessDateService.Today();
        DateTime businessDate = businessDateService.Today();

        // Legacy: if (businessDate < reservation.CheckInDate || !(businessDate < reservation.CheckOutDate)) { throw ... }
        if (businessDate < reservation.CheckInDate || !(businessDate < reservation.CheckOutDate))
        {
            throw new InvalidStateException(
                "processCheckIn requires business_date in [check_in_date, check_out_date)");
        }

        // Legacy: reservation.BookingStatus = next;
        // BookingStatus is a derived getter over BookingStatusCode, so the code is written back through StatusCodec.
        reservation.BookingStatusCode = StatusCodec.Code(next);

        // Legacy: room.RoomStatus = RoomStatus.OCCUPIED;
        room.RoomStatusCode = StatusCodec.Code(RoomStatus.OCCUPIED);

        // Legacy: this.roomRepository.Save(room);
        await roomRepository.SaveAsync(room, cancellationToken);

        // Legacy: Reservation saved = this.reservationRepository.Save(reservation);
        Reservation saved = await reservationWriteRepository.SaveAsync(reservation, cancellationToken);

        // Legacy: this.auditLog.CheckIn(reservationId);
        auditLog.CheckIn(reservationId);

        // Legacy: LocalTx.Complete(scope);
        if (scope is not null)
        {
            await scope.CommitAsync(cancellationToken);
        }

        // Legacy: return saved;
        return saved;
    }

    // NEW METHODS GO HERE
}

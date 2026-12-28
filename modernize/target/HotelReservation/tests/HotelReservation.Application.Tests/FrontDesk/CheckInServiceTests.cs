using HotelReservation.Application.Billing;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.FrontDesk;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.FrontDesk;

public sealed class CheckInServiceTests
{
    private readonly FakeReservationReadRepository _reservationRead = new();
    private readonly FakeReservationWriteRepository _reservationWrite = new();
    private readonly FakeRoomRepository _rooms = new();
    private readonly StubBillingService _billing = new();
    private readonly RecordingAuditLog _audit = new();
    private readonly FakeUnitOfWork _uow = new();
    private readonly FakeBusinessDateService _businessDate = new() { Date = new DateTime(2025, 6, 12) };
    private readonly CheckInService _service;

    public CheckInServiceTests()
    {
        _service = Create(_uow);
    }

    private CheckInService Create(FakeUnitOfWork uow) =>
        new(_reservationRead, _reservationWrite, _rooms, _billing, _audit, uow, _businessDate);

    private Reservation Seed(string bookingStatus, string roomStatus, long id = 10)
    {
        var reservation = new Reservation
        {
            ReservationId = id,
            BookingStatusCode = bookingStatus,
            CheckInDate = new DateTime(2025, 6, 10),
            CheckOutDate = new DateTime(2025, 6, 15),
            Room = new Room { RoomId = 2, RoomNumber = "201", RoomStatusCode = roomStatus },
        };
        _reservationRead.Store[id] = reservation;
        return reservation;
    }

    private sealed class StubBillingService : IBillingService
    {
        public Func<long, Task<Invoice>>? Generate { get; set; }

        public List<long> GenerateCalls { get; } = new();

        public Task<Invoice> GenerateInvoiceAsync(long reservationId, CancellationToken cancellationToken)
        {
            GenerateCalls.Add(reservationId);
            return Generate is null
                ? Task.FromResult(new Invoice { InvoiceId = 55, ReservationId = reservationId })
                : Generate(reservationId);
        }

        public Task<PaymentDto> RecordPaymentAsync(RecordPaymentCommand command, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<IReadOnlyList<InvoiceLineItemDto>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<IReadOnlyList<PaymentDto>> FindPaymentsByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<InvoiceDetailDto> GetInvoiceDetailAsync(long invoiceId, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<Invoice?> FindByReservationIdAsync(long reservationId, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<Reservation> GetInvoiceReservationAsync(long reservationId, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<byte[]> GenerateInvoicePdfAsync(long invoiceId, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<bool> ExistsByReservationIdAsync(long reservationId, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<IReadOnlyList<PaymentDto>> FindByInvoiceIdAndPaymentStatusAsync(long invoiceId, PaymentStatus status, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<decimal> RemainingBalanceAsync(Invoice invoice, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<IReadOnlyList<InvoiceRowDto>> ListInvoiceRowsAsync(CancellationToken cancellationToken) =>
            Task.FromResult<IReadOnlyList<InvoiceRowDto>>(new List<InvoiceRowDto>());
    }

    // ---- constructor

    [Fact]
    public void Constructor_NullDependency_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new CheckInService(null!, _reservationWrite, _rooms, _billing, _audit, _uow, _businessDate));
        Assert.Throws<ArgumentNullException>(() => new CheckInService(_reservationRead, null!, _rooms, _billing, _audit, _uow, _businessDate));
        Assert.Throws<ArgumentNullException>(() => new CheckInService(_reservationRead, _reservationWrite, null!, _billing, _audit, _uow, _businessDate));
        Assert.Throws<ArgumentNullException>(() => new CheckInService(_reservationRead, _reservationWrite, _rooms, null!, _audit, _uow, _businessDate));
        Assert.Throws<ArgumentNullException>(() => new CheckInService(_reservationRead, _reservationWrite, _rooms, _billing, null!, _uow, _businessDate));
        Assert.Throws<ArgumentNullException>(() => new CheckInService(_reservationRead, _reservationWrite, _rooms, _billing, _audit, null!, _businessDate));
        Assert.Throws<ArgumentNullException>(() => new CheckInService(_reservationRead, _reservationWrite, _rooms, _billing, _audit, _uow, null!));
    }

    // ---- ProcessCheckInAsync

    [Fact]
    public async Task ProcessCheckIn_ConfirmedReservationOnAvailableRoom_MovesToCheckedInAndOccupiesRoom()
    {
        var reservation = Seed("CONFIRMED", "AVAILABLE");

        var saved = await _service.ProcessCheckInAsync(10, CancellationToken.None);

        Assert.Same(reservation, saved);
        Assert.Equal("CHECKED_IN", saved.BookingStatusCode);
        Assert.Equal(BookingStatus.CHECKED_IN, saved.BookingStatus);
        Assert.Equal("OCCUPIED", reservation.Room.RoomStatusCode);
        Assert.Same(reservation.Room, _rooms.Saved);
        Assert.Same(reservation, _reservationWrite.Saved);
    }

    [Fact]
    public async Task ProcessCheckIn_Success_AuditsCommitsAndDisposesScope()
    {
        Seed("CONFIRMED", "AVAILABLE");

        await _service.ProcessCheckInAsync(10, CancellationToken.None);

        Assert.Equal(new[] { "checkin:10" }, _audit.Entries);
        Assert.Equal(1, _uow.BeginCount);
        Assert.Equal(1, _uow.Scope!.CommitCount);
        Assert.True(_uow.Scope.Disposed);
    }

    [Theory]
    [InlineData("2025-06-10")]
    [InlineData("2025-06-14")]
    public async Task ProcessCheckIn_BusinessDateInsideStayWindow_Succeeds(string date)
    {
        Seed("CONFIRMED", "AVAILABLE");
        _businessDate.Date = DateTime.Parse(date);

        var saved = await _service.ProcessCheckInAsync(10, CancellationToken.None);

        Assert.Equal("CHECKED_IN", saved.BookingStatusCode);
    }

    [Fact]
    public async Task ProcessCheckIn_AmbientTransaction_SucceedsWithoutCommit()
    {
        Seed("CONFIRMED", "AVAILABLE");
        var ambient = new FakeUnitOfWork(ambientTransaction: true);
        var service = Create(ambient);

        var saved = await service.ProcessCheckInAsync(10, CancellationToken.None);

        Assert.Equal("CHECKED_IN", saved.BookingStatusCode);
        Assert.Equal(1, ambient.BeginCount);
        Assert.Equal(new[] { "checkin:10" }, _audit.Entries);
    }

    [Fact]
    public async Task ProcessCheckIn_ReservationNotFound_ThrowsValidationAndDoesNotCommit()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.ProcessCheckInAsync(404, CancellationToken.None));

        Assert.Equal("Reservation not found: 404", ex.Message);
        Assert.Equal(0, _uow.Scope!.CommitCount);
        Assert.True(_uow.Scope.Disposed);
        Assert.Empty(_audit.Entries);
        Assert.Null(_reservationWrite.Saved);
    }

    [Theory]
    [InlineData("PENDING")]
    [InlineData("CHECKED_IN")]
    [InlineData("CHECKED_OUT")]
    [InlineData("CANCELLED")]
    public async Task ProcessCheckIn_NotConfirmed_ThrowsInvalidStateAndChangesNothing(string status)
    {
        var reservation = Seed(status, "AVAILABLE");

        var ex = await Assert.ThrowsAsync<InvalidStateException>(() => _service.ProcessCheckInAsync(10, CancellationToken.None));

        Assert.Equal("processCheckIn requires booking_status CONFIRMED, found " + status, ex.Message);
        Assert.Equal(status, reservation.BookingStatusCode);
        Assert.Equal("AVAILABLE", reservation.Room.RoomStatusCode);
        Assert.Null(_rooms.Saved);
        Assert.Null(_reservationWrite.Saved);
        Assert.Empty(_audit.Entries);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    [Theory]
    [InlineData("OCCUPIED")]
    [InlineData("MAINTENANCE")]
    [InlineData("OUT_OF_SERVICE")]
    public async Task ProcessCheckIn_RoomNotAvailable_ThrowsInvalidState(string roomStatus)
    {
        var reservation = Seed("CONFIRMED", roomStatus);

        var ex = await Assert.ThrowsAsync<InvalidStateException>(() => _service.ProcessCheckInAsync(10, CancellationToken.None));

        Assert.Equal("processCheckIn requires Room.room_status AVAILABLE, found " + roomStatus, ex.Message);
        Assert.Equal("CONFIRMED", reservation.BookingStatusCode);
        Assert.Null(_reservationWrite.Saved);
        Assert.Empty(_audit.Entries);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    [Theory]
    [InlineData("2025-06-09")]
    [InlineData("2025-06-15")]
    [InlineData("2025-06-20")]
    public async Task ProcessCheckIn_BusinessDateOutsideStayWindow_ThrowsInvalidState(string date)
    {
        var reservation = Seed("CONFIRMED", "AVAILABLE");
        _businessDate.Date = DateTime.Parse(date);

        var ex = await Assert.ThrowsAsync<InvalidStateException>(() => _service.ProcessCheckInAsync(10, CancellationToken.None));

        Assert.Equal("processCheckIn requires business_date in [check_in_date, check_out_date)", ex.Message);
        Assert.Equal("CONFIRMED", reservation.BookingStatusCode);
        Assert.Equal("AVAILABLE", reservation.Room.RoomStatusCode);
        Assert.Null(_rooms.Saved);
        Assert.Empty(_audit.Entries);
        Assert.Equal(0, _uow.Scope!.CommitCount);
        Assert.True(_uow.Scope.Disposed);
    }

    [Fact]
    public async Task ProcessCheckIn_DoesNotGenerateInvoice()
    {
        Seed("CONFIRMED", "AVAILABLE");

        await _service.ProcessCheckInAsync(10, CancellationToken.None);

        Assert.Empty(_billing.GenerateCalls);
    }

    // ---- ProcessCheckOutAsync

    [Fact]
    public async Task ProcessCheckOut_CheckedInReservation_MovesToCheckedOutAndFreesRoom()
    {
        var reservation = Seed("CHECKED_IN", "OCCUPIED");

        var invoice = await _service.ProcessCheckOutAsync(10, CancellationToken.None);

        Assert.Equal(55, invoice.InvoiceId);
        Assert.Equal("CHECKED_OUT", reservation.BookingStatusCode);
        Assert.Equal("AVAILABLE", reservation.Room.RoomStatusCode);
        Assert.Same(reservation.Room, _rooms.Saved);
        Assert.Same(reservation, _reservationWrite.Saved);
    }

    [Fact]
    public async Task ProcessCheckOut_Success_GeneratesInvoiceAuditsAndCommits()
    {
        Seed("CHECKED_IN", "OCCUPIED");

        await _service.ProcessCheckOutAsync(10, CancellationToken.None);

        Assert.Equal(new long[] { 10 }, _billing.GenerateCalls);
        Assert.Equal(new[] { "checkout:10:55" }, _audit.Entries);
        Assert.Equal(1, _uow.BeginCount);
        Assert.Equal(1, _uow.Scope!.CommitCount);
        Assert.True(_uow.Scope.Disposed);
    }

    [Fact]
    public async Task ProcessCheckOut_ReturnsInvoiceFromBillingService()
    {
        Seed("CHECKED_IN", "OCCUPIED");
        var expected = new Invoice { InvoiceId = 901, ReservationId = 10 };
        _billing.Generate = _ => Task.FromResult(expected);

        var invoice = await _service.ProcessCheckOutAsync(10, CancellationToken.None);

        Assert.Same(expected, invoice);
        Assert.Equal(new[] { "checkout:10:901" }, _audit.Entries);
    }

    [Fact]
    public async Task ProcessCheckOut_AmbientTransaction_SucceedsWithoutCommit()
    {
        Seed("CHECKED_IN", "OCCUPIED");
        var ambient = new FakeUnitOfWork(ambientTransaction: true);
        var service = Create(ambient);

        var invoice = await service.ProcessCheckOutAsync(10, CancellationToken.None);

        Assert.Equal(55, invoice.InvoiceId);
        Assert.Equal(1, ambient.BeginCount);
    }

    [Fact]
    public async Task ProcessCheckOut_ReservationNotFound_ThrowsValidation()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.ProcessCheckOutAsync(404, CancellationToken.None));

        Assert.Equal("Reservation not found: 404", ex.Message);
        Assert.Empty(_billing.GenerateCalls);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    [Theory]
    [InlineData("PENDING")]
    [InlineData("CONFIRMED")]
    [InlineData("CHECKED_OUT")]
    [InlineData("CANCELLED")]
    public async Task ProcessCheckOut_NotCheckedIn_ThrowsInvalidStateAndChangesNothing(string status)
    {
        var reservation = Seed(status, "OCCUPIED");

        var ex = await Assert.ThrowsAsync<InvalidStateException>(() => _service.ProcessCheckOutAsync(10, CancellationToken.None));

        Assert.Equal("processCheckOut requires booking_status CHECKED_IN, found " + status, ex.Message);
        Assert.Equal(status, reservation.BookingStatusCode);
        Assert.Equal("OCCUPIED", reservation.Room.RoomStatusCode);
        Assert.Null(_rooms.Saved);
        Assert.Null(_reservationWrite.Saved);
        Assert.Empty(_billing.GenerateCalls);
        Assert.Empty(_audit.Entries);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    [Fact]
    public async Task ProcessCheckOut_InvoiceGenerationFails_PropagatesWithoutAuditOrCommit()
    {
        Seed("CHECKED_IN", "OCCUPIED");
        _billing.Generate = _ => throw new InvalidStateException("Invoice already exists for reservation_id 10");

        var ex = await Assert.ThrowsAsync<InvalidStateException>(() => _service.ProcessCheckOutAsync(10, CancellationToken.None));

        Assert.Equal("Invoice already exists for reservation_id 10", ex.Message);
        Assert.Empty(_audit.Entries);
        Assert.Equal(0, _uow.Scope!.CommitCount);
        Assert.True(_uow.Scope.Disposed);
    }
}

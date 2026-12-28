using HotelReservation.Application.Billing;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Reservations;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.Reservations;

public sealed class ReservationServiceTests
{
    private static readonly DateTime In = new(2025, 6, 10);
    private static readonly DateTime Out = new(2025, 6, 13);

    private readonly FakeUnitOfWork _uow;
    private readonly FakeGuestRepository _guests = new();
    private readonly FakeRoomRepository _rooms = new();
    private readonly FakeRatePlanRepository _ratePlans = new();
    private readonly FakeReservationWriteRepository _writeRepo = new();
    private readonly FakePricingEngine _pricing = new();
    private readonly RecordingAuditLog _audit = new();
    private readonly FakeReservationReadRepository _readRepo = new();
    private readonly FakeInvoiceReadRepository _invoiceRead = new();
    private readonly ReservationService _service;

    public ReservationServiceTests() : this(false)
    {
    }

    private ReservationServiceTests(bool ambientTransaction)
    {
        _uow = new FakeUnitOfWork(ambientTransaction);
        _service = BuildService(_uow);
        _guests.Store[1] = new Guest { GuestId = 1, FirstName = "Ada", LastName = "L", Email = "ada@x.com" };
        _ratePlans.Store[3] = new RatePlan { RatePlanId = 3, RoomTypeId = 20 };
        _rooms.Store[2] = new Room { RoomId = 2, RoomType = new RoomType { RoomTypeId = 20 }, RoomStatusCode = "AVAILABLE" };
    }

    private ReservationService BuildService(FakeUnitOfWork uow)
    {
        var billing = new BillingService(
            new FakeInvoiceWriteRepository(), new FakePaymentRepository(), new FakePaymentRepository(),
            new FakeInvoiceLineItemReadRepository(), _invoiceRead, uow, _audit, _readRepo, new FakeInvoicePdfGenerator(), new FakePricingEngine(), new FakeBusinessDateService());
        return new ReservationService(uow, _guests, _rooms, _ratePlans, _writeRepo, _pricing, _audit, _readRepo, billing);
    }

    private static CreateReservationCommand Command(DateTime? checkIn = null, DateTime? checkOut = null) =>
        new(1, 2, 3, checkIn ?? In, checkOut ?? Out);

    // ---- constructor guards

    [Fact]
    public void Constructor_NullDependency_ThrowsArgumentNullException()
    {
        var billing = new BillingService(
            new FakeInvoiceWriteRepository(), new FakePaymentRepository(), new FakePaymentRepository(),
            new FakeInvoiceLineItemReadRepository(), _invoiceRead, _uow, _audit, _readRepo, new FakeInvoicePdfGenerator(), new FakePricingEngine(), new FakeBusinessDateService());

        Assert.Throws<ArgumentNullException>(() =>
            new ReservationService(null!, _guests, _rooms, _ratePlans, _writeRepo, _pricing, _audit, _readRepo, billing));
        Assert.Throws<ArgumentNullException>(() =>
            new ReservationService(_uow, _guests, _rooms, _ratePlans, _writeRepo, null!, _audit, _readRepo, billing));
        Assert.Throws<ArgumentNullException>(() =>
            new ReservationService(_uow, _guests, _rooms, _ratePlans, _writeRepo, _pricing, _audit, _readRepo, null!));
    }

    // ---- CreateReservationAsync

    [Fact]
    public async Task CreateReservation_ValidCommand_SavesPendingReservationWithPricing()
    {
        _pricing.Result = new(120.50m, 361.50m);

        var saved = await _service.CreateReservationAsync(Command(In.AddHours(14), Out.AddHours(11)), CancellationToken.None);

        Assert.Equal(77, saved.ReservationId);
        Assert.Equal("PENDING", saved.BookingStatusCode);
        Assert.Equal(In, saved.CheckInDate);
        Assert.Equal(Out, saved.CheckOutDate);
        Assert.Equal(120.50m, saved.NightlyRate);
        Assert.Equal(361.50m, saved.TotalAmount);
        Assert.Equal(1, saved.Version);
        Assert.Same(_guests.Store[1], saved.Guest);
        Assert.Same(_rooms.Store[2], saved.Room);
        Assert.Same(_ratePlans.Store[3], saved.RatePlan);
    }

    [Fact]
    public async Task CreateReservation_ValidCommand_PricesWithRoomTypeAndDatePart()
    {
        await _service.CreateReservationAsync(Command(In.AddHours(14), Out.AddHours(11)), CancellationToken.None);

        Assert.Equal((20L, 3L, In, Out), _pricing.Request);
    }

    [Fact]
    public async Task CreateReservation_ValidCommand_LocksOverlapForActiveStatuses()
    {
        await _service.CreateReservationAsync(Command(), CancellationToken.None);

        Assert.Equal((2L, In, Out), _writeRepo.LockRequest);
        Assert.Equal(
            new[] { BookingStatus.PENDING, BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN },
            _writeRepo.LockedStatuses);
    }

    [Fact]
    public async Task CreateReservation_ValidCommand_AuditsAndCommitsTransaction()
    {
        await _service.CreateReservationAsync(Command(), CancellationToken.None);

        Assert.Equal(new[] { "create:77:2" }, _audit.Entries);
        Assert.Equal(1, _uow.Scope!.CommitCount);
        Assert.True(_uow.Scope.Disposed);
    }

    [Fact]
    public async Task CreateReservation_AmbientTransaction_DoesNotRequireScopeCommit()
    {
        var uow = new FakeUnitOfWork(ambientTransaction: true);
        var service = BuildService(uow);

        var saved = await service.CreateReservationAsync(Command(), CancellationToken.None);

        Assert.Equal(77, saved.ReservationId);
        Assert.Equal(1, uow.BeginCount);
    }

    [Fact]
    public async Task CreateReservation_NullCommand_Throws()
    {
        await Assert.ThrowsAsync<ArgumentNullException>(() => _service.CreateReservationAsync(null!, CancellationToken.None));
    }

    [Fact]
    public async Task CreateReservation_CheckOutNotAfterCheckIn_ThrowsBeforeStartingTransaction()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.CreateReservationAsync(Command(In, In), CancellationToken.None));

        Assert.Equal("check_out_date must be after check_in_date", ex.Message);
        Assert.Equal(0, _uow.BeginCount);
    }

    [Fact]
    public async Task CreateReservation_GuestMissing_ThrowsAndDoesNotCommit()
    {
        _guests.Store.Clear();

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.CreateReservationAsync(Command(), CancellationToken.None));

        Assert.Equal("Guest not found: 1", ex.Message);
        Assert.Equal(0, _uow.Scope!.CommitCount);
        Assert.True(_uow.Scope.Disposed);
        Assert.Null(_writeRepo.Saved);
    }

    [Fact]
    public async Task CreateReservation_RatePlanMissing_Throws()
    {
        _ratePlans.Store.Clear();

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.CreateReservationAsync(Command(), CancellationToken.None));

        Assert.Equal("RatePlan not found: 3", ex.Message);
    }

    [Fact]
    public async Task CreateReservation_RoomMissing_Throws()
    {
        _rooms.Store.Clear();

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.CreateReservationAsync(Command(), CancellationToken.None));

        Assert.Equal("Room not found: 2", ex.Message);
    }

    [Theory]
    [InlineData("MAINTENANCE")]
    [InlineData("OUT_OF_SERVICE")]
    public async Task CreateReservation_RoomUnbookableStatus_Throws(string status)
    {
        _rooms.Store[2].RoomStatusCode = status;

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.CreateReservationAsync(Command(), CancellationToken.None));

        Assert.Equal("Room is " + status + " and cannot be booked", ex.Message);
    }

    [Theory]
    [InlineData("AVAILABLE")]
    [InlineData("OCCUPIED")]
    public async Task CreateReservation_RoomBookableStatus_Succeeds(string status)
    {
        _rooms.Store[2].RoomStatusCode = status;

        var saved = await _service.CreateReservationAsync(Command(), CancellationToken.None);

        Assert.Equal("PENDING", saved.BookingStatusCode);
    }

    [Fact]
    public async Task CreateReservation_RatePlanForDifferentRoomType_Throws()
    {
        _ratePlans.Store[3].RoomTypeId = 99;

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.CreateReservationAsync(Command(), CancellationToken.None));

        Assert.Equal("RatePlan does not apply to this Room.room_type_id", ex.Message);
    }

    [Fact]
    public async Task CreateReservation_OverlappingActiveBooking_ThrowsDoubleBooking()
    {
        _writeRepo.Overlapping.Add(new Reservation { ReservationId = 5 });

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.CreateReservationAsync(Command(), CancellationToken.None));

        Assert.Equal("DoubleBooking: overlapping active Reservation for room_id 2", ex.Message);
        Assert.Null(_writeRepo.Saved);
        Assert.Empty(_audit.Entries);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    // ---- Confirm / Cancel

    private Reservation SeedReservation(string statusCode)
    {
        var r = new Reservation { ReservationId = 10, BookingStatusCode = statusCode };
        _readRepo.Store[10] = r;
        return r;
    }

    [Fact]
    public async Task ConfirmReservation_Pending_SavesConfirmedAuditsAndCommits()
    {
        SeedReservation("PENDING");

        var saved = await _service.ConfirmReservationAsync(10, CancellationToken.None);

        Assert.Equal("CONFIRMED", saved.BookingStatusCode);
        Assert.Same(saved, _writeRepo.Saved);
        Assert.Equal(new[] { "confirm:10" }, _audit.Entries);
        Assert.Equal(1, _uow.Scope!.CommitCount);
    }

    [Fact]
    public async Task ConfirmReservation_NotFound_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.ConfirmReservationAsync(404, CancellationToken.None));

        Assert.Equal("Reservation not found: 404", ex.Message);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    [Theory]
    [InlineData("CONFIRMED")]
    [InlineData("CANCELLED")]
    [InlineData("CHECKED_IN")]
    public async Task ConfirmReservation_NotPending_ThrowsInvalidStateWithoutSaving(string status)
    {
        SeedReservation(status);

        await Assert.ThrowsAsync<InvalidStateException>(() => _service.ConfirmReservationAsync(10, CancellationToken.None));

        Assert.Null(_writeRepo.Saved);
        Assert.Empty(_audit.Entries);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    [Theory]
    [InlineData("PENDING")]
    [InlineData("CONFIRMED")]
    public async Task CancelReservation_PendingOrConfirmed_SavesCancelledAuditsAndCommits(string status)
    {
        SeedReservation(status);

        var saved = await _service.CancelReservationAsync(10, CancellationToken.None);

        Assert.Equal("CANCELLED", saved.BookingStatusCode);
        Assert.Equal(new[] { "cancel:10" }, _audit.Entries);
        Assert.Equal(1, _uow.Scope!.CommitCount);
    }

    [Theory]
    [InlineData("CHECKED_IN")]
    [InlineData("CHECKED_OUT")]
    [InlineData("CANCELLED")]
    public async Task CancelReservation_InvalidStatus_ThrowsInvalidState(string status)
    {
        SeedReservation(status);

        await Assert.ThrowsAsync<InvalidStateException>(() => _service.CancelReservationAsync(10, CancellationToken.None));

        Assert.Null(_writeRepo.Saved);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    [Fact]
    public async Task CancelReservation_NotFound_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.CancelReservationAsync(404, CancellationToken.None));

        Assert.Equal("Reservation not found: 404", ex.Message);
    }

    [Fact]
    public async Task CancelReservation_AmbientTransaction_StillSaves()
    {
        var uow = new FakeUnitOfWork(ambientTransaction: true);
        var service = BuildService(uow);
        SeedReservation("PENDING");

        var saved = await service.CancelReservationAsync(10, CancellationToken.None);

        Assert.Equal("CANCELLED", saved.BookingStatusCode);
    }

    // ---- GetReservationDetailAsync

    private Reservation SeedDetailReservation()
    {
        var r = new Reservation
        {
            ReservationId = 10,
            BookingStatusCode = "CONFIRMED",
            CheckInDate = In,
            CheckOutDate = Out,
            NightlyRate = 100m,
            TotalAmount = 300m,
            Version = 2,
            Guest = new Guest { GuestId = 1, FirstName = "Ada" },
            Room = new Room { RoomId = 2, RoomNumber = "201", Floor = 2, RoomStatusCode = "AVAILABLE" },
            RatePlan = new RatePlan { RatePlanId = 3 },
        };
        _readRepo.Store[10] = r;
        return r;
    }

    [Fact]
    public async Task GetReservationDetail_NoInvoice_ReturnsDetailWithNullInvoice()
    {
        SeedDetailReservation();

        var dto = await _service.GetReservationDetailAsync(10, CancellationToken.None);

        Assert.Equal(10, dto.ReservationId);
        Assert.Equal(3, dto.RatePlanId);
        Assert.Equal("CONFIRMED", dto.BookingStatusCode);
        Assert.Equal(new DateOnly(2025, 6, 10), dto.CheckInDate);
        Assert.Equal(new DateOnly(2025, 6, 13), dto.CheckOutDate);
        Assert.Equal("Ada", dto.Guest.FirstName);
        Assert.Equal("201", dto.Room.RoomNumber);
        Assert.Null(dto.Invoice);
    }

    [Fact]
    public async Task GetReservationDetail_WithInvoice_IncludesInvoiceDto()
    {
        SeedDetailReservation();
        _invoiceRead.ByReservation[10] = new Invoice
        {
            InvoiceId = 55, ReservationId = 10, InvoiceDate = In, TotalAmount = 330m, InvoiceStatusCode = "UNPAID",
        };

        var dto = await _service.GetReservationDetailAsync(10, CancellationToken.None);

        Assert.NotNull(dto.Invoice);
        Assert.Equal(55, dto.Invoice!.InvoiceId);
        Assert.Equal(330m, dto.Invoice.TotalAmount);
    }

    [Fact]
    public async Task GetReservationDetail_NotFound_ThrowsReservationNotFound()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.GetReservationDetailAsync(404, CancellationToken.None));

        Assert.Equal("Reservation not found", ex.Message);
    }

    // ---- FindAllReservationsAsync

    [Fact]
    public async Task FindAllReservations_ReturnsRepositoryReservations()
    {
        var first = new Reservation { ReservationId = 10 };
        var second = new Reservation { ReservationId = 11 };
        _readRepo.Store[10] = first;
        _readRepo.Store[11] = second;

        var result = await _service.FindAllReservationsAsync(CancellationToken.None);

        Assert.Equal(2, result.Count);
        Assert.Contains(first, result);
        Assert.Contains(second, result);
    }

    [Fact]
    public async Task FindAllReservations_NoReservations_ReturnsEmptyList()
    {
        var result = await _service.FindAllReservationsAsync(CancellationToken.None);

        Assert.Empty(result);
    }
}

using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Infrastructure.Persistence.Contexts;
using HotelReservation.Infrastructure.Repositories.Write;
using HotelReservation.Infrastructure.Tests.TestSupport;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Repositories;

public sealed class WriteRepositoryTests
{
    private static readonly CancellationToken Ct = CancellationToken.None;

    [Fact]
    public void Constructors_NullContext_Throw()
    {
        Assert.Throws<ArgumentNullException>(() => new GuestRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new RoomRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new RoomTypeRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new RatePlanRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new SeasonalRateRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new UserRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new InvoiceRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new PaymentRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new ReservationRepository(null!));
    }

    // ---- guests

    [Fact]
    public async Task GuestRepository_SaveNewThenFind_RoundTrips()
    {
        using var db = DbFactory.Create();
        var repo = new GuestRepository(db);

        var saved = await repo.SaveAsync(new Guest { FirstName = "Ada", Email = "a@b.c" }, Ct);
        var found = await repo.FindByIdAsync(saved.GuestId, Ct);

        Assert.NotEqual(0, saved.GuestId);
        Assert.Equal("Ada", found!.FirstName);
    }

    [Fact]
    public async Task GuestRepository_SaveExisting_PersistsChanges()
    {
        using var db = DbFactory.Create();
        var repo = new GuestRepository(db);
        var guest = await repo.SaveAsync(new Guest { FirstName = "Ada" }, Ct);

        guest.FirstName = "Grace";
        await repo.SaveAsync(guest, Ct);

        Assert.Equal(1, db.Guests.Count());
        Assert.Equal("Grace", (await repo.FindByIdAsync(guest.GuestId, Ct))!.FirstName);
    }

    [Fact]
    public async Task GuestRepository_FindMissing_ReturnsNull()
    {
        using var db = DbFactory.Create();

        Assert.Null(await new GuestRepository(db).FindByIdAsync(404, Ct));
    }

    [Fact]
    public async Task GuestRepository_FindAll_ReturnsGuestsOrderedByLastNameThenFirstName()
    {
        using var db = DbFactory.Create();
        db.Guests.AddRange(
            new Guest { FirstName = "Zed", LastName = "Adams" },
            new Guest { FirstName = "Bob", LastName = "Smith" },
            new Guest { FirstName = "Amy", LastName = "Smith" },
            new Guest { FirstName = "Cat", LastName = "Baker" });
        await db.SaveChangesAsync(Ct);

        var all = await new GuestRepository(db).FindAllAsync(Ct);

        Assert.Equal(
            new[] { "Zed Adams", "Cat Baker", "Amy Smith", "Bob Smith" },
            all.Select(g => $"{g.FirstName} {g.LastName}"));
    }

    [Fact]
    public async Task GuestRepository_FindAll_EmptyTable_ReturnsEmptyList()
    {
        using var db = DbFactory.Create();

        var all = await new GuestRepository(db).FindAllAsync(Ct);

        Assert.Empty(all);
    }

    [Fact]
    public async Task GuestRepository_FindAll_CancelledToken_Throws()
    {
        using var db = DbFactory.Create();
        using var cts = new CancellationTokenSource();
        cts.Cancel();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => new GuestRepository(db).FindAllAsync(cts.Token));
    }

    [Fact]
    public async Task GuestRepository_SaveNull_Throws()
    {
        using var db = DbFactory.Create();

        await Assert.ThrowsAsync<ArgumentNullException>(() => new GuestRepository(db).SaveAsync(null!, Ct));
    }

    // ---- room types / rate plans

    [Fact]
    public async Task RoomTypeRepository_SaveNewThenFind_RoundTrips()
    {
        using var db = DbFactory.Create();
        var repo = new RoomTypeRepository(db);

        var saved = await repo.SaveAsync(new RoomType { Name = "Suite", Capacity = 3, BaseRate = 150m }, Ct);

        var found = await repo.FindByIdAsync(saved.RoomTypeId, Ct);
        Assert.Equal("Suite", found!.Name);
        Assert.Null(await repo.FindByIdAsync(999, Ct));
    }

    [Fact]
    public async Task RatePlanRepository_SaveAndFind_IncludesRoomType()
    {
        using var db = DbFactory.Create();
        var roomType = await new RoomTypeRepository(db).SaveAsync(new RoomType { Name = "Suite" }, Ct);
        var repo = new RatePlanRepository(db);

        var saved = await repo.SaveAsync(new RatePlan { Name = "Promo", RoomTypeId = roomType.RoomTypeId, RoomType = roomType, DiscountPercentage = 10m }, Ct);

        var found = await repo.FindByIdAsync(saved.RatePlanId, Ct);
        Assert.Equal("Promo", found!.Name);
        Assert.Equal("Suite", found.RoomType.Name);
        Assert.Null(await repo.FindByIdAsync(999, Ct));
    }

    [Fact]
    public async Task RatePlanRepository_FindAll_ReturnsPlansOrderedByIdWithRoomTypeLoaded()
    {
        using var db = DbFactory.Create();
        var single = new RoomType { RoomTypeId = 1, Name = "Single" };
        var suite = new RoomType { RoomTypeId = 2, Name = "Suite" };
        db.Set<RoomType>().AddRange(single, suite);
        db.Set<RatePlan>().AddRange(
            new RatePlan { RatePlanId = 30, Name = "C", RoomTypeId = 2, RoomType = suite },
            new RatePlan { RatePlanId = 10, Name = "A", RoomTypeId = 1, RoomType = single },
            new RatePlan { RatePlanId = 20, Name = "B", RoomTypeId = 2, RoomType = suite });
        await db.SaveChangesAsync(Ct);
        db.ChangeTracker.Clear();

        var all = await new RatePlanRepository(db).FindAllAsync(Ct);

        Assert.Equal(new long[] { 10, 20, 30 }, all.Select(p => p.RatePlanId));
        Assert.Equal(new[] { "Single", "Suite", "Suite" }, all.Select(p => p.RoomType.Name));
    }

    [Fact]
    public async Task RatePlanRepository_FindAll_EmptyTable_ReturnsEmptyList()
    {
        using var db = DbFactory.Create();

        Assert.Empty(await new RatePlanRepository(db).FindAllAsync(Ct));
    }

    [Fact]
    public async Task RatePlanRepository_FindAll_CancelledToken_Throws()
    {
        using var db = DbFactory.Create();
        using var cts = new CancellationTokenSource();
        cts.Cancel();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => new RatePlanRepository(db).FindAllAsync(cts.Token));
    }

    [Fact]
    public async Task RoomTypeRepository_FindAll_ReturnsAllRoomTypesOrderedByIdAscending()
    {
        using var db = DbFactory.Create();
        db.Set<RoomType>().AddRange(
            new RoomType { RoomTypeId = 30, Name = "Penthouse" },
            new RoomType { RoomTypeId = 10, Name = "Single" },
            new RoomType { RoomTypeId = 20, Name = "Suite" });
        await db.SaveChangesAsync(Ct);

        var all = await new RoomTypeRepository(db).FindAllAsync(Ct);

        Assert.Equal(new long[] { 10, 20, 30 }, all.Select(t => t.RoomTypeId));
        Assert.Equal(new[] { "Single", "Suite", "Penthouse" }, all.Select(t => t.Name));
    }

    [Fact]
    public async Task RoomTypeRepository_FindAll_EmptyTable_ReturnsEmptyList()
    {
        using var db = DbFactory.Create();

        var all = await new RoomTypeRepository(db).FindAllAsync(Ct);

        Assert.Empty(all);
    }

    [Fact]
    public async Task RoomTypeRepository_FindAll_CancelledToken_Throws()
    {
        using var db = DbFactory.Create();
        using var cts = new CancellationTokenSource();
        cts.Cancel();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => new RoomTypeRepository(db).FindAllAsync(cts.Token));
    }

    // ---- seasonal rates

    [Fact]
    public async Task SeasonalRateRepository_SaveAndFind_RoundTrips()
    {
        using var db = DbFactory.Create();
        var type = await SeedType(db, "Suite");
        var repo = new SeasonalRateRepository(db);

        var saved = await repo.SaveAsync(new SeasonalRate
        {
            RoomTypeId = type.RoomTypeId, StartDate = new DateTime(2025, 7, 1), EndDate = new DateTime(2025, 7, 31), RateMultiplier = 1.5m,
        }, Ct);

        var found = await repo.FindByIdAsync(saved.SeasonalRateId, Ct);
        Assert.Equal(1.5m, found!.RateMultiplier);
        Assert.Equal("Suite", found.RoomType!.Name);
        Assert.Null(await repo.FindByIdAsync(999, Ct));
    }

    // ---- users

    [Fact]
    public async Task UserRepository_SaveAndFind_RoundTrips()
    {
        using var db = DbFactory.Create();
        var repo = new UserRepository(db);

        var saved = await repo.SaveAsync(new User { Username = "alice", PasswordHash = "h", DisplayName = "Alice", UserRole = UserRole.ADMIN, Active = true }, Ct);

        var found = await repo.FindByIdAsync(saved.UserId, Ct);
        Assert.Equal("alice", found!.Username);
        Assert.Equal(UserRole.ADMIN, found.UserRole);
        Assert.Null(await repo.FindByIdAsync(999, Ct));
    }

    // ---- rooms

    private static async Task<RoomType> SeedType(HotelDbContext db, string name)
    {
        var type = new RoomType { Name = name };
        db.Set<RoomType>().Add(type);
        await db.SaveChangesAsync();
        return type;
    }

    [Fact]
    public async Task RoomRepository_SaveAndFind_IncludesRoomType()
    {
        using var db = DbFactory.Create();
        var type = await SeedType(db, "Suite");
        var repo = new RoomRepository(db);

        var saved = await repo.SaveAsync(new Room { RoomNumber = "101", RoomType = type, RoomStatusCode = "AVAILABLE" }, Ct);

        var found = await repo.FindByIdAsync(saved.RoomId, Ct);
        Assert.Equal("101", found!.RoomNumber);
        Assert.Equal("Suite", found.RoomType.Name);
        Assert.Null(await repo.FindByIdAsync(404, Ct));
    }

    [Fact]
    public async Task RoomRepository_FindByRoomTypeAndStatuses_FiltersAndOrdersByRoomNumber()
    {
        using var db = DbFactory.Create();
        var suite = await SeedType(db, "Suite");
        var single = await SeedType(db, "Single");
        var repo = new RoomRepository(db);
        await repo.SaveAsync(new Room { RoomNumber = "202", RoomType = suite, RoomStatusCode = "AVAILABLE" }, Ct);
        await repo.SaveAsync(new Room { RoomNumber = "101", RoomType = suite, RoomStatusCode = "OCCUPIED" }, Ct);
        await repo.SaveAsync(new Room { RoomNumber = "303", RoomType = suite, RoomStatusCode = "MAINTENANCE" }, Ct);
        await repo.SaveAsync(new Room { RoomNumber = "404", RoomType = single, RoomStatusCode = "AVAILABLE" }, Ct);

        var result = await repo.FindByRoomTypeIdAndRoomStatusInAsync(
            suite.RoomTypeId, new List<RoomStatus> { RoomStatus.AVAILABLE, RoomStatus.OCCUPIED }, Ct);

        Assert.Equal(new[] { "101", "202" }, result.Select(r => r.RoomNumber));
    }

    [Fact]
    public async Task RoomRepository_FindAll_ReturnsAllRoomsOrderedByRoomNumberWithRoomType()
    {
        using var db = DbFactory.Create();
        var suite = await SeedType(db, "Suite");
        var single = await SeedType(db, "Single");
        var repo = new RoomRepository(db);
        await repo.SaveAsync(new Room { RoomNumber = "303", Floor = 3, RoomType = suite, RoomStatusCode = "MAINTENANCE" }, Ct);
        await repo.SaveAsync(new Room { RoomNumber = "101", Floor = 1, RoomType = single, RoomStatusCode = "AVAILABLE" }, Ct);
        await repo.SaveAsync(new Room { RoomNumber = "202", Floor = 2, RoomType = suite, RoomStatusCode = "OCCUPIED" }, Ct);

        var all = await repo.FindAllAsync(Ct);

        Assert.Equal(new[] { "101", "202", "303" }, all.Select(r => r.RoomNumber));
        Assert.Equal(new[] { "Single", "Suite", "Suite" }, all.Select(r => r.RoomType.Name));
        Assert.Equal(new[] { "AVAILABLE", "OCCUPIED", "MAINTENANCE" }, all.Select(r => r.RoomStatusCode));
    }

    [Fact]
    public async Task RoomRepository_FindAll_EmptyTable_ReturnsEmptyList()
    {
        using var db = DbFactory.Create();

        var all = await new RoomRepository(db).FindAllAsync(Ct);

        Assert.Empty(all);
    }

    [Fact]
    public async Task RoomRepository_FindAll_CancelledToken_Throws()
    {
        using var db = DbFactory.Create();
        using var cts = new CancellationTokenSource();
        cts.Cancel();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => new RoomRepository(db).FindAllAsync(cts.Token));
    }

    [Fact]
    public async Task RoomRepository_FindByRoomTypeAndStatuses_NullStatuses_Throws()
    {
        using var db = DbFactory.Create();

        await Assert.ThrowsAsync<ArgumentNullException>(() => new RoomRepository(db).FindByRoomTypeIdAndRoomStatusInAsync(1, null!, Ct));
    }

    // ---- invoices / payments

    [Fact]
    public async Task InvoiceRepository_SaveAndFind_RoundTripsWithLineItems()
    {
        using var db = DbFactory.Create();
        var repo = new InvoiceRepository(db);
        var invoice = new Invoice { ReservationId = 1, TotalAmount = 110m, InvoiceStatusCode = "UNPAID" };
        invoice.AddLineItem(new InvoiceLineItem { Description = "Room", Quantity = 1, UnitPrice = 100m, Amount = 100m });

        var saved = await repo.SaveAsync(invoice, Ct);

        var found = await repo.FindByIdAsync(saved.InvoiceId, Ct);
        Assert.Equal(110m, found!.TotalAmount);
        Assert.Single(found.LineItems);
        Assert.Null(await repo.FindByIdAsync(404, Ct));
    }

    [Fact]
    public async Task InvoiceRepository_SaveExisting_UpdatesStatus()
    {
        using var db = DbFactory.Create();
        var repo = new InvoiceRepository(db);
        var invoice = await repo.SaveAsync(new Invoice { InvoiceStatusCode = "UNPAID" }, Ct);

        invoice.InvoiceStatusCode = "PAID";
        await repo.SaveAsync(invoice, Ct);

        Assert.Equal("PAID", (await repo.FindByIdAsync(invoice.InvoiceId, Ct))!.InvoiceStatusCode);
    }

    [Fact]
    public async Task PaymentRepository_SaveNew_AssignsIdentifier()
    {
        using var db = DbFactory.Create();
        var invoice = await new InvoiceRepository(db).SaveAsync(new Invoice { InvoiceStatusCode = "UNPAID" }, Ct);
        var repo = new PaymentRepository(db);

        var saved = await repo.SaveAsync(new Payment { Invoice = invoice, InvoiceId = invoice.InvoiceId, Amount = 10m, PaymentStatusCode = "SUCCESSFUL" }, Ct);

        Assert.NotEqual(0, saved.PaymentId);
        Assert.Equal(1, db.Payments.Count());
    }

    // ---- reservations

    private static async Task<Reservation> NewReservation(HotelDbContext db, string status, long roomId = 0)
    {
        var type = await SeedType(db, "T" + Guid.NewGuid().ToString("N")[..4]);
        var room = roomId == 0 ? new Room { RoomNumber = "1", RoomType = type, RoomStatusCode = "AVAILABLE" } : db.Rooms.Single(r => r.RoomId == roomId);
        return new Reservation
        {
            BookingStatusCode = status, Room = room, Guest = new Guest { FirstName = "G" }, RatePlan = new RatePlan { Name = "RP", RoomType = type },
            CheckInDate = new DateTime(2025, 6, 10), CheckOutDate = new DateTime(2025, 6, 12), NightlyRate = 100m, TotalAmount = 200m, Version = 1,
        };
    }

    [Fact]
    public async Task ReservationRepository_SaveNew_InsertsReservation()
    {
        using var db = DbFactory.Create();
        var repo = new ReservationRepository(db);

        var saved = await repo.SaveAsync(await NewReservation(db, "PENDING"), Ct);

        Assert.NotEqual(0, saved.ReservationId);
        Assert.Equal(1, saved.Version);
        Assert.Equal(1, db.Reservations.Count());
    }

    [Fact]
    public async Task ReservationRepository_SaveExisting_IncrementsVersionAndPersistsStatus()
    {
        using var db = DbFactory.Create();
        var repo = new ReservationRepository(db);
        var saved = await repo.SaveAsync(await NewReservation(db, "PENDING"), Ct);

        saved.BookingStatusCode = "CONFIRMED";
        var updated = await repo.SaveAsync(saved, Ct);

        Assert.Equal(2, updated.Version);
        Assert.Equal("CONFIRMED", db.Reservations.Single().BookingStatusCode);
    }

    [Fact]
    public async Task ReservationRepository_FindByRoomAndStatuses_FiltersByStatusCode()
    {
        using var db = DbFactory.Create();
        var repo = new ReservationRepository(db);
        var pending = await repo.SaveAsync(await NewReservation(db, "PENDING"), Ct);
        await repo.SaveAsync(await NewReservation(db, "CANCELLED", pending.Room.RoomId), Ct);

        var result = await repo.FindByRoomIdAndBookingStatusInAsync(
            pending.Room.RoomId, new List<BookingStatus> { BookingStatus.PENDING, BookingStatus.CONFIRMED }, Ct);

        Assert.Equal(pending.ReservationId, Assert.Single(result).ReservationId);
    }

    [Fact]
    public async Task ReservationRepository_SaveNull_Throws()
    {
        using var db = DbFactory.Create();

        await Assert.ThrowsAsync<ArgumentNullException>(() => new ReservationRepository(db).SaveAsync(null!, Ct));
    }
}

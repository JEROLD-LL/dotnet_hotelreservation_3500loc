using HotelReservation.Application.DTOs;
using HotelReservation.Application.FrontDesk;
using HotelReservation.Application.Identity;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.FrontDesk;

public sealed class HomeDashboardServiceTests
{
    private sealed class StubSession : ISessionContextService
    {
        private readonly SessionContextDto _context;

        public StubSession(UserDto? user) => _context = new SessionContextDto(user, null, null);

        public int Calls { get; private set; }

        public SessionContextDto GetSessionContext()
        {
            Calls++;
            return _context;
        }
    }

    private sealed class SpyMasterData : MasterDataServiceBase
    {
        public int RoomTypeCalls { get; private set; }

        public int GuestCalls { get; private set; }

        public CancellationToken? LastToken { get; private set; }

        public IReadOnlyList<RoomTypeDto> RoomTypes { get; set; } = new List<RoomTypeDto>();

        public IReadOnlyList<GuestDto> Guests { get; set; } = new List<GuestDto>();

        public Exception? Failure { get; set; }

        public override Task<IReadOnlyList<RoomTypeDto>> ListRoomTypesAsync(CancellationToken cancellationToken)
        {
            RoomTypeCalls++;
            LastToken = cancellationToken;
            return Failure is null ? Task.FromResult(RoomTypes) : Task.FromException<IReadOnlyList<RoomTypeDto>>(Failure);
        }

        public override Task<IReadOnlyList<GuestDto>> ListGuestsAsync(CancellationToken cancellationToken)
        {
            GuestCalls++;
            return Task.FromResult(Guests);
        }
    }

    private sealed class SpyReservations : ReservationServiceBase
    {
        public int Calls { get; private set; }

        public CancellationToken? LastToken { get; private set; }

        public List<Reservation> Items { get; set; } = new();

        public override Task<List<Reservation>> FindAllReservationsAsync(CancellationToken cancellationToken)
        {
            Calls++;
            LastToken = cancellationToken;
            return Task.FromResult(Items);
        }
    }

    private static UserDto User(string role) => new(1, "u", "User", role, true);

    private static Reservation Reservation(long id) => new()
    {
        ReservationId = id,
        BookingStatusCode = "CONFIRMED",
        CheckInDate = new DateTime(2025, 6, 10, 14, 0, 0),
        CheckOutDate = new DateTime(2025, 6, 13, 11, 0, 0),
        NightlyRate = 100m,
        TotalAmount = 300m,
        Version = 2,
        Guest = new Guest { GuestId = 1, FirstName = "Ada", LastName = "Lovelace", Email = "a@b.c", Phone = "1", Address = "S" },
        Room = new Room
        {
            RoomId = 2, RoomNumber = "201", Floor = 2, RoomStatusCode = "AVAILABLE",
            RoomType = new RoomType { RoomTypeId = 7, Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 250m },
        },
        RatePlan = new RatePlan { RatePlanId = 3, RoomTypeId = 7, Name = "Promo", Description = "d", DiscountPercentage = 10m },
    };

    private static (HomeDashboardService Service, StubSession Session, SpyMasterData Master, SpyReservations Reservations) Create(UserDto? user)
    {
        var session = new StubSession(user);
        var master = new SpyMasterData();
        var reservations = new SpyReservations();
        return (new HomeDashboardService(session, master, reservations), session, master, reservations);
    }

    [Fact]
    public void Constructor_NullSession_Throws()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new HomeDashboardService(null!, new SpyMasterData(), new SpyReservations()));
        Assert.Equal("sessionContextService", ex.ParamName);
    }

    [Fact]
    public void Constructor_NullMasterData_Throws()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new HomeDashboardService(new StubSession(null), null!, new SpyReservations()));
        Assert.Equal("masterDataService", ex.ParamName);
    }

    [Fact]
    public void Constructor_NullReservations_Throws()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new HomeDashboardService(new StubSession(null), new SpyMasterData(), null!));
        Assert.Equal("reservationService", ex.ParamName);
    }

    [Fact]
    public async Task GetHomeDashboardAsync_Admin_ReturnsAdminViewWithoutLoadingLists()
    {
        var (service, _, master, reservations) = Create(User("ADMIN"));

        var dto = await service.GetHomeDashboardAsync(CancellationToken.None);

        Assert.Equal(HomeDashboardView.HomeAdmin, dto.View);
        Assert.Null(dto.RoomTypes);
        Assert.Null(dto.Guests);
        Assert.Null(dto.Reservations);
        Assert.Equal(0, master.RoomTypeCalls);
        Assert.Equal(0, master.GuestCalls);
        Assert.Equal(0, reservations.Calls);
    }

    [Fact]
    public async Task GetHomeDashboardAsync_Manager_ReturnsManagerViewWithoutLoadingLists()
    {
        var (service, _, master, reservations) = Create(User("MANAGER"));

        var dto = await service.GetHomeDashboardAsync(CancellationToken.None);

        Assert.Equal(HomeDashboardView.HomeManager, dto.View);
        Assert.Null(dto.RoomTypes);
        Assert.Null(dto.Guests);
        Assert.Null(dto.Reservations);
        Assert.Equal(0, master.RoomTypeCalls + master.GuestCalls + reservations.Calls);
    }

    [Theory]
    [InlineData("USER")]
    [InlineData("admin")]
    [InlineData("")]
    [InlineData("UNKNOWN")]
    public async Task GetHomeDashboardAsync_NonPrivilegedOrNonMatchingRole_ReturnsIndex(string role)
    {
        var (service, _, master, reservations) = Create(User(role));

        var dto = await service.GetHomeDashboardAsync(CancellationToken.None);

        Assert.Equal(HomeDashboardView.Index, dto.View);
        Assert.Equal(1, master.RoomTypeCalls);
        Assert.Equal(1, master.GuestCalls);
        Assert.Equal(1, reservations.Calls);
    }

    [Fact]
    public async Task GetHomeDashboardAsync_Anonymous_ReturnsIndexWithLists()
    {
        var (service, session, master, reservations) = Create(null);
        master.RoomTypes = new List<RoomTypeDto> { new(1, "Std", "d", 2, 80m), new(2, "Suite", "d", 4, 250m) };
        master.Guests = new List<GuestDto> { new(5, "Ada", "Lovelace", "a@b.c", "1", "S") };
        reservations.Items = new List<Reservation> { Reservation(20), Reservation(10) };

        var dto = await service.GetHomeDashboardAsync(CancellationToken.None);

        Assert.Equal(1, session.Calls);
        Assert.Equal(HomeDashboardView.Index, dto.View);
        Assert.Same(master.RoomTypes, dto.RoomTypes);
        Assert.Same(master.Guests, dto.Guests);
        Assert.Equal(new long[] { 20, 10 }, dto.Reservations!.Select(r => r.ReservationId).ToArray());
    }

    [Fact]
    public async Task GetHomeDashboardAsync_Index_MapsReservationsWithNestedData()
    {
        var (service, _, _, reservations) = Create(User("USER"));
        reservations.Items = new List<Reservation> { Reservation(10) };

        var item = Assert.Single((await service.GetHomeDashboardAsync(CancellationToken.None)).Reservations!);

        Assert.Equal(10, item.ReservationId);
        Assert.Equal("Ada Lovelace", item.Guest.FullName);
        Assert.Equal("Suite", item.Room.RoomType.Name);
        Assert.Equal(RoomStatus.AVAILABLE, item.Room.RoomStatus);
        Assert.Equal("Promo", item.RatePlan.Name);
        Assert.Equal(new DateOnly(2025, 6, 10), item.CheckInDate);
        Assert.Equal("CONFIRMED", item.BookingStatusCode);
    }

    [Fact]
    public async Task GetHomeDashboardAsync_EmptyData_ReturnsEmptyListsNotNull()
    {
        var (service, _, _, _) = Create(null);

        var dto = await service.GetHomeDashboardAsync(CancellationToken.None);

        Assert.Empty(dto.RoomTypes!);
        Assert.Empty(dto.Guests!);
        Assert.Empty(dto.Reservations!);
    }

    [Fact]
    public async Task GetHomeDashboardAsync_PassesCancellationToken()
    {
        var (service, _, master, reservations) = Create(null);
        using var cts = new CancellationTokenSource();

        await service.GetHomeDashboardAsync(cts.Token);

        Assert.Equal(cts.Token, master.LastToken);
        Assert.Equal(cts.Token, reservations.LastToken);
    }

    [Fact]
    public async Task GetHomeDashboardAsync_DataLoadFails_Propagates()
    {
        var (service, _, master, _) = Create(null);
        master.Failure = new InvalidOperationException("db down");

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() => service.GetHomeDashboardAsync(CancellationToken.None));

        Assert.Equal("db down", ex.Message);
    }

    [Fact]
    public void HomeDashboardDto_DefaultsListsToNull()
    {
        var dto = new HomeDashboardDto(HomeDashboardView.HomeAdmin);

        Assert.Equal(HomeDashboardView.HomeAdmin, dto.View);
        Assert.Null(dto.RoomTypes);
        Assert.Null(dto.Guests);
        Assert.Null(dto.Reservations);
    }

    [Fact]
    public void HomeDashboardView_NamesMirrorLegacyViews()
    {
        Assert.Equal(new[] { "HomeAdmin", "HomeManager", "Index" }, Enum.GetNames<HomeDashboardView>());
    }
}

/// <summary>Throwing base so each spy overrides only what the home dashboard calls.</summary>
internal abstract class MasterDataServiceBase : IMasterDataService
{
    public virtual Task<IReadOnlyList<RoomTypeDto>> ListRoomTypesAsync(CancellationToken cancellationToken) => throw new NotSupportedException();

    public virtual Task<IReadOnlyList<GuestDto>> ListGuestsAsync(CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<(SeasonalRate SeasonalRate, bool IsNew)> SaveSeasonalRateFromCommandAsync(SaveSeasonalRateCommand command, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<Room> SaveRoomAsync(Room entity, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<Room> SaveRoomFromCommandAsync(SaveRoomCommand command, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<Guest> SaveGuestAsync(Guest entity, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<(Guest Guest, bool IsNew)> SaveGuestFromCommandAsync(SaveGuestCommand command, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<RatePlan> SaveRatePlanAsync(RatePlan entity, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<RatePlan> SaveRatePlanFromCommandAsync(SaveRatePlanCommand command, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<RoomType> SaveRoomTypeAsync(RoomType entity, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<(RoomType RoomType, bool IsNew)> SaveRoomTypeFromCommandAsync(SaveRoomTypeCommand command, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<IReadOnlyList<SeasonalRate>> ListSeasonalRatesAsync(CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<IReadOnlyList<RoomDto>> ListRoomsAsync(CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<IReadOnlyList<Room>> ListRoomsWithRoomTypeAsync(CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<IReadOnlyList<RatePlanDto>> ListRatePlansAsync(CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<IReadOnlyList<RatePlanDto>> FindRatePlansByRoomTypeIdAsync(long roomTypeId, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<SeasonalRate> SaveSeasonalRateAsync(SeasonalRate entity, CancellationToken cancellationToken) => throw new NotSupportedException();
}

internal abstract class ReservationServiceBase : IReservationService
{
    public virtual Task<List<Reservation>> FindAllReservationsAsync(CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<Reservation> ConfirmReservationAsync(long reservationId, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<Reservation> CancelReservationAsync(long reservationId, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<Reservation> CreateReservationAsync(CreateReservationCommand command, CancellationToken cancellationToken) => throw new NotSupportedException();

    public Task<ReservationDetailDto> GetReservationDetailAsync(long reservationId, CancellationToken cancellationToken) => throw new NotSupportedException();
}

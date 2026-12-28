using System.Reflection;
using System.Text.Json;
using HotelReservation.API.Controllers;
using HotelReservation.API.Models.Responses;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.FrontDesk;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class HomeControllerTests
{
    private sealed class StubHomeDashboardService : IHomeDashboardService
    {
        private readonly HomeDashboardDto? _dto;
        private readonly Exception? _exception;

        public StubHomeDashboardService(HomeDashboardDto? dto, Exception? exception = null)
        {
            _dto = dto;
            _exception = exception;
        }

        public int CallCount { get; private set; }

        public CancellationToken? LastToken { get; private set; }

        public Task<HomeDashboardDto> GetHomeDashboardAsync(CancellationToken cancellationToken)
        {
            CallCount++;
            LastToken = cancellationToken;
            return _exception is null ? Task.FromResult(_dto!) : Task.FromException<HomeDashboardDto>(_exception);
        }
    }

    private static HomeController Create(StubHomeDashboardService service) => ControllerTestSupport.Attach(new HomeController(service));

    private static ReservationListItemDto Reservation(long id) => new(
        id,
        1,
        new ReservationListGuestDto(1, "Ada", "Lovelace", "Ada Lovelace", "a@b.c", "1", "S"),
        2,
        new ReservationListRoomDto(2, 7, new RoomTypeDto(7, "Suite", "Big", 4, 250m), "201", 2, RoomStatus.AVAILABLE),
        3,
        new ReservationListRatePlanDto(3, 7, "Promo", "d", 10m),
        new DateOnly(2025, 6, 10),
        new DateOnly(2025, 6, 13),
        "CONFIRMED",
        100m,
        300m,
        2);

    [Fact]
    public void Constructor_NullService_ThrowsArgumentNullException()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new HomeController(null!));
        Assert.Equal("homeDashboardService", ex.ParamName);
    }

    [Fact]
    public async Task Index_Admin_ReturnsHomeAdminViewJson()
    {
        var service = new StubHomeDashboardService(new HomeDashboardDto(HomeDashboardView.HomeAdmin));

        var json = ControllerTestSupport.Json(await Create(service).Index(CancellationToken.None));

        Assert.Equal("HomeAdmin", json.GetProperty("view").GetString());
        Assert.Single(json.EnumerateObject());
    }

    [Fact]
    public async Task Index_Manager_ReturnsHomeManagerViewJson()
    {
        var service = new StubHomeDashboardService(new HomeDashboardDto(HomeDashboardView.HomeManager));

        var json = ControllerTestSupport.Json(await Create(service).Index(CancellationToken.None));

        Assert.Equal("HomeManager", json.GetProperty("view").GetString());
        Assert.Single(json.EnumerateObject());
    }

    [Fact]
    public async Task Index_FrontDesk_ReturnsIndexViewWithMappedLists()
    {
        var dto = new HomeDashboardDto(
            HomeDashboardView.Index,
            new List<RoomTypeDto> { new(1, "Std", "Basic", 2, 80.5m) },
            new List<GuestDto> { new(5, "Ada", "Lovelace", "a@b.c", "123", "Street 1") },
            new List<ReservationListItemDto> { Reservation(20), Reservation(10) });
        var service = new StubHomeDashboardService(dto);

        var json = ControllerTestSupport.Json(await Create(service).Index(CancellationToken.None));

        Assert.Equal("Index", json.GetProperty("view").GetString());

        var roomType = json.GetProperty("roomTypes")[0];
        Assert.Equal(1, roomType.GetProperty("roomTypeId").GetInt64());
        Assert.Equal("Std", roomType.GetProperty("name").GetString());
        Assert.Equal(2, roomType.GetProperty("capacity").GetInt32());
        Assert.Equal(80.5m, roomType.GetProperty("baseRate").GetDecimal());

        var guest = json.GetProperty("guests")[0];
        Assert.Equal(5, guest.GetProperty("guestId").GetInt64());
        Assert.Equal("Ada Lovelace", guest.GetProperty("fullName").GetString());
        Assert.Equal("123", guest.GetProperty("phone").GetString());
        Assert.Equal("Street 1", guest.GetProperty("address").GetString());

        var reservations = json.GetProperty("reservations");
        Assert.Equal(2, reservations.GetArrayLength());
        Assert.Equal(20, reservations[0].GetProperty("reservationId").GetInt64());
        Assert.Equal(10, reservations[1].GetProperty("reservationId").GetInt64());
        Assert.Equal("2025-06-10", reservations[1].GetProperty("checkInDate").GetString() ?? reservations[1].GetProperty("checkInDate").ToString());
        Assert.Equal("Suite", reservations[0].GetProperty("room").GetProperty("roomType").GetProperty("name").GetString());
        Assert.Equal("AVAILABLE", reservations[0].GetProperty("room").GetProperty("roomStatus").GetString());
    }

    [Fact]
    public async Task Index_FrontDeskWithEmptyLists_ReturnsEmptyArrays()
    {
        var dto = new HomeDashboardDto(
            HomeDashboardView.Index,
            new List<RoomTypeDto>(),
            new List<GuestDto>(),
            new List<ReservationListItemDto>());

        var json = ControllerTestSupport.Json(await Create(new StubHomeDashboardService(dto)).Index(CancellationToken.None));

        Assert.Equal(0, json.GetProperty("roomTypes").GetArrayLength());
        Assert.Equal(0, json.GetProperty("guests").GetArrayLength());
        Assert.Equal(0, json.GetProperty("reservations").GetArrayLength());
    }

    [Fact]
    public async Task Index_PassesCancellationTokenAndCallsServiceOnce()
    {
        var service = new StubHomeDashboardService(new HomeDashboardDto(HomeDashboardView.HomeAdmin));
        using var cts = new CancellationTokenSource();

        await Create(service).Index(cts.Token);

        Assert.Equal(1, service.CallCount);
        Assert.Equal(cts.Token, service.LastToken);
    }

    [Theory]
    [InlineData(true, false, false)]
    [InlineData(false, true, false)]
    [InlineData(false, false, true)]
    public async Task Index_IndexViewMissingList_ThrowsInvalidOperation(bool missingRoomTypes, bool missingGuests, bool missingReservations)
    {
        var dto = new HomeDashboardDto(
            HomeDashboardView.Index,
            missingRoomTypes ? null : new List<RoomTypeDto>(),
            missingGuests ? null : new List<GuestDto>(),
            missingReservations ? null : new List<ReservationListItemDto>());

        await Assert.ThrowsAsync<InvalidOperationException>(() => Create(new StubHomeDashboardService(dto)).Index(CancellationToken.None));
    }

    [Fact]
    public async Task Index_UnknownView_ThrowsInvalidOperation()
    {
        var dto = new HomeDashboardDto((HomeDashboardView)99);

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() => Create(new StubHomeDashboardService(dto)).Index(CancellationToken.None));

        Assert.Contains("99", ex.Message);
    }

    [Fact]
    public async Task Index_ServiceThrows_Propagates()
    {
        var service = new StubHomeDashboardService(null, new InvalidOperationException("db down"));

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() => Create(service).Index(CancellationToken.None));

        Assert.Equal("db down", ex.Message);
    }

    [Fact]
    public void Index_Metadata_IsAnonymousGetOnRootRoute()
    {
        var method = typeof(HomeController).GetMethod(nameof(HomeController.Index))!;

        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.NotNull(method.GetCustomAttribute<AllowAnonymousAttribute>());
        Assert.Equal(string.Empty, typeof(HomeController).GetCustomAttribute<RouteAttribute>()!.Template);
        Assert.Null(typeof(HomeController).GetCustomAttribute<AuthorizeAttribute>());
    }

    [Fact]
    public void HomeResponses_SerializeViewDiscriminator()
    {
        Assert.Equal("{\"view\":\"HomeAdmin\"}", JsonSerializer.Serialize<HomeDashboardViewResponse>(new HomeAdminViewResponse()));
        Assert.Equal("{\"view\":\"HomeManager\"}", JsonSerializer.Serialize<HomeDashboardViewResponse>(new HomeManagerViewResponse()));
    }

    [Fact]
    public void HomeIndexViewResponse_HasIndexViewAndKeepsLists()
    {
        var roomTypes = new List<RoomTypeResponse> { new(1, "Std", "d", 2, 80m) };
        var guests = new List<GuestResponse>();
        var reservations = new List<ReservationListItemDto> { Reservation(1) };

        var response = new HomeIndexViewResponse(roomTypes, guests, reservations);

        Assert.Equal("Index", response.View);
        Assert.Same(roomTypes, response.RoomTypes);
        Assert.Same(guests, response.Guests);
        Assert.Same(reservations, response.Reservations);
        Assert.IsAssignableFrom<HomeDashboardViewResponse>(response);
    }

    [Fact]
    public void HomeResponses_RecordEquality_ComparesByView()
    {
        Assert.Equal(new HomeAdminViewResponse(), new HomeAdminViewResponse());
        Assert.Equal("HomeAdmin", new HomeAdminViewResponse().View);
        Assert.Equal("HomeManager", new HomeManagerViewResponse().View);
    }
}

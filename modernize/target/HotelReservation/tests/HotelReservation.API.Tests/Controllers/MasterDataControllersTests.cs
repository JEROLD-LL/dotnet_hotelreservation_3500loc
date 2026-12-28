using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.API.Models.Requests;
using HotelReservation.API.Models.Responses;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class MasterDataControllersTests
{
    private readonly FakeMasterDataService _service = new();

    private static Dictionary<string, string> Form(params (string Key, string Value)[] pairs) =>
        pairs.ToDictionary(p => p.Key, p => p.Value);

    // ============ Guests

    private GuestsController Guests(IDictionary<string, string>? form = null) =>
        ControllerTestSupport.Attach(new GuestsController(_service, NullLogger<GuestsController>.Instance), form: form ?? new Dictionary<string, string>());

    [Fact]
    public void Constructors_NullDependencies_Throw()
    {
        Assert.Throws<ArgumentNullException>(() => new GuestsController(null!, NullLogger<GuestsController>.Instance));
        Assert.Throws<ArgumentNullException>(() => new GuestsController(_service, null!));
        Assert.Throws<ArgumentNullException>(() => new RatePlansController(null!));
        Assert.Throws<ArgumentNullException>(() => new RoomsController(null!, NullLogger<RoomsController>.Instance));
        Assert.Throws<ArgumentNullException>(() => new RoomsController(_service, null!));
        Assert.Throws<ArgumentNullException>(() => new RoomTypesController(null!, NullLogger<RoomTypesController>.Instance));
        Assert.Throws<ArgumentNullException>(() => new RoomTypesController(_service, null!));
        Assert.Throws<ArgumentNullException>(() => new SeasonalRatesController(null!));
    }

    [Fact]
    public async Task SaveGuest_NewGuest_Returns201WithGuestBodyAndPassesFormValues()
    {
        _service.SaveGuest = c => Task.FromResult((new Guest { GuestId = 11, FirstName = c.FirstName!, LastName = c.LastName!, Email = c.Email!, Phone = c.Phone!, Address = c.Address! }, true));
        var controller = Guests(Form(("first_name", "Ada"), ("last_name", "Lovelace"), ("email", "ada@x.com"), ("phone", "555"), ("address", "Main St")));

        var result = await controller.SaveGuest(new SaveGuestRequest(), CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(201, obj.StatusCode);
        var body = Assert.IsType<SaveGuestResponse>(obj.Value);
        Assert.Equal("Guest saved", body.Message);
        Assert.Equal(11, body.Guest.GuestId);
        Assert.Equal("Ada Lovelace", body.Guest.FullName);
        Assert.Equal(new SaveGuestCommand(null, "Ada", "Lovelace", "ada@x.com", "555", "Main St"), _service.LastCommand);
    }

    [Fact]
    public async Task SaveGuest_ExistingGuest_Returns200AndPassesGuestId()
    {
        _service.SaveGuest = c => Task.FromResult((new Guest { GuestId = c.GuestId!.Value, Email = "a@b.c" }, false));
        var controller = Guests(Form(("guest_id", "11"), ("email", "a@b.c")));

        var result = await controller.SaveGuest(new SaveGuestRequest(), CancellationToken.None);

        Assert.IsType<OkObjectResult>(result);
        Assert.Equal(11L, ((SaveGuestCommand)_service.LastCommand!).GuestId);
    }

    [Theory]
    [InlineData(typeof(ValidationException))]
    [InlineData(typeof(InvalidStateException))]
    public async Task SaveGuest_BusinessError_Returns400WithMessage(Type exceptionType)
    {
        _service.SaveGuest = _ => throw (Exception)Activator.CreateInstance(exceptionType, "email is required")!;

        var result = await Guests().SaveGuest(new SaveGuestRequest(), CancellationToken.None);

        var error = Assert.IsType<SaveGuestErrorResponse>(Assert.IsType<BadRequestObjectResult>(result).Value);
        Assert.Equal("email is required", error.Message);
    }

    [Fact]
    public async Task SaveGuest_UnexpectedFailure_Returns500GenericMessage()
    {
        _service.SaveGuest = _ => throw new InvalidOperationException("db");

        var result = await Guests().SaveGuest(new SaveGuestRequest(), CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        Assert.Equal("An unexpected error occurred while saving the guest.", ((SaveGuestErrorResponse)obj.Value!).Message);
    }

    [Fact]
    public async Task GetGuests_ReturnsOkWithGuestResponsesInServiceOrder()
    {
        _service.ListGuests = () => Task.FromResult<IReadOnlyList<GuestDto>>(new List<GuestDto>
        {
            new(2, "Grace", "Hopper", "grace@x.com", "222", "Navy Way"),
            new(1, "Ada", "Lovelace", "ada@x.com", "111", "Main St"),
        });

        var result = await Guests().GetGuests(CancellationToken.None);

        var body = Assert.IsType<List<GuestResponse>>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Equal(2, body.Count);
        Assert.Equal(new GuestResponse(2, "Grace", "Hopper", "Grace Hopper", "grace@x.com", "222", "Navy Way"), body[0]);
        Assert.Equal(new GuestResponse(1, "Ada", "Lovelace", "Ada Lovelace", "ada@x.com", "111", "Main St"), body[1]);
    }

    [Fact]
    public async Task GetGuests_NoGuests_Returns200WithEmptyList()
    {
        var result = await Guests().GetGuests(CancellationToken.None);

        var body = Assert.IsType<List<GuestResponse>>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Empty(body);
    }

    [Fact]
    public async Task GetGuests_PassesCancellationTokenToService()
    {
        using var cts = new CancellationTokenSource();

        await Guests().GetGuests(cts.Token);

        Assert.Equal(new[] { "ListGuestsAsync" }, _service.Calls);
        Assert.Equal(cts.Token, _service.LastListToken);
    }

    [Fact]
    public async Task GetGuests_ServiceFails_Returns500WithGenericErrorBody()
    {
        _service.ListGuests = () => throw new InvalidOperationException("db down");

        var result = await Guests().GetGuests(CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        var error = Assert.IsType<GuestListErrorResponse>(obj.Value);
        Assert.Equal("An unexpected error occurred while retrieving guests.", error.Message);
        Assert.Equal(500, error.Status);
        Assert.DoesNotContain("db down", error.Message);
    }

    [Fact]
    public async Task GetGuests_ServiceFails_LogsTheException()
    {
        var failure = new InvalidOperationException("db down");
        _service.ListGuests = () => throw failure;
        var logger = new CapturingLogger<GuestsController>();
        var controller = ControllerTestSupport.Attach(new GuestsController(_service, logger), form: new Dictionary<string, string>());

        await controller.GetGuests(CancellationToken.None);

        var entry = Assert.Single(logger.Entries);
        Assert.Equal(Microsoft.Extensions.Logging.LogLevel.Error, entry.Level);
        Assert.Same(failure, entry.Exception);
    }

    [Fact]
    public void Metadata_GetGuests_IsHttpGetRestrictedToUser()
    {
        var method = typeof(GuestsController).GetMethod(nameof(GuestsController.GetGuests))!;

        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Equal("USER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.Equal("api/admin/guests", typeof(GuestsController).GetCustomAttribute<RouteAttribute>()!.Template);
    }

    private sealed class CapturingLogger<T> : Microsoft.Extensions.Logging.ILogger<T>
    {
        public List<(Microsoft.Extensions.Logging.LogLevel Level, Exception? Exception)> Entries { get; } = new();

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(Microsoft.Extensions.Logging.LogLevel logLevel) => true;

        public void Log<TState>(Microsoft.Extensions.Logging.LogLevel logLevel, Microsoft.Extensions.Logging.EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter) =>
            Entries.Add((logLevel, exception));
    }

    // ============ Rate plans

    private RatePlansController RatePlans(IDictionary<string, string>? form = null) =>
        ControllerTestSupport.Attach(new RatePlansController(_service), form: form ?? new Dictionary<string, string>());

    [Fact]
    public async Task SaveRatePlan_Valid_RedirectsToAdminListWithSuccessMessage()
    {
        _service.SaveRatePlan = _ => Task.FromResult(new RatePlan());
        var controller = RatePlans(Form(("rate_plan_id", "4"), ("room_type_id", "2"), ("name", "Promo"), ("description", "D"), ("discount_percentage", "15")));

        var result = await controller.SaveRatePlan(new SaveRatePlanRequest(), CancellationToken.None);

        Assert.Equal("/admin/rate-plans", Assert.IsType<RedirectResult>(result).Url);
        Assert.Equal("RatePlan saved", controller.TempData["success"]);
        Assert.Equal(new SaveRatePlanCommand(4, 2, "Promo", "D", "15"), _service.LastCommand);
    }

    [Theory]
    [InlineData(typeof(ValidationException))]
    [InlineData(typeof(InvalidStateException))]
    public async Task SaveRatePlan_BusinessError_RedirectsWithErrorMessage(Type exceptionType)
    {
        _service.SaveRatePlan = _ => throw (Exception)Activator.CreateInstance(exceptionType, "discount_percentage must be 0-100")!;
        var controller = RatePlans();

        var result = await controller.SaveRatePlan(new SaveRatePlanRequest(), CancellationToken.None);

        Assert.Equal("/admin/rate-plans", Assert.IsType<RedirectResult>(result).Url);
        Assert.Equal("discount_percentage must be 0-100", controller.TempData["error"]);
    }

    [Fact]
    public async Task GetRatePlans_ReturnsMappedItemsAndRoomTypesInServiceOrder()
    {
        var single = new RoomTypeDto(1, "Single", "Small", 1, 80m);
        var suite = new RoomTypeDto(2, "Suite", "Big", 4, 250.5m);
        _service.ListRatePlans = () => Task.FromResult<IReadOnlyList<RatePlanDto>>(new List<RatePlanDto>
        {
            new(5, 1, "Early Bird", "Book early", 10m, single),
            new(6, 2, "Promo", "Summer", 12.5m, suite),
        });
        _service.ListTypes = () => Task.FromResult<IReadOnlyList<RoomTypeDto>>(new List<RoomTypeDto> { single, suite });

        var result = await RatePlans().GetRatePlans(CancellationToken.None);

        var ok = Assert.IsType<OkObjectResult>(result);
        var body = Assert.IsType<RatePlansResponse>(ok.Value);
        Assert.Equal(2, body.Items.Count);
        Assert.Equal(new RatePlanResponse(5, 1, new RoomTypeResponse(1, "Single", "Small", 1, 80m), "Early Bird", "Book early", 10m), body.Items[0]);
        Assert.Equal(new RatePlanResponse(6, 2, new RoomTypeResponse(2, "Suite", "Big", 4, 250.5m), "Promo", "Summer", 12.5m), body.Items[1]);
        Assert.Equal(
            new[] { new RoomTypeResponse(1, "Single", "Small", 1, 80m), new RoomTypeResponse(2, "Suite", "Big", 4, 250.5m) },
            body.RoomTypes);
    }

    [Fact]
    public async Task GetRatePlans_CallsRatePlansThenRoomTypes()
    {
        await RatePlans().GetRatePlans(CancellationToken.None);

        Assert.Equal(new[] { "ListRatePlansAsync", "ListRoomTypesAsync" }, _service.Calls);
    }

    [Fact]
    public async Task GetRatePlans_NoData_Returns200WithEmptyLists()
    {
        var result = await RatePlans().GetRatePlans(CancellationToken.None);

        var body = Assert.IsType<RatePlansResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Empty(body.Items);
        Assert.Empty(body.RoomTypes);
    }

    [Fact]
    public async Task GetRatePlans_PassesCancellationTokenToService()
    {
        using var cts = new CancellationTokenSource();

        await RatePlans().GetRatePlans(cts.Token);

        Assert.Equal(cts.Token, _service.LastListToken);
    }

    [Fact]
    public async Task GetRatePlans_ListRatePlansFails_PropagatesExceptionAndSkipsRoomTypes()
    {
        _service.ListRatePlans = () => throw new InvalidOperationException("db");

        await Assert.ThrowsAsync<InvalidOperationException>(() => RatePlans().GetRatePlans(CancellationToken.None));
        Assert.Equal(new[] { "ListRatePlansAsync" }, _service.Calls);
    }

    [Fact]
    public async Task GetRatePlans_ListRoomTypesFails_PropagatesException()
    {
        _service.ListTypes = () => throw new InvalidOperationException("db");

        await Assert.ThrowsAsync<InvalidOperationException>(() => RatePlans().GetRatePlans(CancellationToken.None));
    }

    [Fact]
    public void Metadata_GetRatePlans_IsHttpGetRestrictedToManagerOnAdminRoute()
    {
        var method = typeof(RatePlansController).GetMethod(nameof(RatePlansController.GetRatePlans))!;

        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Equal("MANAGER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.Equal("api/admin/rate-plans", typeof(RatePlansController).GetCustomAttribute<RouteAttribute>()!.Template);
    }

    [Fact]
    public async Task SaveRatePlan_UnexpectedFailure_IsRethrownToGlobalHandler()
    {
        _service.SaveRatePlan = _ => throw new FormatException("bad decimal");

        await Assert.ThrowsAsync<FormatException>(() => RatePlans().SaveRatePlan(new SaveRatePlanRequest(), CancellationToken.None));
    }

    // ============ Rooms

    private RoomsController Rooms(IDictionary<string, string>? form = null) =>
        ControllerTestSupport.Attach(new RoomsController(_service, NullLogger<RoomsController>.Instance), form: form ?? new Dictionary<string, string>());

    [Fact]
    public async Task SaveRoom_Valid_RedirectsToAdminRoomsWithSuccess()
    {
        _service.SaveRoom = _ => Task.FromResult(new Room());
        var controller = Rooms(Form(("room_id", "8"), ("room_type_id", "2"), ("room_number", "205"), ("floor", "2"), ("room_status", "AVAILABLE")));

        var result = await controller.SaveRoom(new SaveRoomRequest(), CancellationToken.None);

        Assert.Equal("/admin/rooms", Assert.IsType<RedirectResult>(result).Url);
        Assert.Equal("Room saved", controller.TempData["success"]);
        Assert.Equal(new SaveRoomCommand(8, 2, "205", "2", "AVAILABLE"), _service.LastCommand);
    }

    [Fact]
    public async Task SaveRoom_ValidationError_Returns400WithFallbackUrl()
    {
        _service.SaveRoom = _ => throw new ValidationException("floor must be an integer");

        var result = await Rooms().SaveRoom(new SaveRoomRequest(), CancellationToken.None);

        var error = Assert.IsType<SaveRoomErrorResponse>(Assert.IsType<BadRequestObjectResult>(result).Value);
        Assert.Equal("floor must be an integer", error.Message);
        Assert.Equal("/admin/rooms", error.FallbackUrl);
    }

    [Fact]
    public async Task SaveRoom_UnexpectedFailure_Returns500()
    {
        _service.SaveRoom = _ => throw new InvalidOperationException("db");

        var result = await Rooms().SaveRoom(new SaveRoomRequest { RoomId = "1" }, CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        Assert.Equal("/admin/rooms", ((SaveRoomErrorResponse)obj.Value!).FallbackUrl);
    }

    [Fact]
    public async Task GetRooms_ReturnsRoomsRoomTypesAndStatuses()
    {
        var single = new RoomType { RoomTypeId = 1, Name = "Single", Description = "Small", Capacity = 1, BaseRate = 80m };
        var suite = new RoomType { RoomTypeId = 2, Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 250.5m };
        _service.ListRoomsWithRoomType = () => Task.FromResult<IReadOnlyList<Room>>(new List<Room>
        {
            new() { RoomId = 10, RoomNumber = "101", Floor = 1, RoomStatusCode = "AVAILABLE", RoomType = single },
            new() { RoomId = 11, RoomNumber = "202", Floor = 2, RoomStatusCode = "MAINTENANCE", RoomType = suite },
        });
        _service.ListTypes = () => Task.FromResult<IReadOnlyList<RoomTypeDto>>(new List<RoomTypeDto>
        {
            new(1, "Single", "Small", 1, 80m),
            new(2, "Suite", "Big", 4, 250.5m),
        });

        var result = await Rooms().GetRooms(CancellationToken.None);

        var body = Assert.IsType<AdminRoomsResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Equal(2, body.Items.Count);
        Assert.Equal(
            new AdminRoomResponse(10, 1, new RoomTypeResponse(1, "Single", "Small", 1, 80m), "101", 1, "AVAILABLE", "AVAILABLE"),
            body.Items[0]);
        Assert.Equal(
            new AdminRoomResponse(11, 2, new RoomTypeResponse(2, "Suite", "Big", 4, 250.5m), "202", 2, "MAINTENANCE", "MAINTENANCE"),
            body.Items[1]);
        Assert.Equal(
            new[] { new RoomTypeResponse(1, "Single", "Small", 1, 80m), new RoomTypeResponse(2, "Suite", "Big", 4, 250.5m) },
            body.RoomTypes);
        Assert.Equal(new[] { "AVAILABLE", "OCCUPIED", "MAINTENANCE", "OUT_OF_SERVICE" }, body.Statuses);
        Assert.Equal(new[] { "ListRoomsWithRoomTypeAsync", "ListRoomTypesAsync" }, _service.Calls);
    }

    [Fact]
    public async Task GetRooms_NoData_Returns200WithEmptyListsAndAllStatuses()
    {
        var result = await Rooms().GetRooms(CancellationToken.None);

        var body = Assert.IsType<AdminRoomsResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Empty(body.Items);
        Assert.Empty(body.RoomTypes);
        Assert.Equal(4, body.Statuses.Count);
    }

    [Fact]
    public async Task GetRooms_PassesCancellationTokenToService()
    {
        using var cts = new CancellationTokenSource();

        await Rooms().GetRooms(cts.Token);

        Assert.Equal(cts.Token, _service.LastListToken);
    }

    [Fact]
    public async Task GetRooms_UnknownRoomStatusCode_PropagatesException()
    {
        _service.ListRoomsWithRoomType = () => Task.FromResult<IReadOnlyList<Room>>(new List<Room>
        {
            new() { RoomId = 1, RoomNumber = "101", RoomStatusCode = "BOGUS", RoomType = new RoomType { RoomTypeId = 1 } },
        });

        await Assert.ThrowsAnyAsync<ArgumentException>(() => Rooms().GetRooms(CancellationToken.None));
    }

    [Fact]
    public async Task GetRooms_ListRoomsFails_PropagatesException()
    {
        _service.ListRoomsWithRoomType = () => throw new InvalidOperationException("db");

        await Assert.ThrowsAsync<InvalidOperationException>(() => Rooms().GetRooms(CancellationToken.None));
    }

    [Fact]
    public async Task GetRooms_ListRoomTypesFails_PropagatesException()
    {
        _service.ListTypes = () => throw new InvalidOperationException("db");

        await Assert.ThrowsAsync<InvalidOperationException>(() => Rooms().GetRooms(CancellationToken.None));
    }

    [Fact]
    public void Metadata_GetRooms_IsHttpGetWithNoAuthorizeAttribute()
    {
        var method = typeof(RoomsController).GetMethod(nameof(RoomsController.GetRooms))!;

        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Null(method.GetCustomAttribute<AuthorizeAttribute>());
        Assert.Equal("api/admin/rooms", typeof(RoomsController).GetCustomAttribute<RouteAttribute>()!.Template);
    }

    [Fact]
    public void AdminRoomsResponse_Statuses_MatchRoomStatusEnumNames()
    {
        Assert.Equal(
            Enum.GetNames<HotelReservation.Domain.Enums.RoomStatus>(),
            new[] { "AVAILABLE", "OCCUPIED", "MAINTENANCE", "OUT_OF_SERVICE" });
    }

    [Fact]
    public void Metadata_SaveRoom_HasNoAuthorizeAttribute_SeeProductionNotes()
    {
        // Characterises current behaviour: unlike the other admin actions, SaveRoom carries no [Authorize] attribute.
        Assert.Null(typeof(RoomsController).GetMethod(nameof(RoomsController.SaveRoom))!.GetCustomAttribute<AuthorizeAttribute>());
    }

    // ============ Room types

    private RoomTypesController RoomTypes() =>
        ControllerTestSupport.Attach(new RoomTypesController(_service, NullLogger<RoomTypesController>.Instance));

    [Fact]
    public async Task SaveRoomType_New_Returns201WithMappedBody()
    {
        _service.SaveRoomType = c => Task.FromResult((new RoomType { RoomTypeId = 5, Name = c.Name, Description = c.Description, Capacity = c.Capacity, BaseRate = c.BaseRate }, true));
        var request = new SaveRoomTypeRequest { Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 250m };

        var result = await RoomTypes().SaveRoomType(request, CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(201, obj.StatusCode);
        var body = Assert.IsType<RoomTypeResponse>(obj.Value);
        Assert.Equal(new RoomTypeResponse(5, "Suite", "Big", 4, 250m), body);
        Assert.Equal(new SaveRoomTypeCommand(null, "Suite", "Big", 4, 250m), _service.LastCommand);
    }

    [Fact]
    public async Task SaveRoomType_Existing_Returns200()
    {
        _service.SaveRoomType = _ => Task.FromResult((new RoomType { RoomTypeId = 5 }, false));

        var result = await RoomTypes().SaveRoomType(
            new SaveRoomTypeRequest { RoomTypeId = 5, Name = "S", Description = "D", Capacity = 1, BaseRate = 1m }, CancellationToken.None);

        Assert.IsType<OkObjectResult>(result);
    }

    [Fact]
    public async Task SaveRoomType_ValidationError_Returns400()
    {
        _service.SaveRoomType = _ => throw new ValidationException("capacity must be at least 1");

        var result = await RoomTypes().SaveRoomType(
            new SaveRoomTypeRequest { Name = "S", Description = "D", Capacity = 0, BaseRate = 1m }, CancellationToken.None);

        var error = Assert.IsType<SaveRoomTypeErrorResponse>(Assert.IsType<BadRequestObjectResult>(result).Value);
        Assert.Equal("capacity must be at least 1", error.Message);
    }

    [Fact]
    public async Task SaveRoomType_UnexpectedFailure_Returns500()
    {
        _service.SaveRoomType = _ => throw new InvalidOperationException("db");

        var result = await RoomTypes().SaveRoomType(
            new SaveRoomTypeRequest { Name = "S", Description = "D", Capacity = 1, BaseRate = 1m }, CancellationToken.None);

        Assert.Equal(500, Assert.IsType<ObjectResult>(result).StatusCode);
    }

    [Fact]
    public async Task GetRoomTypes_WithData_Returns200WithMappedItemsInServiceOrder()
    {
        _service.ListTypes = () => Task.FromResult<IReadOnlyList<RoomTypeDto>>(new List<RoomTypeDto>
        {
            new(1, "Single", "Small", 1, 80m),
            new(2, "Suite", "Big", 4, 250.5m),
        });

        var result = await RoomTypes().GetRoomTypes(CancellationToken.None);

        var ok = Assert.IsType<OkObjectResult>(result);
        var body = Assert.IsType<List<RoomTypeResponse>>(ok.Value);
        Assert.Equal(
            new[] { new RoomTypeResponse(1, "Single", "Small", 1, 80m), new RoomTypeResponse(2, "Suite", "Big", 4, 250.5m) },
            body);
    }

    [Fact]
    public async Task GetRoomTypes_NoRoomTypes_Returns200WithEmptyList()
    {
        var result = await RoomTypes().GetRoomTypes(CancellationToken.None);

        var body = Assert.IsType<List<RoomTypeResponse>>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Empty(body);
    }

    [Fact]
    public async Task GetRoomTypes_PassesCancellationTokenToService()
    {
        using var cts = new CancellationTokenSource();

        await RoomTypes().GetRoomTypes(cts.Token);

        Assert.Equal(new[] { "ListRoomTypesAsync" }, _service.Calls);
        Assert.Equal(cts.Token, _service.LastListToken);
    }

    [Fact]
    public async Task GetRoomTypes_ServiceFails_PropagatesException()
    {
        _service.ListTypes = () => throw new InvalidOperationException("db");

        await Assert.ThrowsAsync<InvalidOperationException>(() => RoomTypes().GetRoomTypes(CancellationToken.None));
    }

    [Fact]
    public void Metadata_GetRoomTypes_IsHttpGetRestrictedToManager()
    {
        var method = typeof(RoomTypesController).GetMethod(nameof(RoomTypesController.GetRoomTypes))!;

        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Equal("MANAGER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.Equal("api/admin/room-types", typeof(RoomTypesController).GetCustomAttribute<RouteAttribute>()!.Template);
    }

    // ============ Seasonal rates

    private SeasonalRatesController Seasonal() => ControllerTestSupport.Attach(new SeasonalRatesController(_service));

    private static SaveSeasonalRateRequest SeasonalRequest(long? id = null) => new()
    {
        SeasonalRateId = id, RoomTypeId = 2, StartDate = new DateOnly(2025, 7, 1), EndDate = new DateOnly(2025, 7, 31), RateMultiplier = 1.5m,
    };

    [Fact]
    public async Task GetSeasonalRates_WithData_Returns200WithMappedItemsAndRoomTypes()
    {
        _service.ListSeasonal = () => Task.FromResult<IReadOnlyList<SeasonalRate>>(new List<SeasonalRate>
        {
            new()
            {
                SeasonalRateId = 1, RoomTypeId = 2, StartDate = new DateTime(2025, 7, 1, 13, 30, 0), EndDate = new DateTime(2025, 7, 31),
                RateMultiplier = 1.5m, RoomType = new RoomType { RoomTypeId = 2, Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 200m },
            },
            new() { SeasonalRateId = 2, RoomTypeId = 3, StartDate = new DateTime(2025, 12, 20), EndDate = new DateTime(2026, 1, 2), RateMultiplier = 2m },
        });
        _service.ListTypes = () => Task.FromResult<IReadOnlyList<RoomTypeDto>>(new List<RoomTypeDto>
        {
            new(2, "Suite", "Big", 4, 200m),
            new(3, "Single", "Small", 1, 80m),
        });

        var result = await Seasonal().GetSeasonalRates(CancellationToken.None);

        var body = Assert.IsType<SeasonalRatesResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Equal(2, body.Items.Count);
        Assert.Equal(1, body.Items[0].SeasonalRateId);
        Assert.Equal(2, body.Items[0].RoomTypeId);
        Assert.Equal(new DateOnly(2025, 7, 1), body.Items[0].StartDate);
        Assert.Equal(new DateOnly(2025, 7, 31), body.Items[0].EndDate);
        Assert.Equal(1.5m, body.Items[0].RateMultiplier);
        Assert.Equal(new RoomTypeDto(2, "Suite", "Big", 4, 200m), body.Items[0].RoomType);
        Assert.Null(body.Items[1].RoomType);
        Assert.Equal(new DateOnly(2026, 1, 2), body.Items[1].EndDate);
        Assert.Equal(new[] { 2L, 3L }, body.RoomTypes.Select(t => t.RoomTypeId));
        Assert.Equal(new RoomTypeResponse(3, "Single", "Small", 1, 80m), body.RoomTypes[1]);
    }

    [Fact]
    public async Task GetSeasonalRates_NoData_ReturnsEmptyCollections()
    {
        var result = await Seasonal().GetSeasonalRates(CancellationToken.None);

        var body = Assert.IsType<SeasonalRatesResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Empty(body.Items);
        Assert.Empty(body.RoomTypes);
    }

    [Fact]
    public async Task GetSeasonalRates_CallsSeasonalRatesBeforeRoomTypesWithSameToken()
    {
        using var cts = new CancellationTokenSource();

        await Seasonal().GetSeasonalRates(cts.Token);

        Assert.Equal(new[] { "ListSeasonalRatesAsync", "ListRoomTypesAsync" }, _service.Calls);
        Assert.Equal(cts.Token, _service.LastListToken);
    }

    [Fact]
    public async Task GetSeasonalRates_SeasonalRateLookupFails_PropagatesAndSkipsRoomTypes()
    {
        _service.ListSeasonal = () => throw new InvalidOperationException("db");

        await Assert.ThrowsAsync<InvalidOperationException>(() => Seasonal().GetSeasonalRates(CancellationToken.None));

        Assert.Equal(new[] { "ListSeasonalRatesAsync" }, _service.Calls);
    }

    [Fact]
    public async Task GetSeasonalRates_RoomTypeLookupFails_Propagates()
    {
        _service.ListTypes = () => throw new InvalidOperationException("db");

        await Assert.ThrowsAsync<InvalidOperationException>(() => Seasonal().GetSeasonalRates(CancellationToken.None));
    }

    [Fact]
    public void Metadata_GetSeasonalRates_IsHttpGetRestrictedToManager()
    {
        var method = typeof(SeasonalRatesController).GetMethod(nameof(SeasonalRatesController.GetSeasonalRates))!;

        Assert.Equal("MANAGER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Contains(
            method.GetCustomAttributes<ProducesResponseTypeAttribute>(),
            a => a.StatusCode == 200 && a.Type == typeof(SeasonalRatesResponse));
    }

    [Fact]
    public async Task SaveSeasonalRate_New_Returns201WithMessageAndRate()
    {
        _service.SaveSeasonal = c => Task.FromResult((
            new SeasonalRate { SeasonalRateId = 6, RoomTypeId = c.RoomTypeId, StartDate = c.StartDate, EndDate = c.EndDate, RateMultiplier = c.RateMultiplier }, true));

        var result = await Seasonal().SaveSeasonalRate(SeasonalRequest(), CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(201, obj.StatusCode);
        var body = Assert.IsType<SaveSeasonalRateResponse>(obj.Value);
        Assert.Equal("SeasonalRate saved", body.Message);
        Assert.Equal(6, body.SeasonalRate.SeasonalRateId);
        Assert.Equal(new DateOnly(2025, 7, 1), body.SeasonalRate.StartDate);
        Assert.Equal(1.5m, body.SeasonalRate.RateMultiplier);
        Assert.Equal(
            new SaveSeasonalRateCommand(null, 2, new DateTime(2025, 7, 1), new DateTime(2025, 7, 31), 1.5m),
            _service.LastCommand);
    }

    [Fact]
    public async Task SaveSeasonalRate_Existing_Returns200()
    {
        _service.SaveSeasonal = _ => Task.FromResult((new SeasonalRate { SeasonalRateId = 6 }, false));

        var result = await Seasonal().SaveSeasonalRate(SeasonalRequest(6), CancellationToken.None);

        Assert.IsType<OkObjectResult>(result);
    }

    [Fact]
    public async Task SaveSeasonalRate_ValidationError_Returns400WithStatusCodeBody()
    {
        _service.SaveSeasonal = _ => throw new ValidationException("SeasonalRate windows for the same room_type_id must not overlap");

        var result = await Seasonal().SaveSeasonalRate(SeasonalRequest(), CancellationToken.None);

        var error = Assert.IsType<ErrorResponse>(Assert.IsType<BadRequestObjectResult>(result).Value);
        Assert.Equal(400, error.StatusCode);
        Assert.Equal("SeasonalRate windows for the same room_type_id must not overlap", error.Message);
    }

    [Fact]
    public async Task SaveSeasonalRate_UnexpectedFailure_IsRethrown()
    {
        _service.SaveSeasonal = _ => throw new InvalidOperationException("db");

        await Assert.ThrowsAsync<InvalidOperationException>(() => Seasonal().SaveSeasonalRate(SeasonalRequest(), CancellationToken.None));
    }

    [Fact]
    public void Metadata_AdminActions_RequireManagerOrUserRole()
    {
        Assert.Equal("MANAGER", typeof(RatePlansController).GetMethod(nameof(RatePlansController.SaveRatePlan))!.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.Equal("MANAGER", typeof(RoomTypesController).GetMethod(nameof(RoomTypesController.SaveRoomType))!.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.Equal("MANAGER", typeof(SeasonalRatesController).GetMethod(nameof(SeasonalRatesController.SaveSeasonalRate))!.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.Equal("USER", typeof(GuestsController).GetMethod(nameof(GuestsController.SaveGuest))!.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
    }
}

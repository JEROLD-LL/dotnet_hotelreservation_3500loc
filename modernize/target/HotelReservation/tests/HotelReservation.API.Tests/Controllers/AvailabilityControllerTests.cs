using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Domain.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class AvailabilityControllerTests
{
    private readonly FakeAvailabilityService _service = new();
    private readonly FakeMasterDataService _masterData = new();
    private readonly FakePricingEngine _pricing = new();

    private AvailabilityController Create(IDictionary<string, string>? query = null)
    {
        var q = query ?? new Dictionary<string, string>
        {
            ["room_type_id"] = "7",
            ["check_in_date"] = "2025-06-10",
            ["check_out_date"] = "2025-06-15",
        };
        return ControllerTestSupport.Attach(new AvailabilityController(_service, _masterData, _pricing), q);
    }

    [Fact]
    public void Constructor_NullAvailabilityService_Throws()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new AvailabilityController(null!, new FakeMasterDataService(), new FakePricingEngine()));
        Assert.Equal("availabilityService", ex.ParamName);
    }

    [Fact]
    public void Constructor_NullMasterDataService_Throws()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new AvailabilityController(_service, null!, _pricing));
        Assert.Equal("masterDataService", ex.ParamName);
    }

    [Fact]
    public void Constructor_NullPricingEngine_Throws()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new AvailabilityController(_service, _masterData, null!));
        Assert.Equal("pricingEngine", ex.ParamName);
    }

    [Fact]
    public async Task Availability_Rooms_ReturnsMappedRoomsAndPassesParsedArguments()
    {
        (long, DateTime, DateTime) received = default;
        _service.Check = (type, checkIn, checkOut) =>
        {
            received = (type, checkIn, checkOut);
            IReadOnlyList<Room> rooms = new List<Room>
            {
                new()
                {
                    RoomId = 1, RoomNumber = "101", Floor = 1, RoomStatusCode = "AVAILABLE",
                    RoomType = new RoomType { RoomTypeId = 7, Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 200m },
                },
            };
            return Task.FromResult(rooms);
        };

        var json = ControllerTestSupport.Json(await Create().Availability(CancellationToken.None));

        Assert.Equal((7L, new DateTime(2025, 6, 10), new DateTime(2025, 6, 15)), received);
        var room = Assert.Single(json.EnumerateArray());
        Assert.Equal(1, room.GetProperty("roomId").GetInt64());
        Assert.Equal(7, room.GetProperty("roomTypeId").GetInt64());
        Assert.Equal("101", room.GetProperty("roomNumber").GetString());
        Assert.Equal("AVAILABLE", room.GetProperty("roomStatusCode").GetString());
        Assert.Equal("AVAILABLE", room.GetProperty("roomStatus").GetString());
        Assert.Equal("Suite", room.GetProperty("roomType").GetProperty("name").GetString());
        Assert.Equal(200m, room.GetProperty("roomType").GetProperty("baseRate").GetDecimal());
    }

    [Fact]
    public async Task Availability_NoRooms_ReturnsEmptyArray()
    {
        _service.Check = (_, _, _) => Task.FromResult<IReadOnlyList<Room>>(new List<Room>());

        var json = ControllerTestSupport.Json(await Create().Availability(CancellationToken.None));

        Assert.Equal(System.Text.Json.JsonValueKind.Array, json.ValueKind);
        Assert.Empty(json.EnumerateArray());
    }

    [Fact]
    public async Task Availability_ValidationFailure_Returns400WithErrorBody()
    {
        _service.Check = (_, _, _) => throw new ValidationException("check_out_date must be after check_in_date");
        var controller = Create();

        var json = ControllerTestSupport.Json(await controller.Availability(CancellationToken.None));

        Assert.Equal(400, controller.Response.StatusCode);
        Assert.Equal("ValidationException", json.GetProperty("error").GetString());
        Assert.Equal("check_out_date must be after check_in_date", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task Availability_MissingRoomTypeId_ThrowsInvalidOperation_AsLegacyNullableAccess()
    {
        var controller = Create(new Dictionary<string, string> { ["room_type_id"] = "abc" });
        controller.ControllerContext.HttpContext.Request.ContentType = "application/x-www-form-urlencoded";
        controller.ControllerContext.HttpContext.Request.Form = new Microsoft.AspNetCore.Http.FormCollection(new Dictionary<string, Microsoft.Extensions.Primitives.StringValues>());

        await Assert.ThrowsAsync<InvalidOperationException>(() => controller.Availability(CancellationToken.None));
    }

    [Fact]
    public void Metadata_RequiresUserRoleAndRoutesToApiAvailability()
    {
        Assert.Equal("api/availability", typeof(AvailabilityController).GetCustomAttribute<RouteAttribute>()!.Template);
        var method = typeof(AvailabilityController).GetMethod(nameof(AvailabilityController.Availability))!;
        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Equal("USER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
    }

    [Fact]
    public async Task AvailabilityForm_RoomTypes_ReturnsMappedRoomTypesInOrder()
    {
        _masterData.ListTypes = () => Task.FromResult<IReadOnlyList<RoomTypeDto>>(new List<RoomTypeDto>
        {
            new(1, "Standard", "Cozy", 2, 99.5m),
            new(2, "Suite", "Big", 4, 250m),
        });

        var json = ControllerTestSupport.Json(await Create().AvailabilityForm(CancellationToken.None));

        var items = json.EnumerateArray().ToList();
        Assert.Equal(2, items.Count);
        Assert.Equal(1, items[0].GetProperty("roomTypeId").GetInt64());
        Assert.Equal("Standard", items[0].GetProperty("name").GetString());
        Assert.Equal("Cozy", items[0].GetProperty("description").GetString());
        Assert.Equal(2, items[0].GetProperty("capacity").GetInt32());
        Assert.Equal(99.5m, items[0].GetProperty("baseRate").GetDecimal());
        Assert.Equal(2, items[1].GetProperty("roomTypeId").GetInt64());
        Assert.Equal("Suite", items[1].GetProperty("name").GetString());
        Assert.Equal(250m, items[1].GetProperty("baseRate").GetDecimal());
    }

    [Fact]
    public async Task AvailabilityForm_NoRoomTypes_ReturnsEmptyArray()
    {
        var json = ControllerTestSupport.Json(await Create().AvailabilityForm(CancellationToken.None));

        Assert.Equal(System.Text.Json.JsonValueKind.Array, json.ValueKind);
        Assert.Empty(json.EnumerateArray());
    }

    [Fact]
    public async Task AvailabilityForm_LoadsRoomTypesOnceAndForwardsCancellationToken()
    {
        using var cts = new CancellationTokenSource();

        await Create().AvailabilityForm(cts.Token);

        Assert.Equal(new[] { "ListRoomTypesAsync" }, _masterData.Calls);
        Assert.Equal(cts.Token, _masterData.LastListToken);
    }

    [Fact]
    public async Task AvailabilityForm_DoesNotCallAvailabilityService()
    {
        // FakeAvailabilityService.Check is null; any call would throw NullReferenceException.
        var result = await Create().AvailabilityForm(CancellationToken.None);

        Assert.IsType<ContentResult>(result);
    }

    [Fact]
    public async Task AvailabilityForm_DoesNotRequireQueryParameters()
    {
        var controller = ControllerTestSupport.Attach(new AvailabilityController(_service, _masterData, _pricing));

        var json = ControllerTestSupport.Json(await controller.AvailabilityForm(CancellationToken.None));

        Assert.Equal(System.Text.Json.JsonValueKind.Array, json.ValueKind);
    }

    [Fact]
    public async Task AvailabilityForm_ServiceFailure_PropagatesException()
    {
        _masterData.ListTypes = () => throw new InvalidOperationException("db down");

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() => Create().AvailabilityForm(CancellationToken.None));

        Assert.Equal("db down", ex.Message);
    }

    [Fact]
    public void AvailabilityForm_Metadata_IsGetFormRestrictedToUserRole()
    {
        var method = typeof(AvailabilityController).GetMethod(nameof(AvailabilityController.AvailabilityForm))!;

        Assert.Equal("form", method.GetCustomAttribute<HttpGetAttribute>()!.Template);
        Assert.Equal("USER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        var produced = method.GetCustomAttributes<ProducesResponseTypeAttribute>().Select(a => a.StatusCode).ToList();
        Assert.Contains(200, produced);
        Assert.Contains(401, produced);
        Assert.Contains(403, produced);
    }

    // ----- CheckAvailability (POST api/availability) -----

    private static readonly IDictionary<string, string> SearchForm = new Dictionary<string, string>
    {
        ["room_type_id"] = "7",
        ["check_in_date"] = "2025-06-10 15:00",
        ["check_out_date"] = "2025-06-15",
    };

    private AvailabilityController CreatePost(IDictionary<string, string>? form = null) =>
        ControllerTestSupport.Attach(new AvailabilityController(_service, _masterData, _pricing), query: null, form: form ?? SearchForm);

    private static RatePlanDto Plan(long id, string name = "Standard", decimal discount = 0m) =>
        new(id, 7, name, "desc " + name, discount, new RoomTypeDto(7, "Suite", "Big", 4, 200m));

    private void NoRooms() => _service.Check = (_, _, _) => Task.FromResult<IReadOnlyList<Room>>(new List<Room>());

    [Fact]
    public async Task CheckAvailability_WithRatePlans_QuotesFirstPlanAndReturnsFullPageData()
    {
        (long, DateTime, DateTime) checkReceived = default;
        _service.Check = (type, i, o) =>
        {
            checkReceived = (type, i, o);
            return Task.FromResult<IReadOnlyList<Room>>(new List<Room>
            {
                new()
                {
                    RoomId = 11, RoomNumber = "201", Floor = 2, RoomStatusCode = "AVAILABLE",
                    RoomType = new RoomType { RoomTypeId = 7, Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 200m },
                },
            });
        };
        _masterData.FindRatePlansByRoomType = _ => Task.FromResult<IReadOnlyList<RatePlanDto>>(new List<RatePlanDto> { Plan(5, "Early", 10m), Plan(6, "Late", 5m) });
        _pricing.Calculate = (_, _, _, _) =>
        {
            var b = new PriceBreakdownDto(180m, 990m) { Nights = 5, Subtotal = 900m, TaxAmount = 90m };
            b.AddNightRate(180m);
            return Task.FromResult(b);
        };
        _masterData.ListGuests = () => Task.FromResult<IReadOnlyList<GuestDto>>(new List<GuestDto>
        {
            new(3, "Ann", "Lee", "ann@x.com", "555", "1 Main St"),
        });
        _masterData.ListTypes = () => Task.FromResult<IReadOnlyList<RoomTypeDto>>(new List<RoomTypeDto> { new(7, "Suite", "Big", 4, 200m) });

        var json = ControllerTestSupport.Json(await CreatePost().CheckAvailability(CancellationToken.None));

        Assert.Equal((7L, new DateTime(2025, 6, 10), new DateTime(2025, 6, 15)), checkReceived);
        var call = Assert.Single(_pricing.Calls);
        Assert.Equal((7L, 5L, new DateTime(2025, 6, 10), new DateTime(2025, 6, 15)), call);

        Assert.Equal(7, json.GetProperty("room_type_id").GetInt64());
        Assert.Equal("2025-06-10", json.GetProperty("check_in_date").GetString());
        Assert.Equal("2025-06-15", json.GetProperty("check_out_date").GetString());

        var room = Assert.Single(json.GetProperty("rooms").EnumerateArray());
        Assert.Equal("201", room.GetProperty("roomNumber").GetString());
        Assert.Equal("Suite", room.GetProperty("roomType").GetProperty("name").GetString());

        var plans = json.GetProperty("ratePlans").EnumerateArray().ToList();
        Assert.Equal(2, plans.Count);
        Assert.Equal(5, plans[0].GetProperty("ratePlanId").GetInt64());
        Assert.Equal("Early", plans[0].GetProperty("name").GetString());
        Assert.Equal(10m, plans[0].GetProperty("discountPercentage").GetDecimal());
        Assert.Equal("Suite", plans[0].GetProperty("roomType").GetProperty("name").GetString());

        var quote = json.GetProperty("quote");
        Assert.Equal(5, quote.GetProperty("nights").GetInt32());
        Assert.Equal(180m, quote.GetProperty("nightlyRate").GetDecimal());
        Assert.Equal(900m, quote.GetProperty("subtotal").GetDecimal());
        Assert.Equal(90m, quote.GetProperty("taxAmount").GetDecimal());
        Assert.Equal(990m, quote.GetProperty("totalAmount").GetDecimal());
        Assert.Equal(1, quote.GetProperty("nightRates").GetArrayLength());

        var guest = Assert.Single(json.GetProperty("guests").EnumerateArray());
        Assert.Equal("Ann Lee", guest.GetProperty("fullName").GetString());
        Assert.Equal("ann@x.com", guest.GetProperty("email").GetString());
        Assert.Equal("1 Main St", guest.GetProperty("address").GetString());

        var type = Assert.Single(json.GetProperty("roomTypes").EnumerateArray());
        Assert.Equal(200m, type.GetProperty("baseRate").GetDecimal());
    }

    [Fact]
    public async Task CheckAvailability_NoRatePlans_QuoteIsNullAndPricingNotCalled()
    {
        NoRooms();

        var json = ControllerTestSupport.Json(await CreatePost().CheckAvailability(CancellationToken.None));

        Assert.Equal(System.Text.Json.JsonValueKind.Null, json.GetProperty("quote").ValueKind);
        Assert.Empty(_pricing.Calls);
        Assert.Equal(0, json.GetProperty("rooms").GetArrayLength());
        Assert.Equal(0, json.GetProperty("ratePlans").GetArrayLength());
        Assert.Equal(0, json.GetProperty("guests").GetArrayLength());
        Assert.Equal(0, json.GetProperty("roomTypes").GetArrayLength());
    }

    [Fact]
    public async Task CheckAvailability_LoadsMasterDataInLegacyOrderAndForwardsToken()
    {
        using var cts = new CancellationTokenSource();
        NoRooms();

        await CreatePost().CheckAvailability(cts.Token);

        Assert.Equal(
            new[] { "FindRatePlansByRoomTypeIdAsync", "ListGuestsAsync", "ListRoomTypesAsync" },
            _masterData.Calls);
        Assert.Equal(cts.Token, _masterData.LastListToken);
    }

    [Fact]
    public async Task CheckAvailability_RatePlanLookupUsesRequestedRoomType()
    {
        long? looked = null;
        NoRooms();
        _masterData.FindRatePlansByRoomType = id =>
        {
            looked = id;
            return Task.FromResult<IReadOnlyList<RatePlanDto>>(new List<RatePlanDto>());
        };

        await CreatePost().CheckAvailability(CancellationToken.None);

        Assert.Equal(7L, looked);
    }

    [Fact]
    public async Task CheckAvailability_ValidationException_RedirectsToAvailabilityWithTempDataError()
    {
        _service.Check = (_, _, _) => throw new ValidationException("check_out_date must be after check_in_date");
        var controller = CreatePost();

        var result = await controller.CheckAvailability(CancellationToken.None);

        var redirect = Assert.IsType<RedirectResult>(result);
        Assert.Equal("/availability", redirect.Url);
        Assert.Equal("check_out_date must be after check_in_date", controller.TempData["error"]);
        Assert.Empty(_pricing.Calls);
        Assert.Empty(_masterData.Calls);
    }

    [Fact]
    public async Task CheckAvailability_ValidationExceptionFromPricing_Redirects()
    {
        NoRooms();
        _masterData.FindRatePlansByRoomType = _ => Task.FromResult<IReadOnlyList<RatePlanDto>>(new List<RatePlanDto> { Plan(5) });
        _pricing.Calculate = (_, _, _, _) => throw new ValidationException("no price");
        var controller = CreatePost();

        var result = await controller.CheckAvailability(CancellationToken.None);

        Assert.Equal("/availability", Assert.IsType<RedirectResult>(result).Url);
        Assert.Equal("no price", controller.TempData["error"]);
    }

    [Fact]
    public async Task CheckAvailability_OtherException_Propagates()
    {
        _service.Check = (_, _, _) => throw new InvalidOperationException("db down");

        await Assert.ThrowsAsync<InvalidOperationException>(() => CreatePost().CheckAvailability(CancellationToken.None));
    }

    [Fact]
    public async Task CheckAvailability_MissingRoomTypeId_ThrowsInvalidOperation_AsLegacyNullableAccess()
    {
        var form = new Dictionary<string, string>
        {
            ["room_type_id"] = "abc",
            ["check_in_date"] = "2025-06-10",
            ["check_out_date"] = "2025-06-15",
        };

        await Assert.ThrowsAsync<InvalidOperationException>(() => CreatePost(form).CheckAvailability(CancellationToken.None));
    }

    [Fact]
    public async Task CheckAvailability_UnparseableDate_ThrowsFormatException()
    {
        var form = new Dictionary<string, string>
        {
            ["room_type_id"] = "7",
            ["check_in_date"] = "garbage",
            ["check_out_date"] = "2025-06-15",
        };

        await Assert.ThrowsAsync<FormatException>(() => CreatePost(form).CheckAvailability(CancellationToken.None));
    }

    [Fact]
    public void CheckAvailability_Metadata_IsPostRestrictedToUserRole()
    {
        var method = typeof(AvailabilityController).GetMethod(nameof(AvailabilityController.CheckAvailability))!;

        Assert.NotNull(method.GetCustomAttribute<HttpPostAttribute>());
        Assert.Equal("USER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        var produced = method.GetCustomAttributes<ProducesResponseTypeAttribute>().Select(a => a.StatusCode).ToList();
        Assert.Contains(200, produced);
        Assert.Contains(302, produced);
        Assert.Contains(401, produced);
        Assert.Contains(403, produced);
        Assert.Contains(500, produced);
    }
}

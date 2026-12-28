using System.Reflection;
using System.Text.Json;
using HotelReservation.API.Controllers;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class PricingControllerTests
{
    private readonly FakePricingEngine _pricing = new();

    private PricingController Create(IDictionary<string, string>? query = null)
    {
        var q = query ?? new Dictionary<string, string>
        {
            ["room_type_id"] = "7",
            ["rate_plan_id"] = "3",
            ["check_in_date"] = "2025-06-10 14:30",
            ["check_out_date"] = "2025-06-13",
        };
        return ControllerTestSupport.Attach(new PricingController(_pricing), q);
    }

    private static PriceBreakdownDto Breakdown()
    {
        var dto = new PriceBreakdownDto(100m, 330m) { Nights = 3, Subtotal = 300m, TaxAmount = 30m };
        dto.AddNightRate(90m);
        dto.AddNightRate(100m);
        dto.AddNightRate(110m);
        return dto;
    }

    [Fact]
    public void Constructor_NullPricingEngine_Throws()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new PricingController(null!));
        Assert.Equal("pricingEngine", ex.ParamName);
    }

    [Fact]
    public async Task Price_ValidRequest_ReturnsBreakdownJson()
    {
        _pricing.Calculate = (_, _, _, _) => Task.FromResult(Breakdown());

        var json = ControllerTestSupport.Json(await Create().Price(CancellationToken.None));

        Assert.Equal(3, json.GetProperty("nights").GetInt32());
        Assert.Equal(100m, json.GetProperty("nightlyRate").GetDecimal());
        Assert.Equal(300m, json.GetProperty("subtotal").GetDecimal());
        Assert.Equal(30m, json.GetProperty("taxAmount").GetDecimal());
        Assert.Equal(330m, json.GetProperty("totalAmount").GetDecimal());
        Assert.Equal(new[] { 90m, 100m, 110m }, json.GetProperty("nightRates").EnumerateArray().Select(e => e.GetDecimal()).ToArray());
    }

    [Fact]
    public async Task Price_PassesParsedArgumentsAndTokenToEngine_DateOnly()
    {
        using var cts = new CancellationTokenSource();
        _pricing.Calculate = (_, _, _, _) => Task.FromResult(Breakdown());

        await Create().Price(cts.Token);

        var call = Assert.Single(_pricing.Calls);
        Assert.Equal((7L, 3L, new DateTime(2025, 6, 10), new DateTime(2025, 6, 13)), call);
        Assert.Equal(cts.Token, _pricing.LastToken);
    }

    [Fact]
    public async Task Price_EmptyNightRates_SerializesEmptyArray()
    {
        _pricing.Calculate = (_, _, _, _) => Task.FromResult(new PriceBreakdownDto(0m, 0m));

        var json = ControllerTestSupport.Json(await Create().Price(CancellationToken.None));

        Assert.Equal(JsonValueKind.Array, json.GetProperty("nightRates").ValueKind);
        Assert.Equal(0, json.GetProperty("nightRates").GetArrayLength());
        Assert.Equal(0, json.GetProperty("nights").GetInt32());
    }

    [Fact]
    public async Task Price_ValidationException_Returns400WithErrorBody()
    {
        _pricing.Calculate = (_, _, _, _) => throw new ValidationException("Rate plan does not belong to room type");
        var controller = Create();

        var json = ControllerTestSupport.Json(await controller.Price(CancellationToken.None));

        Assert.Equal(400, controller.Response.StatusCode);
        Assert.Equal("ValidationException", json.GetProperty("error").GetString());
        Assert.Equal("Rate plan does not belong to room type", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task Price_OtherException_Propagates()
    {
        _pricing.Calculate = (_, _, _, _) => throw new InvalidOperationException("boom");

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() => Create().Price(CancellationToken.None));

        Assert.Equal("boom", ex.Message);
    }

    [Fact]
    public async Task Price_NonNumericRoomTypeId_ThrowsInvalidOperation_AsLegacyNullableAccess()
    {
        var controller = Create(new Dictionary<string, string>
        {
            ["room_type_id"] = "abc",
            ["rate_plan_id"] = "3",
            ["check_in_date"] = "2025-06-10",
            ["check_out_date"] = "2025-06-13",
        });
        controller.ControllerContext.HttpContext.Request.ContentType = "application/x-www-form-urlencoded";
        controller.ControllerContext.HttpContext.Request.Form = new Microsoft.AspNetCore.Http.FormCollection(
            new Dictionary<string, Microsoft.Extensions.Primitives.StringValues>());

        await Assert.ThrowsAsync<InvalidOperationException>(() => controller.Price(CancellationToken.None));
        Assert.Empty(_pricing.Calls);
    }

    [Fact]
    public async Task Price_MissingRatePlanId_ThrowsInvalidOperation()
    {
        var controller = Create(new Dictionary<string, string>
        {
            ["room_type_id"] = "7",
            ["check_in_date"] = "2025-06-10",
            ["check_out_date"] = "2025-06-13",
        });
        controller.ControllerContext.HttpContext.Request.ContentType = "application/x-www-form-urlencoded";
        controller.ControllerContext.HttpContext.Request.Form = new Microsoft.AspNetCore.Http.FormCollection(
            new Dictionary<string, Microsoft.Extensions.Primitives.StringValues>());

        await Assert.ThrowsAsync<InvalidOperationException>(() => controller.Price(CancellationToken.None));
    }

    [Fact]
    public async Task Price_UnparseableDate_ThrowsFormatException()
    {
        var controller = Create(new Dictionary<string, string>
        {
            ["room_type_id"] = "7",
            ["rate_plan_id"] = "3",
            ["check_in_date"] = "not-a-date",
            ["check_out_date"] = "2025-06-13",
        });

        await Assert.ThrowsAsync<FormatException>(() => controller.Price(CancellationToken.None));
    }

    [Fact]
    public void Metadata_IsAnonymousGetOnApiPrice()
    {
        Assert.Equal("api/price", typeof(PricingController).GetCustomAttribute<RouteAttribute>()!.Template);
        var method = typeof(PricingController).GetMethod(nameof(PricingController.Price))!;
        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Null(method.GetCustomAttribute<AuthorizeAttribute>());
        Assert.Null(typeof(PricingController).GetCustomAttribute<AuthorizeAttribute>());
        var produced = method.GetCustomAttributes<ProducesResponseTypeAttribute>().Select(a => a.StatusCode).ToList();
        Assert.Contains(200, produced);
        Assert.Contains(400, produced);
        Assert.Contains(500, produced);
    }
}

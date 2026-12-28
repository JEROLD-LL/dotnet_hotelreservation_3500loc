using System.Text.Json;
using HotelReservation.API.Models.Responses;
using Xunit;

namespace HotelReservation.API.Tests.Models;

public sealed class PriceBreakdownResponseTests
{
    [Fact]
    public void Constructor_AssignsAllMembers()
    {
        var rates = new List<decimal> { 10m, 20m };

        var response = new PriceBreakdownResponse(2, 15m, 30m, 3m, 33m, rates);

        Assert.Equal(2, response.Nights);
        Assert.Equal(15m, response.NightlyRate);
        Assert.Equal(30m, response.Subtotal);
        Assert.Equal(3m, response.TaxAmount);
        Assert.Equal(33m, response.TotalAmount);
        Assert.Equal(rates, response.NightRates);
    }

    [Fact]
    public void Equality_SameRateListInstance_IsEqual()
    {
        var rates = new List<decimal> { 10m };

        Assert.Equal(new PriceBreakdownResponse(1, 10m, 10m, 1m, 11m, rates), new PriceBreakdownResponse(1, 10m, 10m, 1m, 11m, rates));
        Assert.NotEqual(new PriceBreakdownResponse(1, 10m, 10m, 1m, 11m, rates), new PriceBreakdownResponse(2, 10m, 10m, 1m, 11m, rates));
    }

    [Fact]
    public void Serialize_CamelCase_ContainsAllFields()
    {
        var response = new PriceBreakdownResponse(1, 10m, 10m, 1m, 11m, new[] { 10m });

        var json = JsonSerializer.SerializeToElement(response, new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase });

        Assert.Equal(1, json.GetProperty("nights").GetInt32());
        Assert.Equal(11m, json.GetProperty("totalAmount").GetDecimal());
        Assert.Equal(1, json.GetProperty("nightRates").GetArrayLength());
    }
}

using HotelReservation.Application.DTOs;
using Xunit;

namespace HotelReservation.Application.Tests.DTOs;

public sealed class PriceBreakdownDtoTests
{
    [Fact]
    public void Constructor_SetsRatesAndDefaultsOtherMembers()
    {
        var dto = new PriceBreakdownDto(120m, 396m);

        Assert.Equal(120m, dto.NightlyRate);
        Assert.Equal(396m, dto.TotalAmount);
        Assert.Equal(0, dto.Nights);
        Assert.Equal(0m, dto.Subtotal);
        Assert.Equal(0m, dto.TaxAmount);
        Assert.Empty(dto.NightRates);
    }

    [Fact]
    public void InitProperties_AreAssignedByObjectInitializer()
    {
        var dto = new PriceBreakdownDto(100m, 330m) { Nights = 3, Subtotal = 300m, TaxAmount = 30m };

        Assert.Equal(3, dto.Nights);
        Assert.Equal(300m, dto.Subtotal);
        Assert.Equal(30m, dto.TaxAmount);
    }

    [Fact]
    public void AddNightRate_PreservesStayOrderIncludingDuplicates()
    {
        var dto = new PriceBreakdownDto(100m, 330m);

        dto.AddNightRate(90m);
        dto.AddNightRate(110m);
        dto.AddNightRate(90m);

        Assert.Equal(new[] { 90m, 110m, 90m }, dto.NightRates);
    }

    [Fact]
    public void NightRates_ReflectsLaterAdditionsOnSameView()
    {
        var dto = new PriceBreakdownDto(1m, 1m);
        var view = dto.NightRates;

        dto.AddNightRate(5m);

        Assert.Single(view);
        Assert.Equal(5m, view[0]);
    }

    [Fact]
    public void With_CopiesInitProperties_ButSharesNightRateList()
    {
        var dto = new PriceBreakdownDto(100m, 330m) { Nights = 1 };
        dto.AddNightRate(100m);

        var copy = dto with { TotalAmount = 400m };

        Assert.Equal(400m, copy.TotalAmount);
        Assert.Equal(1, copy.Nights);
        Assert.Equal(new[] { 100m }, copy.NightRates);
    }
}

using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Pricing;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using Xunit;

namespace HotelReservation.Application.Tests.Pricing;

public sealed class PricingEngineTests
{
    private static readonly DateTime In = new(2025, 6, 10);
    private static readonly DateTime Out = new(2025, 6, 13);

    private readonly FakeRoomTypeRepository _roomTypes = new();
    private readonly FakeRatePlanRepository _ratePlans = new();
    private readonly FakePricingReadRepository _pricingRead = new();
    private readonly RecordingAuditLog _audit = new();
    private readonly PricingEngine _engine;

    public PricingEngineTests()
    {
        _engine = new PricingEngine(_roomTypes, _ratePlans, _pricingRead, _audit);
        _roomTypes.Store[7] = new RoomType { RoomTypeId = 7, BaseRate = 100m };
        _ratePlans.Store[8] = new RatePlan { RatePlanId = 8, RoomTypeId = 7, DiscountPercentage = 0m };
    }

    [Fact]
    public void Constructor_NullDependency_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new PricingEngine(null!, _ratePlans, _pricingRead, _audit));
        Assert.Throws<ArgumentNullException>(() => new PricingEngine(_roomTypes, null!, _pricingRead, _audit));
        Assert.Throws<ArgumentNullException>(() => new PricingEngine(_roomTypes, _ratePlans, null!, _audit));
        Assert.Throws<ArgumentNullException>(() => new PricingEngine(_roomTypes, _ratePlans, _pricingRead, null!));
    }

    [Fact]
    public async Task Calculate_BaseRateNoDiscountNoSeason_ChargesBaseRatePerNightPlusTax()
    {
        var result = await _engine.CalculateReservationPriceAsync(7, 8, In, Out, CancellationToken.None);

        Assert.Equal(3, result.Nights);
        Assert.Equal(new[] { 100m, 100m, 100m }, result.NightRates);
        Assert.Equal(300m, result.Subtotal);
        Assert.Equal(30m, result.TaxAmount);
        Assert.Equal(330m, result.TotalAmount);
        Assert.Equal(100m, result.NightlyRate);
    }

    [Fact]
    public async Task Calculate_Success_AuditsPriceWithTotalTwoDecimals()
    {
        await _engine.CalculateReservationPriceAsync(7, 8, In, Out, CancellationToken.None);

        Assert.Equal(new[] { "price:7:8:330.00" }, _audit.Entries);
    }

    [Fact]
    public async Task Calculate_DiscountPercentage_ReducesNightRate()
    {
        _ratePlans.Store[8].DiscountPercentage = 10m;

        var result = await _engine.CalculateReservationPriceAsync(7, 8, In, In.AddDays(1), CancellationToken.None);

        Assert.Equal(new[] { 90m }, result.NightRates);
        Assert.Equal(90m, result.Subtotal);
        Assert.Equal(9m, result.TaxAmount);
        Assert.Equal(99m, result.TotalAmount);
    }

    [Fact]
    public async Task Calculate_SeasonalWindow_AppliesMultiplierOnlyToCoveredNights()
    {
        _pricingRead.SeasonalRates.Add(new SeasonalRate
        {
            SeasonalRateId = 1, RoomTypeId = 7, RateMultiplier = 1.5m,
            StartDate = new DateTime(2025, 6, 11), EndDate = new DateTime(2025, 6, 11),
        });

        var result = await _engine.CalculateReservationPriceAsync(7, 8, In, Out, CancellationToken.None);

        Assert.Equal(new[] { 100m, 150m, 100m }, result.NightRates);
        Assert.Equal(350m, result.Subtotal);
    }

    [Fact]
    public async Task Calculate_OverlappingSeasonalWindows_ThrowsValidationWithoutAudit()
    {
        _pricingRead.SeasonalRates.Add(new SeasonalRate { RoomTypeId = 7, RateMultiplier = 1.2m, StartDate = In, EndDate = Out });
        _pricingRead.SeasonalRates.Add(new SeasonalRate { RoomTypeId = 7, RateMultiplier = 1.3m, StartDate = In, EndDate = Out });

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _engine.CalculateReservationPriceAsync(7, 8, In, Out, CancellationToken.None));

        Assert.Equal("Overlapping SeasonalRate windows for night 2025-06-10", ex.Message);
        Assert.Empty(_audit.Entries);
    }

    [Fact]
    public async Task Calculate_UnknownRoomType_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _engine.CalculateReservationPriceAsync(99, 8, In, Out, CancellationToken.None));

        Assert.Equal("RoomType not found: 99", ex.Message);
        Assert.Empty(_audit.Entries);
    }

    [Fact]
    public async Task Calculate_UnknownRatePlan_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _engine.CalculateReservationPriceAsync(7, 99, In, Out, CancellationToken.None));

        Assert.Equal("RatePlan not found: 99", ex.Message);
    }

    [Fact]
    public async Task Calculate_RatePlanOfOtherRoomType_Throws()
    {
        _ratePlans.Store[8].RoomTypeId = 55;

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _engine.CalculateReservationPriceAsync(7, 8, In, Out, CancellationToken.None));

        Assert.Equal("RatePlan.room_type_id does not match RoomType", ex.Message);
    }

    [Theory]
    [InlineData(-1)]
    [InlineData(101)]
    public async Task Calculate_DiscountOutOfRange_Throws(int discount)
    {
        _ratePlans.Store[8].DiscountPercentage = discount;

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _engine.CalculateReservationPriceAsync(7, 8, In, Out, CancellationToken.None));

        Assert.Equal("discount_percentage must be 0-100", ex.Message);
        Assert.Empty(_audit.Entries);
    }

    [Fact]
    public async Task Calculate_CheckOutNotAfterCheckIn_ThrowsBeforeLookups()
    {
        await Assert.ThrowsAsync<ValidationException>(() => _engine.CalculateReservationPriceAsync(7, 8, In, In, CancellationToken.None));

        Assert.Empty(_audit.Entries);
    }
}

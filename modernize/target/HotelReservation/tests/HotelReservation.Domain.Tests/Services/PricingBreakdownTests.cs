using HotelReservation.Domain.Services;
using Xunit;

namespace HotelReservation.Domain.Tests.Services;

public sealed class PricingBreakdownTests
{
    [Fact]
    public void TaxRate_IsTenPercent()
    {
        Assert.Equal(0.10m, PricingBreakdown.TAX_RATE);
    }

    [Theory]
    [InlineData("1.005", "1.01")]
    [InlineData("1.004", "1.00")]
    [InlineData("2.675", "2.68")]
    [InlineData("-1.005", "-1.01")]
    [InlineData("0", "0.00")]
    [InlineData("100", "100.00")]
    [InlineData("10.999", "11.00")]
    public void Round2_RoundsMidpointAwayFromZero(string input, string expected)
    {
        var actual = PricingBreakdown.Round2(decimal.Parse(input, System.Globalization.CultureInfo.InvariantCulture));

        Assert.Equal(decimal.Parse(expected, System.Globalization.CultureInfo.InvariantCulture), actual);
    }
}

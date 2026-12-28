using HotelReservation.Application.Billing.Pdf;
using Xunit;

namespace HotelReservation.Application.Tests.Billing;

public sealed class InvoicePdfFormatterTests
{
    [Theory]
    [InlineData("0.10", "10%")]
    [InlineData("0.125", "12.5%")]
    [InlineData("0", "0%")]
    [InlineData("1", "100%")]
    [InlineData("0.12345", "12.35%")]
    public void Percent_Rate_FormatsAsPercentWithUpToTwoDecimals(string rate, string expected)
    {
        var previous = System.Globalization.CultureInfo.CurrentCulture;
        System.Globalization.CultureInfo.CurrentCulture = System.Globalization.CultureInfo.InvariantCulture;
        try
        {
            var value = decimal.Parse(rate, System.Globalization.CultureInfo.InvariantCulture);

            Assert.Equal(expected, InvoicePdfFormatter.Percent(value));
        }
        finally
        {
            System.Globalization.CultureInfo.CurrentCulture = previous;
        }
    }
}

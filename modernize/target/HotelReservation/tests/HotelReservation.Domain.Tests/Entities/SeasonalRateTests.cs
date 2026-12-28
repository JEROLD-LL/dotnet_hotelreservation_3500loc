using HotelReservation.Domain.Entities;
using Xunit;

namespace HotelReservation.Domain.Tests.Entities;

public sealed class SeasonalRateTests
{
    private static SeasonalRate Window() => new()
    {
        StartDate = new DateTime(2025, 7, 1),
        EndDate = new DateTime(2025, 7, 31),
    };

    [Theory]
    [InlineData("2025-07-01", true)]
    [InlineData("2025-07-15", true)]
    [InlineData("2025-07-31", true)]
    [InlineData("2025-06-30", false)]
    [InlineData("2025-08-01", false)]
    public void Covers_Night_InclusiveOfBothBounds(string night, bool expected)
    {
        Assert.Equal(expected, Window().Covers(DateTime.Parse(night)));
    }

    [Fact]
    public void Covers_NightWithTimeOnLastDay_IgnoresTime()
    {
        Assert.True(Window().Covers(new DateTime(2025, 7, 31, 23, 59, 0)));
    }

    [Theory]
    [InlineData("2025-06-01", "2025-07-01", true)]
    [InlineData("2025-07-31", "2025-08-10", true)]
    [InlineData("2025-07-10", "2025-07-12", true)]
    [InlineData("2025-06-01", "2025-08-31", true)]
    [InlineData("2025-06-01", "2025-06-30", false)]
    [InlineData("2025-08-01", "2025-08-31", false)]
    public void OverlapsWindow_AgainstOtherWindow_ReturnsExpected(string start, string end, bool expected)
    {
        Assert.Equal(expected, Window().OverlapsWindow(DateTime.Parse(start), DateTime.Parse(end)));
    }
}

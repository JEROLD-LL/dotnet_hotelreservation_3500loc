using HotelReservation.API.Authorization;
using Xunit;

namespace HotelReservation.API.Tests.Authorization;

public sealed class LoginGateUrlHelperTests
{
    [Theory]
    [InlineData(null, "/login", "/login")]
    [InlineData("", "/login", "/login")]
    [InlineData("/", "/forbidden", "/forbidden")]
    [InlineData("/hotel", "/login", "/hotel/login")]
    [InlineData("/hotel/", "/login", "/hotel/login")]
    [InlineData("/hotel///", "/forbidden", "/hotel/forbidden")]
    [InlineData("/a/b", "/login", "/a/b/login")]
    public void AppendContext_ReturnsExpectedPath(string? context, string path, string expected)
    {
        Assert.Equal(expected, LoginGateUrlHelper.AppendContext(context!, path));
    }
}

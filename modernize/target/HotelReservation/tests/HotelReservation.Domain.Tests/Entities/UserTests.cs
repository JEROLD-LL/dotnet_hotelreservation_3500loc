using HotelReservation.Domain.Entities;
using Xunit;

namespace HotelReservation.Domain.Tests.Entities;

public sealed class UserTests
{
    [Fact]
    public void IsActive_DefaultUser_ReturnsFalse()
    {
        Assert.False(new User().IsActive());
    }

    [Fact]
    public void IsActive_ActiveTrue_ReturnsTrue()
    {
        Assert.True(new User { Active = true }.IsActive());
    }

    [Fact]
    public void IsActive_ActiveToggledToFalse_ReturnsFalse()
    {
        var user = new User { Active = true };
        user.Active = false;

        Assert.False(user.IsActive());
    }
}

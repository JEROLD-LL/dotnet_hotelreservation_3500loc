using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Domain.Tests.Enums;

public sealed class UserRoleTests
{
    [Fact]
    public void UserRole_DefinesLegacyValuesInOrder()
    {
        Assert.Equal(new[] { "ADMIN", "MANAGER", "USER" }, Enum.GetNames<UserRole>());
        Assert.Equal(0, (int)UserRole.ADMIN);
        Assert.Equal(1, (int)UserRole.MANAGER);
        Assert.Equal(2, (int)UserRole.USER);
    }

    [Theory]
    [InlineData("ADMIN", UserRole.ADMIN)]
    [InlineData("MANAGER", UserRole.MANAGER)]
    [InlineData("USER", UserRole.USER)]
    public void Parse_ValidRoleCode_ReturnsRole(string code, UserRole expected)
    {
        Assert.Equal(expected, Enum.Parse<UserRole>(code));
    }

    [Fact]
    public void Parse_UnknownRoleCode_Throws()
    {
        Assert.Throws<ArgumentException>(() => Enum.Parse<UserRole>("GUEST"));
    }
}

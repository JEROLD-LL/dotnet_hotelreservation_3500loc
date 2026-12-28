using HotelReservation.Application.DTOs;
using Xunit;

namespace HotelReservation.Application.Tests.DTOs;

public sealed class UserDtoTests
{
    [Fact]
    public void Constructor_Values_ExposesValues()
    {
        var dto = new UserDto(7, "bob", "Bob B", "MANAGER", false);

        Assert.Equal(7, dto.UserId);
        Assert.Equal("bob", dto.Username);
        Assert.Equal("Bob B", dto.DisplayName);
        Assert.Equal("MANAGER", dto.UserRoleCode);
        Assert.False(dto.Active);
    }

    [Fact]
    public void With_ChangedActive_LeavesOriginalUnchanged()
    {
        var original = new UserDto(1, "u", "U", "USER", false);

        var changed = original with { Active = true };

        Assert.False(original.Active);
        Assert.True(changed.Active);
        Assert.NotEqual(original, changed);
    }

    [Fact]
    public void DoesNotExposePasswordHash()
    {
        Assert.DoesNotContain(typeof(UserDto).GetProperties(),
            p => p.Name.Contains("Password", StringComparison.OrdinalIgnoreCase));
    }
}

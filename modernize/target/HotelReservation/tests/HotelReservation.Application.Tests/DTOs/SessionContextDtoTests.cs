using HotelReservation.Application.DTOs;
using Xunit;

namespace HotelReservation.Application.Tests.DTOs;

public sealed class SessionContextDtoTests
{
    [Fact]
    public void Constructor_AllValues_ExposesValues()
    {
        var user = new UserDto(1, "alice", "Alice", "ADMIN", true);

        var dto = new SessionContextDto(user, "ok", "bad");

        Assert.Equal(user, dto.CurrentUser);
        Assert.Equal("ok", dto.Success);
        Assert.Equal("bad", dto.Error);
    }

    [Fact]
    public void Constructor_NullValues_AllowsAnonymousSession()
    {
        var dto = new SessionContextDto(null, null, null);

        Assert.Null(dto.CurrentUser);
        Assert.Null(dto.Success);
        Assert.Null(dto.Error);
    }

    [Fact]
    public void Equality_SameValues_AreEqual()
    {
        var a = new SessionContextDto(new UserDto(1, "u", "U", "USER", true), "s", null);
        var b = new SessionContextDto(new UserDto(1, "u", "U", "USER", true), "s", null);

        Assert.Equal(a, b);
    }
}

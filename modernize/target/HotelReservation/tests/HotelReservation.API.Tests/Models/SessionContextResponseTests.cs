using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;
using Xunit;

namespace HotelReservation.API.Tests.Models;

public sealed class SessionContextResponseTests
{
    [Fact]
    public void FromDto_NullDto_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => SessionContextResponse.FromDto(null!));
    }

    [Fact]
    public void FromDto_WithUser_MapsAllFields()
    {
        var dto = new SessionContextDto(new UserDto(5, "dave", "Dave D", "MANAGER", true), "saved", "oops");

        var response = SessionContextResponse.FromDto(dto);

        Assert.NotNull(response.CurrentUser);
        Assert.Equal(5, response.CurrentUser!.UserId);
        Assert.Equal("dave", response.CurrentUser.Username);
        Assert.Equal("Dave D", response.CurrentUser.DisplayName);
        Assert.Equal("MANAGER", response.CurrentUser.UserRoleCode);
        Assert.True(response.CurrentUser.Active);
        Assert.Equal("saved", response.Success);
        Assert.Equal("oops", response.Error);
    }

    [Fact]
    public void FromDto_NoUser_MapsNullCurrentUser()
    {
        var response = SessionContextResponse.FromDto(new SessionContextDto(null, null, null));

        Assert.Null(response.CurrentUser);
        Assert.Null(response.Success);
        Assert.Null(response.Error);
    }

    [Fact]
    public void CurrentUserResponse_DoesNotExposePasswordHash()
    {
        Assert.DoesNotContain(typeof(SessionContextResponse.CurrentUserResponse).GetProperties(),
            p => p.Name.Contains("Password", StringComparison.OrdinalIgnoreCase));
    }
}

using HotelReservation.Application.DTOs;
using Xunit;

namespace HotelReservation.Application.Tests.DTOs;

public sealed class AdminUserListDtoTests
{
    [Fact]
    public void Constructor_Values_ExposesItemsAndRoles()
    {
        var users = new List<UserDto> { new(1, "admin", "Admin", "ADMIN", true) };
        var roles = new[] { "ADMIN", "MANAGER", "USER" };

        var dto = new AdminUserListDto(users, roles);

        Assert.Same(users, dto.Items);
        Assert.Equal(roles, dto.Roles);
    }

    [Fact]
    public void Equality_SameCollectionInstances_AreEqual()
    {
        var users = new List<UserDto>();
        var roles = new List<string>();

        Assert.Equal(new AdminUserListDto(users, roles), new AdminUserListDto(users, roles));
    }

    [Fact]
    public void DoesNotExposePasswordHash()
    {
        Assert.DoesNotContain(typeof(AdminUserListDto).GetProperties(),
            p => p.Name.Contains("Password", StringComparison.OrdinalIgnoreCase));
    }
}

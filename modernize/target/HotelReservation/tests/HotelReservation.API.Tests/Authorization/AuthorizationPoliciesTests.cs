using HotelReservation.API.Authorization;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.API.Tests.Authorization;

public sealed class AuthorizationPoliciesTests
{
    [Fact]
    public void IsPublic_NullPath_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => AuthorizationPolicies.IsPublic(null!));
    }

    [Theory]
    [InlineData("/login")]
    [InlineData("/logout")]
    [InlineData("/error")]
    [InlineData("/css/site.css")]
    [InlineData("/css/")]
    [InlineData("/js/app.js")]
    [InlineData("/h2-console")]
    [InlineData("/h2-console/login.do")]
    public void IsPublic_PublicPaths_ReturnsTrue(string path)
    {
        Assert.True(AuthorizationPolicies.IsPublic(path));
    }

    [Theory]
    [InlineData("")]
    [InlineData("/")]
    [InlineData("/reservations")]
    [InlineData("/login/extra")]
    [InlineData("/Login")]
    [InlineData("/css")]
    [InlineData("/js")]
    [InlineData("/CSS/site.css")]
    [InlineData("/admin/rooms")]
    public void IsPublic_NonPublicPaths_ReturnsFalse(string path)
    {
        Assert.False(AuthorizationPolicies.IsPublic(path));
    }

    [Theory]
    [InlineData("/", UserRole.ADMIN)]
    [InlineData("/", UserRole.MANAGER)]
    [InlineData("/", UserRole.USER)]
    [InlineData("/logout", UserRole.ADMIN)]
    [InlineData("/logout", UserRole.MANAGER)]
    [InlineData("/logout", UserRole.USER)]
    [InlineData("/forbidden", UserRole.ADMIN)]
    [InlineData("/forbidden", UserRole.MANAGER)]
    [InlineData("/forbidden", UserRole.USER)]
    [InlineData("/help", UserRole.ADMIN)]
    [InlineData("/help", UserRole.MANAGER)]
    [InlineData("/help", UserRole.USER)]
    public void RoleAllows_CommonPaths_AllowedForEveryRole(string path, UserRole role)
    {
        Assert.True(AuthorizationPolicies.RoleAllows(path, role));
    }

    [Theory]
    [InlineData("/admin/rooms")]
    [InlineData("/admin/rooms/5")]
    [InlineData("/admin/users")]
    [InlineData("/admin/users/new")]
    public void RoleAllows_Admin_AllowedPaths(string path)
    {
        Assert.True(AuthorizationPolicies.RoleAllows(path, UserRole.ADMIN));
    }

    [Theory]
    [InlineData("/admin/room-types")]
    [InlineData("/admin/rate-plans")]
    [InlineData("/admin/seasonal-rates")]
    [InlineData("/availability")]
    [InlineData("/reservations")]
    [InlineData("/admin/guests")]
    [InlineData("/invoices")]
    [InlineData("/api/rooms")]
    [InlineData("/unknown")]
    public void RoleAllows_Admin_DeniedPaths(string path)
    {
        Assert.False(AuthorizationPolicies.RoleAllows(path, UserRole.ADMIN));
    }

    [Theory]
    [InlineData("/admin/room-types")]
    [InlineData("/admin/room-types/1")]
    [InlineData("/admin/rate-plans")]
    [InlineData("/admin/seasonal-rates")]
    public void RoleAllows_Manager_AllowedPaths(string path)
    {
        Assert.True(AuthorizationPolicies.RoleAllows(path, UserRole.MANAGER));
    }

    [Theory]
    [InlineData("/admin/rooms")]
    [InlineData("/admin/users")]
    [InlineData("/availability")]
    [InlineData("/reservations")]
    [InlineData("/admin/guests")]
    [InlineData("/invoices")]
    [InlineData("/api/rooms")]
    [InlineData("/unknown")]
    public void RoleAllows_Manager_DeniedPaths(string path)
    {
        Assert.False(AuthorizationPolicies.RoleAllows(path, UserRole.MANAGER));
    }

    [Theory]
    [InlineData("/availability")]
    [InlineData("/reservations")]
    [InlineData("/reservations/10")]
    [InlineData("/admin/guests")]
    [InlineData("/invoices")]
    [InlineData("/api/anything")]
    public void RoleAllows_User_AllowedPaths(string path)
    {
        Assert.True(AuthorizationPolicies.RoleAllows(path, UserRole.USER));
    }

    [Theory]
    [InlineData("/admin/rooms")]
    [InlineData("/admin/users")]
    [InlineData("/admin/room-types")]
    [InlineData("/admin/rate-plans")]
    [InlineData("/admin/seasonal-rates")]
    [InlineData("/api")]
    [InlineData("/unknown")]
    public void RoleAllows_User_DeniedPaths(string path)
    {
        Assert.False(AuthorizationPolicies.RoleAllows(path, UserRole.USER));
    }

    [Fact]
    public void RoleAllows_UndefinedRole_DeniesNonCommonPaths()
    {
        Assert.False(AuthorizationPolicies.RoleAllows("/reservations", (UserRole)99));
        Assert.True(AuthorizationPolicies.RoleAllows("/", (UserRole)99));
    }
}

using System.Security.Claims;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Infrastructure.Services.Identity;
using Microsoft.AspNetCore.Http;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Services.Identity;

public sealed class CurrentUserServiceTests
{
    private sealed class FakeAccessor : IHttpContextAccessor
    {
        public HttpContext? HttpContext { get; set; }
    }

    private static CurrentUserService CreateService(ClaimsPrincipal? principal, bool withContext = true)
    {
        var accessor = new FakeAccessor();
        if (withContext)
        {
            accessor.HttpContext = new DefaultHttpContext();
            if (principal is not null)
            {
                accessor.HttpContext.User = principal;
            }
        }

        return new CurrentUserService(accessor);
    }

    private static ClaimsPrincipal Authenticated(params Claim[] claims)
        => new(new ClaimsIdentity(claims, "TestAuth"));

    private static Claim[] FullClaims(string? active = "true") => new[]
    {
        new Claim(ClaimTypes.NameIdentifier, "42"),
        new Claim(ClaimTypes.Name, "alice"),
        new Claim(ClaimTypes.Role, "ADMIN"),
        new Claim("displayName", "Alice A"),
        new Claim("active", active ?? "true")
    };

    [Fact]
    public void Constructor_NullAccessor_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => new CurrentUserService(null!));
    }

    [Fact]
    public void GetCurrentUser_ImplementsInterface()
    {
        Assert.IsAssignableFrom<ICurrentUserService>(CreateService(null));
    }

    [Fact]
    public void GetCurrentUser_NoHttpContext_ReturnsNull()
    {
        Assert.Null(CreateService(null, withContext: false).GetCurrentUser());
    }

    [Fact]
    public void GetCurrentUser_AnonymousPrincipal_ReturnsNull()
    {
        Assert.Null(CreateService(new ClaimsPrincipal(new ClaimsIdentity())).GetCurrentUser());
    }

    [Fact]
    public void GetCurrentUser_AuthenticatedWithAllClaims_ReturnsMappedUser()
    {
        var service = CreateService(Authenticated(FullClaims()));

        var user = service.GetCurrentUser();

        Assert.NotNull(user);
        Assert.Equal(42, user!.UserId);
        Assert.Equal("alice", user.Username);
        Assert.Equal("Alice A", user.DisplayName);
        Assert.Equal("ADMIN", user.UserRoleCode);
        Assert.True(user.Active);
    }

    [Theory]
    [InlineData("false", false)]
    [InlineData("FALSE", false)]
    [InlineData("TRUE", true)]
    [InlineData("garbage", false)]
    [InlineData("", false)]
    public void GetCurrentUser_ActiveClaimValue_MapsToActiveFlag(string value, bool expected)
    {
        var user = CreateService(Authenticated(FullClaims(value))).GetCurrentUser();

        Assert.NotNull(user);
        Assert.Equal(expected, user!.Active);
    }

    [Fact]
    public void GetCurrentUser_MissingActiveClaim_DefaultsToInactive()
    {
        var claims = FullClaims().Where(c => c.Type != "active").ToArray();

        var user = CreateService(Authenticated(claims)).GetCurrentUser();

        Assert.NotNull(user);
        Assert.False(user!.Active);
    }

    [Fact]
    public void GetCurrentUser_MissingDisplayNameClaim_DefaultsToEmptyString()
    {
        var claims = FullClaims().Where(c => c.Type != "displayName").ToArray();

        var user = CreateService(Authenticated(claims)).GetCurrentUser();

        Assert.NotNull(user);
        Assert.Equal(string.Empty, user!.DisplayName);
    }

    [Theory]
    [InlineData(ClaimTypes.NameIdentifier)]
    [InlineData(ClaimTypes.Name)]
    [InlineData(ClaimTypes.Role)]
    public void GetCurrentUser_MissingRequiredClaim_ReturnsNull(string missingType)
    {
        var claims = FullClaims().Where(c => c.Type != missingType).ToArray();

        Assert.Null(CreateService(Authenticated(claims)).GetCurrentUser());
    }

    [Theory]
    [InlineData("abc")]
    [InlineData("")]
    [InlineData("1.5")]
    public void GetCurrentUser_NonNumericUserId_ReturnsNull(string id)
    {
        var claims = FullClaims().Select(c => c.Type == ClaimTypes.NameIdentifier ? new Claim(c.Type, id) : c).ToArray();

        Assert.Null(CreateService(Authenticated(claims)).GetCurrentUser());
    }

    [Theory]
    [InlineData(ClaimTypes.Name)]
    [InlineData(ClaimTypes.Role)]
    public void GetCurrentUser_EmptyRequiredStringClaim_ReturnsNull(string type)
    {
        var claims = FullClaims().Select(c => c.Type == type ? new Claim(c.Type, "") : c).ToArray();

        Assert.Null(CreateService(Authenticated(claims)).GetCurrentUser());
    }
}

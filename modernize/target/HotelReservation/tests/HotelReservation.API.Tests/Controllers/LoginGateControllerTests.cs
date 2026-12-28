using System.Security.Claims;
using HotelReservation.API.Controllers;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Configuration;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class LoginGateControllerTests
{
    private static IConfiguration BuildConfig(string? authEnabled)
    {
        var values = new Dictionary<string, string?>();
        if (authEnabled is not null)
        {
            values["Hotel:Auth:Enabled"] = authEnabled;
        }

        return new ConfigurationBuilder().AddInMemoryCollection(values).Build();
    }

    private static LoginGateController CreateController(
        string? authEnabled = null,
        string? role = null,
        bool authenticated = true,
        string pathBase = "")
    {
        var controller = new LoginGateController(BuildConfig(authEnabled));
        var httpContext = new DefaultHttpContext();
        httpContext.Request.PathBase = new PathString(pathBase);

        var identity = authenticated
            ? new ClaimsIdentity(
                role is null ? Array.Empty<Claim>() : new[] { new Claim(ClaimTypes.Role, role) },
                "TestAuth")
            : new ClaimsIdentity();
        httpContext.User = new ClaimsPrincipal(identity);

        controller.ControllerContext = new ControllerContext { HttpContext = httpContext };
        return controller;
    }

    private static string RedirectUrl(IActionResult result)
    {
        var redirect = Assert.IsType<RedirectResult>(result);
        return redirect.Url;
    }

    [Fact]
    public void Constructor_NullConfiguration_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => new LoginGateController(null!));
    }

    [Theory]
    [InlineData("false")]
    [InlineData("FALSE")]
    [InlineData("False")]
    public void CheckLoginGate_AuthDisabled_ReturnsOkEvenForAnonymous(string setting)
    {
        var controller = CreateController(authEnabled: setting, authenticated: false);

        var result = controller.CheckLoginGate("reservations");

        Assert.IsType<OkResult>(result);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("true")]
    [InlineData("")]
    [InlineData("anything")]
    public void CheckLoginGate_AuthSettingNotFalse_GateRemainsEnabled(string? setting)
    {
        var controller = CreateController(authEnabled: setting, authenticated: false);

        var result = controller.CheckLoginGate("reservations");

        Assert.Equal("/login", RedirectUrl(result));
    }

    [Theory]
    [InlineData("login")]
    [InlineData("logout")]
    [InlineData("error")]
    [InlineData("css/site.css")]
    [InlineData("h2-console")]
    public void CheckLoginGate_PublicPath_ReturnsOkWithoutAuthentication(string path)
    {
        var controller = CreateController(authenticated: false);

        var result = controller.CheckLoginGate(path);

        Assert.IsType<OkResult>(result);
    }

    [Fact]
    public void CheckLoginGate_PublicPathWithPathParameter_StripsParameterAndReturnsOk()
    {
        var controller = CreateController(authenticated: false);

        var result = controller.CheckLoginGate("login;jsessionid=ABC");

        Assert.IsType<OkResult>(result);
    }

    [Fact]
    public void CheckLoginGate_Anonymous_RedirectsToLogin()
    {
        var controller = CreateController(authenticated: false);

        var result = controller.CheckLoginGate("reservations");

        Assert.Equal("/login", RedirectUrl(result));
    }

    [Fact]
    public void CheckLoginGate_AuthenticatedWithoutRoleClaim_RedirectsToLogin()
    {
        var controller = CreateController(role: null, authenticated: true);

        var result = controller.CheckLoginGate("reservations");

        Assert.Equal("/login", RedirectUrl(result));
    }

    [Fact]
    public void CheckLoginGate_AuthenticatedWithEmptyRole_RedirectsToLogin()
    {
        var controller = CreateController(role: "", authenticated: true);

        var result = controller.CheckLoginGate("reservations");

        Assert.Equal("/login", RedirectUrl(result));
    }

    [Fact]
    public void CheckLoginGate_RoleNotAllowed_RedirectsToForbidden()
    {
        var controller = CreateController(role: "USER");

        var result = controller.CheckLoginGate("admin/rooms");

        Assert.Equal("/forbidden", RedirectUrl(result));
    }

    [Theory]
    [InlineData("ADMIN", "admin/rooms")]
    [InlineData("MANAGER", "admin/room-types")]
    [InlineData("USER", "reservations")]
    [InlineData("USER", "api/rooms")]
    [InlineData("USER", "help")]
    public void CheckLoginGate_RoleAllowed_ReturnsOk(string role, string path)
    {
        var controller = CreateController(role: role);

        var result = controller.CheckLoginGate(path);

        Assert.IsType<OkResult>(result);
    }

    [Fact]
    public void CheckLoginGate_UnknownRoleCode_ThrowsArgumentException()
    {
        var controller = CreateController(role: "SUPERUSER");

        Assert.Throws<ArgumentException>(() => controller.CheckLoginGate("reservations"));
    }

    [Fact]
    public void CheckLoginGate_PathBaseContext_PrefixesLoginRedirect()
    {
        var controller = CreateController(authenticated: false, pathBase: "/hotel");

        var result = controller.CheckLoginGate("reservations");

        Assert.Equal("/hotel/login", RedirectUrl(result));
    }

    [Fact]
    public void CheckLoginGate_PathBaseContext_PrefixesForbiddenRedirect()
    {
        var controller = CreateController(role: "MANAGER", pathBase: "/hotel");

        var result = controller.CheckLoginGate("reservations");

        Assert.Equal("/hotel/forbidden", RedirectUrl(result));
    }

    [Fact]
    public void CheckLoginGate_PathBaseContext_StripsContextBeforePolicyCheck()
    {
        var controller = CreateController(role: "USER", pathBase: "/hotel");

        var result = controller.CheckLoginGate("reservations");

        Assert.IsType<OkResult>(result);
    }

    [Fact]
    public void CheckLoginGate_PathBaseContext_PublicPathReturnsOk()
    {
        var controller = CreateController(authenticated: false, pathBase: "/hotel");

        var result = controller.CheckLoginGate("login");

        Assert.IsType<OkResult>(result);
    }
}

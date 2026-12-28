using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.API.Models.ViewModels;
using HotelReservation.Application.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.Routing;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class AuthControllerTests
{
    [Fact]
    public void LoginForm_Always_ReturnsHtmlContentResultWithStatusUnset()
    {
        var controller = new AuthController(new FakeAuthService());

        var result = controller.LoginForm();

        var content = Assert.IsType<ContentResult>(result);
        Assert.Equal("text/html; charset=utf-8", content.ContentType);
        Assert.Null(content.StatusCode);
    }

    [Fact]
    public void LoginForm_Always_RendersSignInPageWithoutErrorBlock()
    {
        var controller = new AuthController(new FakeAuthService());

        var content = Assert.IsType<ContentResult>(controller.LoginForm());

        Assert.Equal(new LoginPageViewModel(ErrorMessage: null).ToHtml(), content.Content);
        Assert.Contains("<form method=\"post\" action=\"/login\">", content.Content);
        Assert.DoesNotContain("flash err", content.Content);
    }

    [Fact]
    public void LoginForm_Metadata_IsAnonymousGetAtLegacyLoginRoute()
    {
        MethodInfo method = typeof(AuthController).GetMethod(nameof(AuthController.LoginForm))!;

        var httpGet = Assert.Single(method.GetCustomAttributes<HttpGetAttribute>());
        Assert.Equal("/login", httpGet.Template);
        Assert.NotNull(method.GetCustomAttribute<AllowAnonymousAttribute>());
        Assert.Contains("text/html", method.GetCustomAttribute<ProducesAttribute>()!.ContentTypes);
    }

    [Fact]
    public void Constructor_NullAuthService_ThrowsArgumentNullException()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new AuthController(null!));

        Assert.Equal("authService", ex.ParamName);
    }

    [Fact]
    public void Logout_Always_CallsAuthServiceLogoutExactlyOnce()
    {
        var service = new FakeAuthService();
        var controller = new AuthController(service);

        controller.Logout();

        Assert.Equal(1, service.LogoutCallCount);
    }

    [Fact]
    public void Logout_Always_RedirectsToLoginPage()
    {
        var controller = new AuthController(new FakeAuthService());

        var result = controller.Logout();

        var redirect = Assert.IsType<RedirectResult>(result);
        Assert.Equal("/login", redirect.Url);
        Assert.False(redirect.Permanent);
        Assert.False(redirect.PreserveMethod);
    }

    [Fact]
    public void Logout_CalledTwice_InvokesServiceEachTimeAndIsIdempotentForAnonymousCaller()
    {
        var service = new FakeAuthService();
        var controller = new AuthController(service);

        var first = Assert.IsType<RedirectResult>(controller.Logout());
        var second = Assert.IsType<RedirectResult>(controller.Logout());

        Assert.Equal(2, service.LogoutCallCount);
        Assert.Equal(first.Url, second.Url);
    }

    [Fact]
    public void Logout_ServiceThrows_PropagatesException()
    {
        var controller = new AuthController(new ThrowingAuthService());

        Assert.Throws<InvalidOperationException>(() => controller.Logout());
    }

    [Fact]
    public void Logout_Metadata_IsAnonymousPostAtLegacyLogoutRoute()
    {
        MethodInfo method = typeof(AuthController).GetMethod(nameof(AuthController.Logout))!;

        var httpPost = Assert.Single(method.GetCustomAttributes<HttpPostAttribute>());
        Assert.Equal("/logout", httpPost.Template);
        Assert.NotNull(method.GetCustomAttribute<AllowAnonymousAttribute>());
        Assert.Empty(method.GetCustomAttributes<HttpGetAttribute>());
        Assert.Empty(method.GetCustomAttributes<AuthorizeAttribute>());
    }

    [Fact]
    public void Logout_Metadata_DeclaresFoundAndServerErrorResponses()
    {
        MethodInfo method = typeof(AuthController).GetMethod(nameof(AuthController.Logout))!;

        var statusCodes = method.GetCustomAttributes<ProducesResponseTypeAttribute>().Select(a => a.StatusCode).ToArray();

        Assert.Contains(302, statusCodes);
        Assert.Contains(500, statusCodes);
    }

    [Fact]
    public void Logout_Signature_TakesNoParametersAndReturnsActionResult()
    {
        MethodInfo method = typeof(AuthController).GetMethod(nameof(AuthController.Logout))!;

        Assert.Empty(method.GetParameters());
        Assert.Equal(typeof(IActionResult), method.ReturnType);
    }

    private sealed class ThrowingAuthService : IAuthService
    {
        public void Logout() => throw new InvalidOperationException("boom");
    }

    private sealed class FakeAuthService : IAuthService
    {
        public int LogoutCallCount { get; private set; }

        public void Logout() => LogoutCallCount++;
    }
}

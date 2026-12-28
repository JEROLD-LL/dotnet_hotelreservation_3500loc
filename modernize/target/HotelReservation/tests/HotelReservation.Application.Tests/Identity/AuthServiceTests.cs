using HotelReservation.Application.Identity;
using Xunit;

namespace HotelReservation.Application.Tests.Identity;

public sealed class AuthServiceTests
{
    [Fact]
    public void Logout_Always_CompletesWithoutThrowing()
    {
        IAuthService service = new AuthService();

        var exception = Record.Exception(() => service.Logout());

        Assert.Null(exception);
    }

    [Fact]
    public void Logout_CalledRepeatedly_IsIdempotent()
    {
        var service = new AuthService();

        var exception = Record.Exception(() =>
        {
            service.Logout();
            service.Logout();
            service.Logout();
        });

        Assert.Null(exception);
    }

    [Fact]
    public void AuthService_ImplementsIAuthService()
    {
        Assert.IsAssignableFrom<IAuthService>(new AuthService());
        Assert.True(typeof(AuthService).IsSealed);
    }

    [Fact]
    public void IAuthService_Contract_ExposesOnlyParameterlessVoidLogout()
    {
        var methods = typeof(IAuthService).GetMethods();

        var logout = Assert.Single(methods);
        Assert.Equal(nameof(IAuthService.Logout), logout.Name);
        Assert.Equal(typeof(void), logout.ReturnType);
        Assert.Empty(logout.GetParameters());
    }
}

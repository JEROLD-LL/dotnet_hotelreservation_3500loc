using HotelReservation.API.Controllers;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class SessionControllerTests
{
    private sealed class FakeSessionContextService : ISessionContextService
    {
        private readonly SessionContextDto? _dto;
        private readonly Exception? _exception;

        public FakeSessionContextService(SessionContextDto? dto, Exception? exception = null)
        {
            _dto = dto;
            _exception = exception;
        }

        public SessionContextDto GetSessionContext()
        {
            if (_exception is not null)
            {
                throw _exception;
            }

            return _dto!;
        }
    }

    [Fact]
    public void Constructor_NullService_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => new SessionController(null!));
    }

    [Fact]
    public void GetCurrentUser_UserLoggedIn_ReturnsOkWithMappedUser()
    {
        var dto = new SessionContextDto(new UserDto(9, "erin", "Erin E", "USER", true), "done", null);
        var controller = new SessionController(new FakeSessionContextService(dto));

        var result = controller.GetCurrentUser();

        var ok = Assert.IsType<OkObjectResult>(result.Result);
        var body = Assert.IsType<SessionContextResponse>(ok.Value);
        Assert.Equal(9, body.CurrentUser!.UserId);
        Assert.Equal("erin", body.CurrentUser.Username);
        Assert.Equal("done", body.Success);
        Assert.Null(body.Error);
    }

    [Fact]
    public void GetCurrentUser_NoUser_ReturnsOkWithNullCurrentUser()
    {
        var controller = new SessionController(new FakeSessionContextService(new SessionContextDto(null, null, null)));

        var result = controller.GetCurrentUser();

        var ok = Assert.IsType<OkObjectResult>(result.Result);
        var body = Assert.IsType<SessionContextResponse>(ok.Value);
        Assert.Null(body.CurrentUser);
    }

    [Fact]
    public void GetCurrentUser_ServiceThrows_PropagatesException()
    {
        var controller = new SessionController(new FakeSessionContextService(null, new InvalidOperationException("fail")));

        Assert.Throws<InvalidOperationException>(() => controller.GetCurrentUser());
    }

    [Fact]
    public void GetCurrentUser_HasAllowAnonymousAndRouteMetadata()
    {
        var method = typeof(SessionController).GetMethod(nameof(SessionController.GetCurrentUser))!;

        Assert.NotNull(Attribute.GetCustomAttribute(method, typeof(AllowAnonymousAttribute)));
        var get = (HttpGetAttribute)Attribute.GetCustomAttribute(method, typeof(HttpGetAttribute))!;
        Assert.Equal("current-user", get.Template);
        var route = (RouteAttribute)Attribute.GetCustomAttribute(typeof(SessionController), typeof(RouteAttribute))!;
        Assert.Equal("session", route.Template);
    }
}

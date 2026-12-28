using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.API.Models.Requests;
using HotelReservation.API.Models.Responses;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class UsersControllerTests
{
    private readonly FakeUserAdminService _service = new();

    private UsersController Create(IDictionary<string, string>? form = null) =>
        ControllerTestSupport.Attach(new UsersController(_service, NullLogger<UsersController>.Instance), form: form ?? new Dictionary<string, string>());

    [Fact]
    public void Constructor_NullDependencies_Throw()
    {
        Assert.Throws<ArgumentNullException>(() => new UsersController(null!, NullLogger<UsersController>.Instance));
        Assert.Throws<ArgumentNullException>(() => new UsersController(_service, null!));
    }

    [Fact]
    public async Task SaveUser_Valid_RedirectsToUsersWithSuccessAndPassesCommand()
    {
        var controller = Create(new Dictionary<string, string> { ["user_id"] = "3" });

        var result = await controller.SaveUser(
            new SaveUserRequest { Username = "alice", DisplayName = "Alice", UserRole = "MANAGER", Active = "on", Password = "pw" },
            CancellationToken.None);

        Assert.Equal("/admin/users", Assert.IsType<RedirectResult>(result).Url);
        Assert.Equal("User saved", controller.TempData["success"]);
        Assert.Equal(new Application.Identity.SaveUserCommand(3, "alice", "Alice", "MANAGER", true, "pw"), _service.LastCommand);
    }

    [Fact]
    public async Task SaveUser_ActiveCheckboxAbsent_PassesActiveFalse()
    {
        await Create().SaveUser(new SaveUserRequest { Username = "a", DisplayName = "A", UserRole = "USER", Password = "pw" }, CancellationToken.None);

        Assert.False(_service.LastCommand!.Active);
        Assert.Null(_service.LastCommand.UserId);
    }

    [Theory]
    [InlineData(typeof(ValidationException))]
    [InlineData(typeof(InvalidStateException))]
    public async Task SaveUser_BusinessError_Returns400(Type exceptionType)
    {
        _service.Save = _ => throw (Exception)Activator.CreateInstance(exceptionType, "password is required for a new User")!;

        var result = await Create().SaveUser(new SaveUserRequest(), CancellationToken.None);

        var error = Assert.IsType<SaveUserErrorResponse>(Assert.IsType<BadRequestObjectResult>(result).Value);
        Assert.Equal(400, error.Status);
        Assert.Equal("password is required for a new User", error.Message);
    }

    [Fact]
    public async Task SaveUser_UnexpectedFailure_Returns500GenericMessage()
    {
        _service.Save = _ => throw new ArgumentException("user_role is required");

        var result = await Create().SaveUser(new SaveUserRequest(), CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        Assert.Equal("An unexpected error occurred while saving the user", ((SaveUserErrorResponse)obj.Value!).Message);
    }

    [Fact]
    public void Metadata_SaveUser_RequiresAdminRole()
    {
        Assert.Equal("ADMIN", typeof(UsersController).GetMethod(nameof(UsersController.SaveUser))!.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
    }

    [Fact]
    public async Task ListUsers_ReturnsOkWithMappedUsersAndRoles()
    {
        _service.ListUsers = _ => Task.FromResult(new AdminUserListDto(
            new[] { new UserDto(1, "admin", "System Administrator", "ADMIN", true), new UserDto(2, "bob", "Bob", "USER", false) },
            new[] { "ADMIN", "MANAGER", "USER" }));

        var result = await Create().ListUsers(CancellationToken.None);

        var body = Assert.IsType<AdminUserListResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Equal(
            new[]
            {
                new AdminUserResponse(1, "admin", "System Administrator", "ADMIN", true),
                new AdminUserResponse(2, "bob", "Bob", "USER", false)
            },
            body.Items);
        Assert.Equal(new[] { "ADMIN", "MANAGER", "USER" }, body.Roles);
    }

    [Fact]
    public async Task ListUsers_NoUsers_ReturnsOkWithEmptyItems()
    {
        var result = await Create().ListUsers(CancellationToken.None);

        var body = Assert.IsType<AdminUserListResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Empty(body.Items);
    }

    [Fact]
    public async Task ListUsers_PassesCancellationTokenToService()
    {
        using var cts = new CancellationTokenSource();
        CancellationToken received = default;
        _service.ListUsers = token =>
        {
            received = token;
            return Task.FromResult(new AdminUserListDto(Array.Empty<UserDto>(), Array.Empty<string>()));
        };

        await Create().ListUsers(cts.Token);

        Assert.Equal(cts.Token, received);
    }

    [Fact]
    public async Task ListUsers_ServiceThrows_Returns500GenericMessageWithoutLeakingDetails()
    {
        _service.ListUsers = _ => throw new InvalidOperationException("connection string secret");

        var result = await Create().ListUsers(CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        var error = Assert.IsType<AdminUserListErrorResponse>(obj.Value);
        Assert.Equal("An unexpected error occurred while retrieving staff users.", error.Message);
        Assert.DoesNotContain("secret", error.Message);
    }

    [Fact]
    public void Metadata_ListUsers_IsHttpGetOnRouteAndRequiresAdminRole()
    {
        var method = typeof(UsersController).GetMethod(nameof(UsersController.ListUsers))!;

        Assert.Equal("ADMIN", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Equal("api/admin/users", typeof(UsersController).GetCustomAttribute<RouteAttribute>()!.Template);
    }
}

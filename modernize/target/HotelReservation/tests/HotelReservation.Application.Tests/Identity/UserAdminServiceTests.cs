using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Identity;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.Identity;

public sealed class UserAdminServiceTests
{
    private sealed class StubHasher : IPasswordHasher
    {
        public string HashPassword(string password) => "hash(" + password + ")";
    }

    private sealed class StubUserReadRepository : IUserReadRepository
    {
        public IReadOnlyList<UserDto> Users { get; set; } = Array.Empty<UserDto>();

        public Task<IReadOnlyList<UserDto>> FindAllAsync(CancellationToken cancellationToken) => Task.FromResult(Users);
    }

    private readonly FakeUserRepository _users = new();
    private readonly StubUserReadRepository _userReader = new();
    private readonly UserAdminService _service;

    public UserAdminServiceTests()
    {
        _service = new UserAdminService(_users, new StubHasher(), _userReader);
    }

    private static SaveUserCommand NewUser(string? password = "secret", string? role = "USER", string? username = " alice ", string? display = " Alice ") =>
        new(null, username, display, role, true, password);

    [Fact]
    public void Constructor_NullDependency_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new UserAdminService(null!, new StubHasher(), _userReader));
        Assert.Throws<ArgumentNullException>(() => new UserAdminService(_users, null!, _userReader));
        Assert.Throws<ArgumentNullException>(() => new UserAdminService(_users, new StubHasher(), null!));
    }

    [Fact]
    public async Task SaveUser_NewUser_TrimsNamesHashesPasswordAndSaves()
    {
        await _service.SaveUserAsync(NewUser(), CancellationToken.None);

        var saved = _users.Saved!;
        Assert.Equal("alice", saved.Username);
        Assert.Equal("Alice", saved.DisplayName);
        Assert.Equal(UserRole.USER, saved.UserRole);
        Assert.True(saved.Active);
        Assert.Equal("hash(secret)", saved.PasswordHash);
    }

    [Fact]
    public async Task SaveUser_NewUserWithoutPassword_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.SaveUserAsync(NewUser(password: "   "), CancellationToken.None));

        Assert.Equal("password is required for a new User", ex.Message);
        Assert.Null(_users.Saved);
    }

    [Fact]
    public async Task SaveUser_ExistingUserBlankPassword_KeepsExistingHash()
    {
        _users.Store[5] = new User { UserId = 5, Username = "bob", PasswordHash = "oldhash", UserRole = UserRole.USER };

        await _service.SaveUserAsync(new SaveUserCommand(5, "bob", "Bob", "MANAGER", false, null), CancellationToken.None);

        var saved = _users.Saved!;
        Assert.Equal("oldhash", saved.PasswordHash);
        Assert.Equal(UserRole.MANAGER, saved.UserRole);
        Assert.False(saved.Active);
    }

    [Fact]
    public async Task SaveUser_ExistingUserWithPassword_ReplacesHash()
    {
        _users.Store[5] = new User { UserId = 5, PasswordHash = "oldhash" };

        await _service.SaveUserAsync(new SaveUserCommand(5, "bob", "Bob", "ADMIN", true, "newpw"), CancellationToken.None);

        Assert.Equal("hash(newpw)", _users.Saved!.PasswordHash);
    }

    [Fact]
    public async Task SaveUser_UnknownUserId_TreatedAsNewUser()
    {
        await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveUserAsync(new SaveUserCommand(999, "x", "X", "USER", true, null), CancellationToken.None));
    }

    [Fact]
    public async Task SaveUser_MissingUsername_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.SaveUserAsync(NewUser(username: null), CancellationToken.None));

        Assert.Equal("username is required", ex.Message);
    }

    [Fact]
    public async Task SaveUser_MissingDisplayName_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.SaveUserAsync(NewUser(display: null), CancellationToken.None));

        Assert.Equal("display_name is required", ex.Message);
    }

    [Fact]
    public async Task SaveUser_MissingRole_ThrowsRoleRequired()
    {
        var ex = await Assert.ThrowsAsync<ArgumentException>(() => _service.SaveUserAsync(NewUser(role: null), CancellationToken.None));

        Assert.Equal("user_role is required", ex.Message);
    }

    [Fact]
    public async Task SaveUser_UnknownRole_ThrowsArgumentException()
    {
        await Assert.ThrowsAsync<ArgumentException>(() => _service.SaveUserAsync(NewUser(role: "SUPERUSER"), CancellationToken.None));
    }

    [Fact]
    public async Task ListUsers_ReturnsUsersFromReaderAndAllRoleNames()
    {
        var user = new UserDto(1, "admin", "System Administrator", "ADMIN", true);
        _userReader.Users = new List<UserDto> { user };

        var result = await _service.ListUsersAsync(CancellationToken.None);

        Assert.Equal(new[] { user }, result.Items);
        Assert.Equal(new[] { "ADMIN", "MANAGER", "USER" }, result.Roles);
    }

    [Fact]
    public async Task SaveUser_NullCommand_Throws()
    {
        await Assert.ThrowsAsync<ArgumentNullException>(() => _service.SaveUserAsync(null!, CancellationToken.None));
    }
}

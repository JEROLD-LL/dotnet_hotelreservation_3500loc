using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Identity;
using Xunit;

namespace HotelReservation.Application.Tests.Identity;

public sealed class SessionContextServiceTests
{
    private sealed class FakeCurrentUserService : ICurrentUserService
    {
        private readonly UserDto? _user;
        private readonly Exception? _exception;
        public int Calls { get; private set; }

        public FakeCurrentUserService(UserDto? user, Exception? exception = null)
        {
            _user = user;
            _exception = exception;
        }

        public UserDto? GetCurrentUser()
        {
            Calls++;
            if (_exception is not null)
            {
                throw _exception;
            }

            return _user;
        }
    }

    [Fact]
    public void Constructor_NullCurrentUserService_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => new SessionContextService(null!));
    }

    [Fact]
    public void GetSessionContext_UserPresent_ReturnsUserWithoutFlashMessages()
    {
        var user = new UserDto(3, "carol", "Carol", "USER", true);
        var fake = new FakeCurrentUserService(user);
        ISessionContextService service = new SessionContextService(fake);

        var result = service.GetSessionContext();

        Assert.Equal(user, result.CurrentUser);
        Assert.Null(result.Success);
        Assert.Null(result.Error);
        Assert.Equal(1, fake.Calls);
    }

    [Fact]
    public void GetSessionContext_NoUser_ReturnsNullCurrentUser()
    {
        var service = new SessionContextService(new FakeCurrentUserService(null));

        var result = service.GetSessionContext();

        Assert.NotNull(result);
        Assert.Null(result.CurrentUser);
        Assert.Null(result.Success);
        Assert.Null(result.Error);
    }

    [Fact]
    public void GetSessionContext_CurrentUserServiceThrows_PropagatesException()
    {
        var service = new SessionContextService(new FakeCurrentUserService(null, new InvalidOperationException("boom")));

        var ex = Assert.Throws<InvalidOperationException>(() => service.GetSessionContext());
        Assert.Equal("boom", ex.Message);
    }
}

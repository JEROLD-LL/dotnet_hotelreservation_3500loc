using HotelReservation.Application.Exceptions;
using Xunit;

namespace HotelReservation.Application.Tests.Common;

public sealed class ExceptionTests
{
    [Fact]
    public void ValidationException_WithMessage_ExposesMessage()
    {
        var ex = new ValidationException("bad input");

        Assert.Equal("bad input", ex.Message);
        Assert.IsAssignableFrom<Exception>(ex);
    }

    [Fact]
    public void InvalidStateException_WithMessage_ExposesMessage()
    {
        var ex = new InvalidStateException("wrong state");

        Assert.Equal("wrong state", ex.Message);
        Assert.IsAssignableFrom<Exception>(ex);
    }

    [Fact]
    public void ValidationAndInvalidState_AreDistinctTypes()
    {
        Assert.False(typeof(ValidationException).IsAssignableFrom(typeof(InvalidStateException)));
        Assert.False(typeof(InvalidStateException).IsAssignableFrom(typeof(ValidationException)));
    }
}

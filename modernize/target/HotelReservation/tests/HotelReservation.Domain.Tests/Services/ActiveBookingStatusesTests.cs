using HotelReservation.Domain.Enums;
using HotelReservation.Domain.Services;
using Xunit;

namespace HotelReservation.Domain.Tests.Services;

public sealed class ActiveBookingStatusesTests
{
    [Fact]
    public void ActiveStatuses_Always_ReturnsPendingConfirmedCheckedInInOrder()
    {
        var result = ActiveBookingStatuses.ActiveStatuses();

        Assert.Equal(new[] { BookingStatus.PENDING, BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN }, result);
    }

    [Fact]
    public void ActiveStatuses_Always_ExcludesCheckedOutAndCancelled()
    {
        var result = ActiveBookingStatuses.ActiveStatuses();

        Assert.DoesNotContain(BookingStatus.CHECKED_OUT, result);
        Assert.DoesNotContain(BookingStatus.CANCELLED, result);
    }

    [Fact]
    public void ActiveStatuses_CalledTwice_ReturnsIndependentLists()
    {
        var first = ActiveBookingStatuses.ActiveStatuses();
        first.Clear();

        Assert.Equal(3, ActiveBookingStatuses.ActiveStatuses().Count);
    }
}

using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.Reservations;

public sealed class ReservationStateMachineTests
{
    [Theory]
    [InlineData(BookingStatus.PENDING, true)]
    [InlineData(BookingStatus.CONFIRMED, true)]
    [InlineData(BookingStatus.CHECKED_IN, true)]
    [InlineData(BookingStatus.CHECKED_OUT, false)]
    [InlineData(BookingStatus.CANCELLED, false)]
    public void IsActiveOverlapStatus_ByStatus_ReturnsExpected(BookingStatus status, bool expected)
    {
        Assert.Equal(expected, ReservationStateMachine.IsActiveOverlapStatus(status));
    }

    [Fact]
    public void Confirm_Pending_ReturnsConfirmed()
    {
        Assert.Equal(BookingStatus.CONFIRMED, ReservationStateMachine.Confirm(BookingStatus.PENDING));
    }

    [Theory]
    [InlineData(BookingStatus.CONFIRMED)]
    [InlineData(BookingStatus.CHECKED_IN)]
    [InlineData(BookingStatus.CHECKED_OUT)]
    [InlineData(BookingStatus.CANCELLED)]
    public void Confirm_NotPending_ThrowsInvalidState(BookingStatus status)
    {
        var ex = Assert.Throws<InvalidStateException>(() => ReservationStateMachine.Confirm(status));
        Assert.Equal("confirmReservation requires booking_status PENDING, found " + status, ex.Message);
    }

    [Theory]
    [InlineData(BookingStatus.PENDING)]
    [InlineData(BookingStatus.CONFIRMED)]
    public void Cancel_PendingOrConfirmed_ReturnsCancelled(BookingStatus status)
    {
        Assert.Equal(BookingStatus.CANCELLED, ReservationStateMachine.Cancel(status));
    }

    [Theory]
    [InlineData(BookingStatus.CHECKED_IN)]
    [InlineData(BookingStatus.CHECKED_OUT)]
    [InlineData(BookingStatus.CANCELLED)]
    public void Cancel_OtherStatus_ThrowsInvalidState(BookingStatus status)
    {
        var ex = Assert.Throws<InvalidStateException>(() => ReservationStateMachine.Cancel(status));
        Assert.Equal("cancelReservation requires PENDING or CONFIRMED, found " + status, ex.Message);
    }

    [Fact]
    public void CheckIn_Confirmed_ReturnsCheckedIn()
    {
        Assert.Equal(BookingStatus.CHECKED_IN, ReservationStateMachine.CheckIn(BookingStatus.CONFIRMED));
    }

    [Theory]
    [InlineData(BookingStatus.PENDING)]
    [InlineData(BookingStatus.CHECKED_IN)]
    [InlineData(BookingStatus.CHECKED_OUT)]
    [InlineData(BookingStatus.CANCELLED)]
    public void CheckIn_NotConfirmed_ThrowsInvalidState(BookingStatus status)
    {
        Assert.Throws<InvalidStateException>(() => ReservationStateMachine.CheckIn(status));
    }

    [Fact]
    public void CheckOut_CheckedIn_ReturnsCheckedOut()
    {
        Assert.Equal(BookingStatus.CHECKED_OUT, ReservationStateMachine.CheckOut(BookingStatus.CHECKED_IN));
    }

    [Theory]
    [InlineData(BookingStatus.PENDING)]
    [InlineData(BookingStatus.CONFIRMED)]
    [InlineData(BookingStatus.CHECKED_OUT)]
    [InlineData(BookingStatus.CANCELLED)]
    public void CheckOut_NotCheckedIn_ThrowsInvalidState(BookingStatus status)
    {
        Assert.Throws<InvalidStateException>(() => ReservationStateMachine.CheckOut(status));
    }
}

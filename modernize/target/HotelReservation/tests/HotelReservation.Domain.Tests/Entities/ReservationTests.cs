using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Domain.Tests.Entities;

public sealed class ReservationTests
{
    [Theory]
    [InlineData("PENDING", true)]
    [InlineData("CONFIRMED", true)]
    [InlineData("CHECKED_IN", true)]
    [InlineData("CHECKED_OUT", false)]
    [InlineData("CANCELLED", false)]
    public void IsActiveForOverlap_ByStatusCode_ReturnsExpected(string code, bool expected)
    {
        var reservation = new Reservation { BookingStatusCode = code };

        Assert.Equal(expected, reservation.IsActiveForOverlap());
    }

    [Fact]
    public void BookingStatus_ValidCode_ParsesFromCode()
    {
        var reservation = new Reservation { BookingStatusCode = "CHECKED_IN" };

        Assert.Equal(BookingStatus.CHECKED_IN, reservation.BookingStatus);
    }

    [Fact]
    public void BookingStatus_EmptyCode_Throws()
    {
        var reservation = new Reservation();

        Assert.Throws<ArgumentException>(() => reservation.BookingStatus);
    }

    [Theory]
    [InlineData("2025-06-12", "2025-06-14", true)]
    [InlineData("2025-06-01", "2025-06-30", true)]
    [InlineData("2025-06-08", "2025-06-11", true)]
    [InlineData("2025-06-14", "2025-06-20", true)]
    [InlineData("2025-06-05", "2025-06-10", false)]
    [InlineData("2025-06-15", "2025-06-20", false)]
    [InlineData("2025-05-01", "2025-05-05", false)]
    public void Overlaps_AgainstRequestedWindow_ReturnsExpected(string checkIn, string checkOut, bool expected)
    {
        var reservation = new Reservation { CheckInDate = DateTime.Parse(checkIn), CheckOutDate = DateTime.Parse(checkOut) };

        Assert.Equal(expected, reservation.Overlaps(new DateTime(2025, 6, 10), new DateTime(2025, 6, 15)));
    }

    [Fact]
    public void Overlaps_TimeOfDayIgnored_SameDayTurnoverIsNotConflict()
    {
        var reservation = new Reservation
        {
            CheckInDate = new DateTime(2025, 6, 5, 14, 0, 0),
            CheckOutDate = new DateTime(2025, 6, 10, 11, 0, 0),
        };

        Assert.False(reservation.Overlaps(new DateTime(2025, 6, 10, 15, 0, 0), new DateTime(2025, 6, 12)));
    }
}

using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Services;
using Xunit;

namespace HotelReservation.Domain.Tests.Services;

public sealed class ReservationOverlapPolicyTests
{
    private static readonly DateTime In = new(2025, 6, 10);
    private static readonly DateTime Out = new(2025, 6, 15);

    private static Reservation Stay(DateTime checkIn, DateTime checkOut) =>
        new() { CheckInDate = checkIn, CheckOutDate = checkOut };

    [Fact]
    public void HasOverlap_EmptyList_ReturnsFalse()
    {
        Assert.False(ReservationOverlapPolicy.HasOverlap(new List<Reservation>(), In, Out));
    }

    [Fact]
    public void HasOverlap_ExistingStayInsideRequestedWindow_ReturnsTrue()
    {
        var existing = new List<Reservation> { Stay(new DateTime(2025, 6, 11), new DateTime(2025, 6, 13)) };

        Assert.True(ReservationOverlapPolicy.HasOverlap(existing, In, Out));
    }

    [Fact]
    public void HasOverlap_ExistingStayCoversRequestedWindow_ReturnsTrue()
    {
        var existing = new List<Reservation> { Stay(new DateTime(2025, 6, 1), new DateTime(2025, 6, 30)) };

        Assert.True(ReservationOverlapPolicy.HasOverlap(existing, In, Out));
    }

    [Fact]
    public void HasOverlap_ExistingPartiallyOverlapsStart_ReturnsTrue()
    {
        var existing = new List<Reservation> { Stay(new DateTime(2025, 6, 8), new DateTime(2025, 6, 11)) };

        Assert.True(ReservationOverlapPolicy.HasOverlap(existing, In, Out));
    }

    [Fact]
    public void HasOverlap_ExistingChecksOutOnRequestedCheckInDay_ReturnsFalse()
    {
        var existing = new List<Reservation> { Stay(new DateTime(2025, 6, 5), In) };

        Assert.False(ReservationOverlapPolicy.HasOverlap(existing, In, Out));
    }

    [Fact]
    public void HasOverlap_ExistingChecksInOnRequestedCheckOutDay_ReturnsFalse()
    {
        var existing = new List<Reservation> { Stay(Out, new DateTime(2025, 6, 20)) };

        Assert.False(ReservationOverlapPolicy.HasOverlap(existing, In, Out));
    }

    [Fact]
    public void HasOverlap_OnlyOneOfSeveralConflicts_ReturnsTrue()
    {
        var existing = new List<Reservation>
        {
            Stay(new DateTime(2025, 5, 1), new DateTime(2025, 5, 3)),
            Stay(new DateTime(2025, 6, 14), new DateTime(2025, 6, 18)),
        };

        Assert.True(ReservationOverlapPolicy.HasOverlap(existing, In, Out));
    }

    [Fact]
    public void HasOverlap_RequestedDatesCarryTimeOfDay_UsesDatePartOfRequest()
    {
        var existing = new List<Reservation> { Stay(new DateTime(2025, 6, 5), In) };

        Assert.False(ReservationOverlapPolicy.HasOverlap(existing, In.AddHours(15), Out.AddHours(11)));
    }
}

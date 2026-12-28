using HotelReservation.Application.DTOs;
using HotelReservation.Application.Mappings;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.Mappings;

public sealed class ReservationListItemMappingTests
{
    private static Reservation Sample() => new()
    {
        ReservationId = 10,
        BookingStatusCode = "CONFIRMED",
        CheckInDate = new DateTime(2025, 6, 10, 14, 30, 0),
        CheckOutDate = new DateTime(2025, 6, 13, 11, 0, 0),
        NightlyRate = 100.5m,
        TotalAmount = 301.5m,
        Version = 4,
        Guest = new Guest { GuestId = 1, FirstName = "Ada", LastName = "Lovelace", Email = "a@b.c", Phone = "123", Address = "Street 1" },
        Room = new Room
        {
            RoomId = 2, RoomNumber = "201", Floor = 2, RoomStatusCode = "OCCUPIED",
            RoomType = new RoomType { RoomTypeId = 7, Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 250m },
        },
        RatePlan = new RatePlan { RatePlanId = 3, RoomTypeId = 7, Name = "Promo", Description = "Spring", DiscountPercentage = 15m },
    };

    [Fact]
    public void ToListItemDto_MapsReservationState()
    {
        var dto = ApplicationMappingProfile.ToListItemDto(Sample());

        Assert.Equal((10L, 1L, 2L, 3L), (dto.ReservationId, dto.GuestId, dto.RoomId, dto.RatePlanId));
        Assert.Equal("CONFIRMED", dto.BookingStatusCode);
        Assert.Equal((100.5m, 301.5m, 4), (dto.NightlyRate, dto.TotalAmount, dto.Version));
    }

    [Fact]
    public void ToListItemDto_DropsTimeComponentFromDates()
    {
        var dto = ApplicationMappingProfile.ToListItemDto(Sample());

        Assert.Equal(new DateOnly(2025, 6, 10), dto.CheckInDate);
        Assert.Equal(new DateOnly(2025, 6, 13), dto.CheckOutDate);
    }

    [Fact]
    public void ToListItemDto_MapsGuestWithFullName()
    {
        var guest = ApplicationMappingProfile.ToListItemDto(Sample()).Guest;

        Assert.Equal(new ReservationListGuestDto(1, "Ada", "Lovelace", "Ada Lovelace", "a@b.c", "123", "Street 1"), guest);
    }

    [Fact]
    public void ToListItemDto_MapsRoomWithRoomTypeAndParsedStatus()
    {
        var room = ApplicationMappingProfile.ToListItemDto(Sample()).Room;

        Assert.Equal((2L, 7L, "201", 2, RoomStatus.OCCUPIED), (room.RoomId, room.RoomTypeId, room.RoomNumber, room.Floor, room.RoomStatus));
        Assert.Equal(new RoomTypeDto(7, "Suite", "Big", 4, 250m), room.RoomType);
    }

    [Fact]
    public void ToListItemDto_MapsRatePlan()
    {
        var plan = ApplicationMappingProfile.ToListItemDto(Sample()).RatePlan;

        Assert.Equal(new ReservationListRatePlanDto(3, 7, "Promo", "Spring", 15m), plan);
    }

    [Fact]
    public void ToListItemDto_RoomTypeIdComesFromLoadedRoomType()
    {
        var reservation = Sample();
        reservation.Room.RoomType.RoomTypeId = 99;

        var room = ApplicationMappingProfile.ToListItemDto(reservation).Room;

        Assert.Equal(99, room.RoomTypeId);
        Assert.Equal(99, room.RoomType.RoomTypeId);
    }

    [Fact]
    public void ToListItemDto_NullReservation_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => ApplicationMappingProfile.ToListItemDto(null!));
    }

    [Fact]
    public void ToListItemDto_EmptyRoomStatusCode_ThrowsArgumentException()
    {
        var reservation = Sample();
        reservation.Room.RoomStatusCode = string.Empty;

        Assert.Throws<ArgumentException>(() => ApplicationMappingProfile.ToListItemDto(reservation));
    }

    [Fact]
    public void ToListItemDto_UnknownRoomStatusCode_ThrowsArgumentException()
    {
        var reservation = Sample();
        reservation.Room.RoomStatusCode = "BROKEN";

        Assert.Throws<ArgumentException>(() => ApplicationMappingProfile.ToListItemDto(reservation));
    }

    [Fact]
    public void ToListItemDto_DoesNotParseBookingStatus_PassesCodeThrough()
    {
        var reservation = Sample();
        reservation.BookingStatusCode = "NOT_A_STATUS";

        Assert.Equal("NOT_A_STATUS", ApplicationMappingProfile.ToListItemDto(reservation).BookingStatusCode);
    }
}

using System.Text.Json;
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.DTOs;

public sealed class ReservationListDtoTests
{
    private static ReservationListItemDto Item() => new(
        10, 1,
        new ReservationListGuestDto(1, "Ada", "Lovelace", "Ada Lovelace", "a@b.c", "123", "Street 1"),
        2,
        new ReservationListRoomDto(2, 7, new RoomTypeDto(7, "Suite", "Big", 4, 250m), "201", 2, RoomStatus.AVAILABLE),
        3,
        new ReservationListRatePlanDto(3, 7, "Promo", "Spring", 15m),
        new DateOnly(2025, 6, 10), new DateOnly(2025, 6, 13), "CONFIRMED", 100m, 300m, 4);

    [Fact]
    public void ListItem_ExposesAllConstructorValues()
    {
        var item = Item();

        Assert.Equal((10L, 1L, 2L, 3L), (item.ReservationId, item.GuestId, item.RoomId, item.RatePlanId));
        Assert.Equal("Ada Lovelace", item.Guest.FullName);
        Assert.Equal("201", item.Room.RoomNumber);
        Assert.Equal("Promo", item.RatePlan.Name);
        Assert.Equal((new DateOnly(2025, 6, 10), new DateOnly(2025, 6, 13)), (item.CheckInDate, item.CheckOutDate));
        Assert.Equal("CONFIRMED", item.BookingStatusCode);
        Assert.Equal((100m, 300m, 4), (item.NightlyRate, item.TotalAmount, item.Version));
    }

    [Fact]
    public void ListItem_RecordEquality_ComparesByValue()
    {
        Assert.Equal(Item(), Item());
        Assert.NotEqual(Item(), Item() with { Version = 5 });
    }

    [Fact]
    public void ListItem_Json_SerializesBookingStatusCodeAsBookingStatus()
    {
        var json = JsonSerializer.SerializeToElement(Item());

        Assert.Equal("CONFIRMED", json.GetProperty("bookingStatus").GetString());
        Assert.False(json.TryGetProperty("BookingStatusCode", out _));
    }

    [Fact]
    public void ListItem_Json_RoundTrips()
    {
        var json = JsonSerializer.Serialize(Item());

        var back = JsonSerializer.Deserialize<ReservationListItemDto>(json);

        Assert.Equal(Item(), back);
    }

    [Fact]
    public void ListItem_Json_DatesUseIsoFormat()
    {
        var json = JsonSerializer.SerializeToElement(Item());

        Assert.Equal("2025-06-10", json.GetProperty("CheckInDate").GetString());
    }

    [Fact]
    public void ListRoom_ExposesValues()
    {
        var room = new ReservationListRoomDto(2, 7, new RoomTypeDto(7, "Suite", "Big", 4, 250m), "201", 2, RoomStatus.MAINTENANCE);

        Assert.Equal((2L, 7L, "201", 2, RoomStatus.MAINTENANCE), (room.RoomId, room.RoomTypeId, room.RoomNumber, room.Floor, room.RoomStatus));
        Assert.Equal(7, room.RoomType.RoomTypeId);
    }

    [Fact]
    public void ListGuestAndRatePlan_RecordEquality()
    {
        Assert.Equal(new ReservationListGuestDto(1, "A", "B", "A B", "e", "p", "a"), new ReservationListGuestDto(1, "A", "B", "A B", "e", "p", "a"));
        Assert.NotEqual(new ReservationListRatePlanDto(3, 7, "n", "d", 1m), new ReservationListRatePlanDto(3, 7, "n", "d", 2m));
    }
}

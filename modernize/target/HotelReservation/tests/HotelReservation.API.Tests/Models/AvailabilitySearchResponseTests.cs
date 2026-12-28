using System.Text.Json;
using HotelReservation.API.Models.Responses;
using Xunit;

namespace HotelReservation.API.Tests.Models;

public sealed class AvailabilitySearchResponseTests
{
    private static AvailabilitySearchResponse Sample(PriceBreakdownResponse? quote) =>
        new(
            new List<AvailableRoomResponse>(),
            new List<RatePlanResponse>(),
            quote,
            9L,
            "2025-06-10",
            "2025-06-12",
            new List<GuestResponse>(),
            new List<RoomTypeResponse>());

    [Fact]
    public void Constructor_AssignsAllMembers()
    {
        var quote = new PriceBreakdownResponse(2, 10m, 20m, 2m, 22m, new[] { 10m, 10m });

        var response = Sample(quote);

        Assert.Same(quote, response.Quote);
        Assert.Equal(9L, response.RoomTypeId);
        Assert.Equal("2025-06-10", response.CheckInDate);
        Assert.Equal("2025-06-12", response.CheckOutDate);
        Assert.Empty(response.Rooms);
        Assert.Empty(response.RatePlans);
        Assert.Empty(response.Guests);
        Assert.Empty(response.RoomTypes);
    }

    [Fact]
    public void Serialize_UsesLegacyViewBagKeys()
    {
        var json = JsonSerializer.SerializeToElement(Sample(null));

        foreach (var key in new[] { "rooms", "ratePlans", "quote", "room_type_id", "check_in_date", "check_out_date", "guests", "roomTypes" })
        {
            Assert.True(json.TryGetProperty(key, out _), key);
        }

        Assert.Equal(JsonValueKind.Null, json.GetProperty("quote").ValueKind);
        Assert.Equal(9, json.GetProperty("room_type_id").GetInt64());
        Assert.Equal("2025-06-10", json.GetProperty("check_in_date").GetString());
    }
}

using System.Text.Json;
using HotelReservation.API.Models.Responses;
using Xunit;

namespace HotelReservation.API.Tests.Models;

public sealed class ReservationListErrorResponseTests
{
    [Fact]
    public void Constructor_ExposesValues()
    {
        var response = new ReservationListErrorResponse(500, "Internal Server Error", "An unexpected error occurred.");

        Assert.Equal(500, response.Status);
        Assert.Equal("Internal Server Error", response.Error);
        Assert.Equal("An unexpected error occurred.", response.Message);
    }

    [Fact]
    public void Equality_ComparesByValue()
    {
        Assert.Equal(new ReservationListErrorResponse(500, "e", "m"), new ReservationListErrorResponse(500, "e", "m"));
        Assert.NotEqual(new ReservationListErrorResponse(500, "e", "m"), new ReservationListErrorResponse(500, "e", "x"));
    }

    [Fact]
    public void Json_UsesStatusErrorMessageShape()
    {
        var options = new JsonSerializerOptions(JsonSerializerDefaults.Web);

        var json = JsonSerializer.SerializeToElement(new ReservationListErrorResponse(500, "Internal Server Error", "An unexpected error occurred."), options);

        Assert.Equal(500, json.GetProperty("status").GetInt32());
        Assert.Equal("Internal Server Error", json.GetProperty("error").GetString());
        Assert.Equal("An unexpected error occurred.", json.GetProperty("message").GetString());
    }
}

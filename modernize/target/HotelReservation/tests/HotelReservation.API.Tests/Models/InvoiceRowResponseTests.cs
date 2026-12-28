using System.Text.Json;
using HotelReservation.API.Models.Responses;
using Xunit;

namespace HotelReservation.API.Tests.Models;

public sealed class InvoiceRowResponseTests
{
    private static InvoiceSummaryResponse Summary() =>
        new(3, 9, new DateOnly(2025, 6, 13), 100m, 10m, 110m, "PARTIALLY_PAID");

    [Fact]
    public void InvoiceRowResponse_Json_UsesInvoiceAndRemainingNames()
    {
        var json = JsonSerializer.SerializeToElement(new InvoiceRowResponse(Summary(), 60.5m));

        Assert.Equal(60.5m, json.GetProperty("remaining").GetDecimal());
        var invoice = json.GetProperty("invoice");
        Assert.Equal(3, invoice.GetProperty("invoiceId").GetInt64());
        Assert.Equal(9, invoice.GetProperty("reservationId").GetInt64());
        Assert.Equal("2025-06-13", invoice.GetProperty("invoiceDate").GetString());
        Assert.Equal(100m, invoice.GetProperty("subtotal").GetDecimal());
        Assert.Equal(10m, invoice.GetProperty("taxAmount").GetDecimal());
        Assert.Equal(110m, invoice.GetProperty("totalAmount").GetDecimal());
        Assert.Equal("PARTIALLY_PAID", invoice.GetProperty("invoiceStatus").GetString());
    }

    [Fact]
    public void InvoiceRowResponse_Equality_ComparesByValue()
    {
        Assert.Equal(new InvoiceRowResponse(Summary(), 1m), new InvoiceRowResponse(Summary(), 1m));
        Assert.NotEqual(new InvoiceRowResponse(Summary(), 1m), new InvoiceRowResponse(Summary(), 2m));
    }

    [Fact]
    public void InvoiceListErrorResponse_Json_UsesCodeAndMessage()
    {
        var json = JsonSerializer.SerializeToElement(new InvoiceListErrorResponse("INTERNAL_SERVER_ERROR", "An unexpected error occurred."));

        Assert.Equal("INTERNAL_SERVER_ERROR", json.GetProperty("code").GetString());
        Assert.Equal("An unexpected error occurred.", json.GetProperty("message").GetString());
        Assert.Equal(2, json.EnumerateObject().Count());
    }

    [Fact]
    public void InvoiceListErrorResponse_ExposesValuesAndEquality()
    {
        var response = new InvoiceListErrorResponse("c", "m");

        Assert.Equal("c", response.Code);
        Assert.Equal("m", response.Message);
        Assert.Equal(new InvoiceListErrorResponse("c", "m"), response);
        Assert.NotEqual(new InvoiceListErrorResponse("c", "x"), response);
    }
}

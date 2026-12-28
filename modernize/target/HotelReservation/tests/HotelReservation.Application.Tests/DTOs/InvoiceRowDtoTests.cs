using HotelReservation.Application.DTOs;
using Xunit;

namespace HotelReservation.Application.Tests.DTOs;

public sealed class InvoiceRowDtoTests
{
    private static InvoiceDto Invoice(long id = 1) =>
        new(id, 9, new DateOnly(2025, 6, 13), 100m, 10m, 110m, "UNPAID");

    [Fact]
    public void Constructor_ExposesValues()
    {
        var row = new InvoiceRowDto(Invoice(), 110m);

        Assert.Equal(Invoice(), row.Invoice);
        Assert.Equal(110m, row.Remaining);
    }

    [Fact]
    public void Equality_ComparesByValue()
    {
        Assert.Equal(new InvoiceRowDto(Invoice(), 5m), new InvoiceRowDto(Invoice(), 5m));
        Assert.NotEqual(new InvoiceRowDto(Invoice(), 5m), new InvoiceRowDto(Invoice(), 6m));
        Assert.NotEqual(new InvoiceRowDto(Invoice(1), 5m), new InvoiceRowDto(Invoice(2), 5m));
    }

    [Fact]
    public void With_CreatesCopyWithChangedRemaining()
    {
        var row = new InvoiceRowDto(Invoice(), 5m);

        var copy = row with { Remaining = 0m };

        Assert.Equal(0m, copy.Remaining);
        Assert.Equal(5m, row.Remaining);
        Assert.Equal(row.Invoice, copy.Invoice);
    }
}

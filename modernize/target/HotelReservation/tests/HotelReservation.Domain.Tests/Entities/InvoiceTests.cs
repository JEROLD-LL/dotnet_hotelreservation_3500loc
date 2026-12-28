using HotelReservation.Domain.Entities;
using Xunit;

namespace HotelReservation.Domain.Tests.Entities;

public sealed class InvoiceTests
{
    [Fact]
    public void Constructor_Default_InitializesEmptyCollections()
    {
        var invoice = new Invoice();

        Assert.NotNull(invoice.LineItems);
        Assert.NotNull(invoice.Payments);
        Assert.Empty(invoice.LineItems);
        Assert.Empty(invoice.Payments);
        Assert.Null(invoice.Reservation);
    }

    [Fact]
    public void AddLineItem_ValidItem_AddsItemAndSetsBackReference()
    {
        var invoice = new Invoice { InvoiceId = 5 };
        var item = new InvoiceLineItem { Description = "Room" };

        invoice.AddLineItem(item);

        Assert.Single(invoice.LineItems);
        Assert.Same(item, invoice.LineItems.Single());
        Assert.Same(invoice, item.Invoice);
    }

    [Fact]
    public void AddLineItem_MultipleItems_KeepsAllInOrder()
    {
        var invoice = new Invoice();
        var a = new InvoiceLineItem { Description = "A" };
        var b = new InvoiceLineItem { Description = "B" };

        invoice.AddLineItem(a);
        invoice.AddLineItem(b);

        Assert.Equal(new[] { a, b }, invoice.LineItems);
    }

    [Fact]
    public void AddLineItem_Null_Throws()
    {
        Assert.ThrowsAny<Exception>(() => new Invoice().AddLineItem(null!));
    }
}

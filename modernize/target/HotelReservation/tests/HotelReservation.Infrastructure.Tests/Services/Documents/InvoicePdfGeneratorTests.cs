using System.Text;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Services.Documents;
using QuestPDF.Infrastructure;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Services.Documents;

public sealed class InvoicePdfGeneratorTests
{
    private readonly InvoicePdfGenerator _generator = new();

    [Theory]
    [InlineData("0", "0.00")]
    [InlineData("12.5", "12.50")]
    [InlineData("1.006", "1.01")]
    public void Money_Amount_FormatsWithTwoDecimals(string amount, string expected)
    {
        var previous = System.Globalization.CultureInfo.CurrentCulture;
        System.Globalization.CultureInfo.CurrentCulture = System.Globalization.CultureInfo.InvariantCulture;
        try
        {
            Assert.Equal(expected, _generator.Money(decimal.Parse(amount, System.Globalization.CultureInfo.InvariantCulture)));
        }
        finally
        {
            System.Globalization.CultureInfo.CurrentCulture = previous;
        }
    }

    [Fact]
    public void Generate_InvoiceWithoutReservation_ThrowsInvalidOperation()
    {
        var invoice = new Invoice { InvoiceId = 1, InvoiceStatusCode = "UNPAID", Reservation = null };

        var ex = Assert.Throws<InvalidOperationException>(() => _generator.Generate(invoice, new List<InvoiceLineItem>(), new List<Payment>()));

        Assert.Equal("Could not write invoice PDF", ex.Message);
        Assert.Equal("Invoice reservation is required to render the folio.", ex.InnerException!.Message);
    }

    [Fact]
    public void Generate_ValidInvoice_ReturnsPdfDocument()
    {
        QuestPDF.Settings.License = LicenseType.Community;
        var invoice = new Invoice
        {
            InvoiceId = 5, ReservationId = 9, InvoiceStatusCode = "PARTIALLY_PAID", InvoiceDate = new DateTime(2025, 6, 13),
            Subtotal = 300m, TaxAmount = 30m, TotalAmount = 330m,
            Reservation = new Reservation
            {
                ReservationId = 9, CheckInDate = new DateTime(2025, 6, 10), CheckOutDate = new DateTime(2025, 6, 13),
                Guest = new Guest { FirstName = "Ada", LastName = "L", Email = "a@b.c", Phone = "", Address = "Street" },
                Room = new Room { RoomNumber = "201", RoomType = new RoomType { Name = "Suite" } },
            },
        };
        var lines = new List<InvoiceLineItem> { new() { Description = "Room", Quantity = 3, UnitPrice = 100m, Amount = 300m } };
        var payments = new List<Payment>
        {
            new() { Amount = 100m, PaymentMethod = "CARD", PaymentStatusCode = "SUCCESSFUL", PaymentDate = new DateTime(2025, 6, 13, 10, 0, 0), TransactionReference = "PAY-1" },
            new() { Amount = 50m, PaymentMethod = "CARD", PaymentStatusCode = "FAILED", PaymentDate = new DateTime(2025, 6, 13, 11, 0, 0), TransactionReference = "PAY-2" },
        };

        var bytes = _generator.Generate(invoice, lines, payments);

        Assert.True(bytes.Length > 100);
        Assert.Equal("%PDF", Encoding.ASCII.GetString(bytes, 0, 4));
    }
}

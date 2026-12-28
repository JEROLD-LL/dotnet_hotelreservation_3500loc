using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Infrastructure.Services.Documents;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Services.Documents;

public sealed class InvoiceFolioHtmlRendererTests
{
    private readonly InvoiceFolioHtmlRenderer _renderer = new();

    private static Reservation Stay() => new()
    {
        ReservationId = 9,
        CheckInDate = new DateTime(2025, 6, 10),
        CheckOutDate = new DateTime(2025, 6, 13),
        Guest = new Guest { FirstName = "Ada", LastName = "<Lovelace>", Email = "ada@x.com", Phone = "555", Address = "1 Main & 2nd" },
        Room = new Room { RoomNumber = "201", RoomType = new RoomType { Name = "Suite" } },
    };

    private static InvoiceDetailDto Detail(IReadOnlyList<PaymentDto>? payments = null, decimal remaining = 110m) => new(
        new InvoiceDto(5, 9, new DateOnly(2025, 6, 13), 300m, 30m, 330m, "UNPAID"),
        new List<InvoiceLineItemDto> { new(1, 5, "Room 201 x 3", 3, 100m, 300m) },
        payments ?? new List<PaymentDto>(),
        remaining);

    private static PaymentDto Pay(string status, decimal amount, string reference = "PAY-1") =>
        new(1, 5, amount, "CARD", status, new DateTime(2025, 6, 13, 14, 5, 0), reference);

    [Fact]
    public void RenderPrintFolio_Valid_ContainsInvoiceGuestAndStayDetails()
    {
        var html = _renderer.RenderPrintFolio(Detail(), Stay());

        Assert.Contains("#5", html);
        Assert.Contains("st-UNPAID", html);
        Assert.Contains("Issued 13 June 2025", html);
        Assert.Contains("Room 201", html);
        Assert.Contains("Suite", html);
        Assert.Contains("2025-06-10 → 2025-06-13", html);
        Assert.Contains("Reservation #9", html);
        Assert.Contains("Room 201 x 3", html);
        Assert.Contains("href=\"/invoices/5/pdf\"", html);
    }

    [Fact]
    public void RenderPrintFolio_GuestFields_AreHtmlEncoded()
    {
        var html = _renderer.RenderPrintFolio(Detail(), Stay());

        Assert.Contains("Ada &lt;Lovelace&gt;", html);
        Assert.Contains("1 Main &amp; 2nd", html);
        Assert.DoesNotContain("<Lovelace>", html);
    }

    [Fact]
    public void RenderPrintFolio_Totals_AreFormattedWithTwoDecimalsInvariant()
    {
        var html = _renderer.RenderPrintFolio(Detail(remaining: 110m), Stay());

        Assert.Contains("<span>Subtotal</span><strong>300.00</strong>", html);
        Assert.Contains("<span>Tax</span><strong>30.00</strong>", html);
        Assert.Contains("<span>Total</span><strong>330.00</strong>", html);
        Assert.Contains("<span>Balance due</span><strong>110.00</strong>", html);
    }

    [Fact]
    public void RenderPrintFolio_NoPayments_ShowsEmptyState()
    {
        var html = _renderer.RenderPrintFolio(Detail(), Stay());

        Assert.Contains("No SUCCESSFUL payments yet.", html);
    }

    [Fact]
    public void RenderPrintFolio_OnlySuccessfulPaymentsAreListed()
    {
        var payments = new List<PaymentDto>
        {
            Pay("SUCCESSFUL", 50m, "PAY-OK"),
            Pay("FAILED", 20m, "PAY-FAILED"),
            Pay("REFUNDED", 10m, "PAY-REFUNDED"),
        };

        var html = _renderer.RenderPrintFolio(Detail(payments), Stay());

        Assert.Contains("PAY-OK", html);
        Assert.Contains("13 Jun 2025, 14:05", html);
        Assert.DoesNotContain("PAY-FAILED", html);
        Assert.DoesNotContain("PAY-REFUNDED", html);
        Assert.DoesNotContain("No SUCCESSFUL payments yet.", html);
    }

    [Fact]
    public void RenderPrintFolio_NullArguments_Throw()
    {
        Assert.Throws<ArgumentNullException>(() => _renderer.RenderPrintFolio(null!, Stay()));
        Assert.Throws<ArgumentNullException>(() => _renderer.RenderPrintFolio(Detail(), null!));
    }

    [Fact]
    public void RenderPrintFolio_UnknownInvoiceStatus_Throws()
    {
        var detail = Detail() with { Invoice = Detail().Invoice with { InvoiceStatusCode = "BOGUS" } };

        Assert.Throws<ArgumentException>(() => _renderer.RenderPrintFolio(detail, Stay()));
    }

    [Fact]
    public void RenderErrorPage_Message_IsEncodedIntoLede()
    {
        var html = _renderer.RenderErrorPage("Invoice <not> found");

        Assert.Contains("Invoice &lt;not&gt; found", html);
        Assert.Contains("We could not finish that step.", html);
        Assert.Contains("href=\"/\"", html);
    }

    [Fact]
    public void RenderErrorPage_NullMessage_UsesDefaultLede()
    {
        var html = _renderer.RenderErrorPage(null!);

        Assert.Contains("Check the message, then return home and try the legal next action.", html);
    }

    [Fact]
    public void RenderForbiddenPage_ReturnsStaticWrongRolePage()
    {
        var html = _renderer.RenderForbiddenPage();

        Assert.StartsWith("<!DOCTYPE html>", html);
        // WebUtility.HtmlEncode renders the middle dot as a numeric entity; browsers display it identically.
        Assert.Contains("<title>Not allowed &#183; Hotel Reservation</title>", html);
        Assert.Contains("<link rel=\"stylesheet\" href=\"/css/app.css?v=6\" />", html);
        Assert.Contains("<p class=\"kicker\">Wrong desk</p>", html);
        Assert.Contains("<h1>That screen belongs to another role.</h1>", html);
        Assert.Contains("Your login only opens the menus in the left rail.", html);
        Assert.Contains("or sign in as the role that owns the page.", html);
        Assert.Contains("<a class=\"btn role\" href=\"/\">Back to my desk</a>", html);
        Assert.Contains("</html>", html);
    }

    [Fact]
    public void RenderForbiddenPage_IsDeterministicAcrossCallsAndInstances()
    {
        var first = _renderer.RenderForbiddenPage();

        Assert.Equal(first, _renderer.RenderForbiddenPage());
        Assert.Equal(first, new InvoiceFolioHtmlRenderer().RenderForbiddenPage());
    }

    [Fact]
    public void RenderForbiddenPage_DoesNotExposeErrorPageContent()
    {
        var html = _renderer.RenderForbiddenPage();

        Assert.DoesNotContain("We could not finish that step.", html);
        Assert.DoesNotContain("Something went wrong", html);
    }

    [Fact]
    public void RenderHelpPage_ReturnsStaticOperationsHelpDocument()
    {
        var html = _renderer.RenderHelpPage();

        Assert.StartsWith("<!DOCTYPE html>", html);
        // WebUtility.HtmlEncode renders the middle dot as a numeric entity; browsers display it identically.
        Assert.Contains("<title>How it works &#183; Hotel Reservation</title>", html);
        Assert.Contains("<link rel=\"stylesheet\" href=\"/css/app.css?v=6\" />", html);
        Assert.Contains("<p class=\"kicker\">Operator map</p>", html);
        Assert.Contains("<h1>One desk, one path, no surprises.</h1>", html);
        Assert.Contains("<div class=\"help-grid\">", html);
        Assert.Contains("</html>", html);
    }

    [Theory]
    [InlineData("<h3>Who sits where</h3>")]
    [InlineData("<h3>The stay path</h3>")]
    [InlineData("<h3>Seed walkthrough</h3>")]
    [InlineData("<strong>Admin</strong> — rooms and staff logins.")]
    [InlineData("<strong>Manager</strong> — room types, rate plans, seasonal windows.")]
    [InlineData("Check out — this mints the only invoice (FR-012 / FR-013).")]
    [InlineData("Overpay 9999 — no extra payment row.")]
    public void RenderHelpPage_ContainsLegacyOpsViewContent(string expected)
    {
        Assert.Contains(expected, _renderer.RenderHelpPage());
    }

    [Fact]
    public void RenderHelpPage_AvailabilityCard_KeepsOverlapFormulaEntitiesEscaped()
    {
        var html = _renderer.RenderHelpPage();

        Assert.Contains("(existing.check_in &lt; requested.check_out)", html);
        Assert.Contains("AND (existing.check_out &gt; requested.check_in)", html);
        Assert.DoesNotContain("(existing.check_in < requested.check_out)", html);
    }

    [Fact]
    public void RenderHelpPage_HasFourCardsAndBalancedStructure()
    {
        var html = _renderer.RenderHelpPage();

        Assert.Equal(4, CountOccurrences(html, "<article class=\"card\">"));
        Assert.Equal(4, CountOccurrences(html, "</article>"));
        Assert.Equal(1, CountOccurrences(html, "<body>"));
        Assert.Equal(1, CountOccurrences(html, "</body>"));
    }

    [Fact]
    public void RenderHelpPage_IsDeterministicAcrossCallsAndInstances()
    {
        var first = _renderer.RenderHelpPage();

        Assert.Equal(first, _renderer.RenderHelpPage());
        Assert.Equal(first, new InvoiceFolioHtmlRenderer().RenderHelpPage());
    }

    [Fact]
    public void RenderHelpPage_DoesNotExposeErrorOrForbiddenPageContent()
    {
        var html = _renderer.RenderHelpPage();

        Assert.DoesNotContain("That screen belongs to another role.", html);
        Assert.DoesNotContain("Something went wrong", html);
        Assert.NotEqual(_renderer.RenderForbiddenPage(), html);
    }

    private static int CountOccurrences(string text, string value)
    {
        var count = 0;
        var index = 0;
        while ((index = text.IndexOf(value, index, StringComparison.Ordinal)) >= 0)
        {
            count++;
            index += value.Length;
        }

        return count;
    }
}

// NEW IMPORTS WILL BE ADDED HERE
using System.Collections.Generic;
using System.Globalization;
using System.Net;
using System.Text;
using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Infrastructure.Services.Documents;

/// <summary>
/// Renders the printable HTML guest folio and the shared HTML error page.
/// Migrated from the legacy <c>Views/Invoices/Print.cshtml</c> and <c>Views/Home/Error.cshtml</c> Razor views.
/// Every dynamic value is HTML-encoded, matching the Razor automatic encoding of the legacy views.
/// </summary>
public sealed class InvoiceFolioHtmlRenderer : IInvoiceFolioRenderer
{
    // NEW CONSTANTS GO HERE

    /// <summary>Legacy amount format <c>ToString("0.00")</c>.</summary>
    private const string AmountFormat = "0.00";

    /// <summary>Legacy issue date format <c>ToString("d MMMM yyyy")</c>.</summary>
    private const string IssueDateFormat = "d MMMM yyyy";

    /// <summary>Legacy stay date format <c>ToString("yyyy-MM-dd")</c>.</summary>
    private const string StayDateFormat = "yyyy-MM-dd";

    /// <summary>Legacy payment date format <c>ToString("d MMM yyyy, HH:mm")</c>.</summary>
    private const string PaymentDateFormat = "d MMM yyyy, HH:mm";

    /// <summary>Legacy error page title (<c>ViewBag.Title</c> in Views/Home/Error.cshtml).</summary>
    private const string ErrorPageTitle = "Something went wrong · Hotel Reservation";

    /// <summary>Legacy error page default lede used when no message is available.</summary>
    private const string DefaultErrorLede = "Check the message, then return home and try the legal next action.";

    private const string ForbiddenPageTitle = "Not allowed · Hotel Reservation";

    /// <summary>Legacy help page title (<c>ViewBag.Title</c> in Views/Help/Ops.cshtml).</summary>
    private const string HelpPageTitle = "How it works · Hotel Reservation";

    private const string ForbiddenPageLede = "Your login only opens the menus in the left rail. Go home and pick a card there — or sign in as the role that owns the page.";

    /// <summary>Legacy stylesheet reference (Views/Invoices/Print.cshtml).</summary>
    private const string StylesheetLink = "/css/app.css?v=6";

    // NEW ATTRIBUTES GO HERE

    /// <inheritdoc />
    public string RenderPrintFolio(InvoiceDetailDto detail, Reservation reservation)
    {
        ArgumentNullException.ThrowIfNull(detail);
        ArgumentNullException.ThrowIfNull(reservation);

        // Legacy: Invoice invoice = ViewBag.invoice as Invoice;
        InvoiceDto invoice = detail.Invoice;
        string invoiceStatus = StatusCodec.ParseInvoice(invoice.InvoiceStatusCode).ToString();
        Guest guest = reservation.Guest;
        Room room = reservation.Room;

        // Legacy: List<Payment> successful; foreach (Payment pay in payments) if (pay.PaymentStatus == PaymentStatus.SUCCESSFUL) successful.Add(pay);
        List<PaymentDto> successful = detail.Payments
            .Where(payment => StatusCodec.ParsePayment(payment.PaymentStatusCode) == PaymentStatus.SUCCESSFUL)
            .ToList();

        var html = new StringBuilder();

        html.AppendLine("<!DOCTYPE html>");
        html.AppendLine("<html>");
        html.AppendLine("<head>");
        html.AppendLine("    <meta charset=\"UTF-8\" />");
        html.AppendLine("    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />");
        html.AppendLine("    <title>Guest folio · Hotel Reservation</title>");
        html.AppendLine($"    <link rel=\"stylesheet\" href=\"{Encode(StylesheetLink)}\" />");
        html.AppendLine("</head>");
        html.AppendLine("<body class=\"folio-body\">");
        html.AppendLine("<article class=\"folio\">");

        // Header: invoice number, status and issue date.
        html.AppendLine("    <header class=\"folio-head\">");
        html.AppendLine("        <div>");
        html.AppendLine("            <p class=\"kicker\">Staff folio</p>");
        html.AppendLine("            <h1>Hotel Reservation System</h1>");
        html.AppendLine("            <p class=\"muted\">Guest invoice · one property</p>");
        html.AppendLine("        </div>");
        html.AppendLine("        <div class=\"folio-id\">");
        html.AppendLine("            <p class=\"kicker\">Folio</p>");
        html.AppendLine($"            <p class=\"folio-number\">#{Id(invoice.InvoiceId)}</p>");
        html.AppendLine($"            <span class=\"pill st-{Encode(invoiceStatus)}\">{Encode(invoiceStatus)}</span>");
        html.AppendLine($"            <p class=\"muted\">Issued {Encode(invoice.InvoiceDate.ToString(IssueDateFormat, CultureInfo.InvariantCulture))}</p>");
        html.AppendLine("        </div>");
        html.AppendLine("    </header>");
        html.AppendLine("    <div class=\"folio-rule\"></div>");

        // Guest billing details and stay details.
        html.AppendLine("    <section class=\"folio-grid\">");
        html.AppendLine("        <div>");
        html.AppendLine("            <p class=\"kicker\">Billed to</p>");
        html.AppendLine($"            <h2>{Encode(GuestFullName(guest))}</h2>");
        html.AppendLine($"            <p>{Encode(guest.Email)}</p>");
        html.AppendLine($"            <p>{Encode(guest.Phone)}</p>");
        html.AppendLine($"            <p class=\"muted\">{Encode(guest.Address)}</p>");
        html.AppendLine("        </div>");
        html.AppendLine("        <div>");
        html.AppendLine("            <p class=\"kicker\">Stay</p>");
        html.AppendLine($"            <h2>Room {Encode(room.RoomNumber)}</h2>");
        html.AppendLine($"            <p>{Encode(room.RoomType.Name)}</p>");
        html.AppendLine($"            <p>{Encode(FormatStayDate(reservation.CheckInDate))} → {Encode(FormatStayDate(reservation.CheckOutDate))}</p>");
        html.AppendLine($"            <p class=\"muted\">Reservation #{Id(invoice.ReservationId)} · tax 10%</p>");
        html.AppendLine("        </div>");
        html.AppendLine("    </section>");

        // Line items.
        html.AppendLine("    <h3>Charges</h3>");
        html.AppendLine("    <table class=\"folio-table\">");
        html.AppendLine("        <thead>");
        html.AppendLine("            <tr>");
        html.AppendLine("                <th>Description</th>");
        html.AppendLine("                <th>Qty</th>");
        html.AppendLine("                <th class=\"right\">Unit</th>");
        html.AppendLine("                <th class=\"right\">Amount</th>");
        html.AppendLine("            </tr>");
        html.AppendLine("        </thead>");
        html.AppendLine("        <tbody>");

        // Legacy: foreach (InvoiceLineItem line in lines)
        foreach (InvoiceLineItemDto line in detail.Lines)
        {
            html.AppendLine("            <tr>");
            html.AppendLine($"                <td>{Encode(line.Description)}</td>");
            html.AppendLine($"                <td>{Id(line.Quantity)}</td>");
            html.AppendLine($"                <td class=\"right\">{Money(line.UnitPrice)}</td>");
            html.AppendLine($"                <td class=\"right\">{Money(line.Amount)}</td>");
            html.AppendLine("            </tr>");
        }

        html.AppendLine("        </tbody>");
        html.AppendLine("    </table>");

        // Totals and remaining balance.
        html.AppendLine("    <aside class=\"folio-totals\">");
        html.AppendLine($"        <div><span>Subtotal</span><strong>{Money(invoice.Subtotal)}</strong></div>");
        html.AppendLine($"        <div><span>Tax</span><strong>{Money(invoice.TaxAmount)}</strong></div>");
        html.AppendLine($"        <div class=\"folio-grand\"><span>Total</span><strong>{Money(invoice.TotalAmount)}</strong></div>");
        html.AppendLine($"        <div><span>Balance due</span><strong>{Money(detail.Remaining)}</strong></div>");
        html.AppendLine("    </aside>");

        // Payments: only SUCCESSFUL payments are listed.
        html.AppendLine("    <h3>Payments</h3>");
        html.AppendLine("    <p class=\"muted\">Only SUCCESSFUL payments reduce the balance.</p>");

        // Legacy: if (successful.Count == 0)
        if (successful.Count == 0)
        {
            html.AppendLine("    <p class=\"muted\">No SUCCESSFUL payments yet.</p>");
        }
        else
        {
            html.AppendLine("    <table class=\"folio-table\">");
            html.AppendLine("        <thead>");
            html.AppendLine("            <tr>");
            html.AppendLine("                <th>When</th>");
            html.AppendLine("                <th>Method</th>");
            html.AppendLine("                <th class=\"right\">Amount</th>");
            html.AppendLine("                <th>Reference</th>");
            html.AppendLine("            </tr>");
            html.AppendLine("        </thead>");
            html.AppendLine("        <tbody>");

            // Legacy: foreach (Payment p in successful)
            foreach (PaymentDto payment in successful)
            {
                html.AppendLine("            <tr>");
                html.AppendLine($"                <td>{Encode(payment.PaymentDate.ToString(PaymentDateFormat, CultureInfo.InvariantCulture))}</td>");
                html.AppendLine($"                <td>{Encode(payment.PaymentMethod)}</td>");
                html.AppendLine($"                <td class=\"right\">{Money(payment.Amount)}</td>");
                html.AppendLine($"                <td>{Encode(payment.TransactionReference)}</td>");
                html.AppendLine("            </tr>");
            }

            html.AppendLine("        </tbody>");
            html.AppendLine("    </table>");
        }

        // Footer and print actions.
        html.AppendLine("    <p class=\"folio-thanks\">Thank you for staying with us. This folio is created at check-out; the PDF reprints the same invoice.</p>");
        html.AppendLine("    <p class=\"no-print\">");
        html.AppendLine($"        <a class=\"btn role\" href=\"/invoices/{Id(invoice.InvoiceId)}/pdf\">Download PDF</a>");
        html.AppendLine("        <a class=\"btn ghost\" href=\"javascript:window.print()\">Print</a>");
        html.AppendLine($"        <a class=\"btn ghost\" href=\"/invoices/{Id(invoice.InvoiceId)}\">Back to folio</a>");
        html.AppendLine("    </p>");
        html.AppendLine("</article>");
        html.AppendLine("</body>");
        html.AppendLine("</html>");

        return html.ToString();
    }

    /// <inheritdoc />
    public string RenderErrorPage(string message)
    {
        // Legacy: @(ViewBag.error ?? "Check the message, then return home and try the legal next action.")
        string lede = message ?? DefaultErrorLede;

        var html = new StringBuilder();

        html.AppendLine("<!DOCTYPE html>");
        html.AppendLine("<html>");
        html.AppendLine("<head>");
        html.AppendLine("    <meta charset=\"UTF-8\" />");
        html.AppendLine("    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />");
        html.AppendLine($"    <title>{Encode(ErrorPageTitle)}</title>");
        html.AppendLine($"    <link rel=\"stylesheet\" href=\"{Encode(StylesheetLink)}\" />");
        html.AppendLine("</head>");
        html.AppendLine("<body>");
        html.AppendLine("<header class=\"hero\">");
        html.AppendLine("    <p class=\"kicker\">The desk paused</p>");
        html.AppendLine("    <h1>We could not finish that step.</h1>");
        html.AppendLine($"    <p class=\"lede\">{Encode(lede)}</p>");
        html.AppendLine("</header>");
        html.AppendLine("<a class=\"btn role\" href=\"/\">Return home</a>");
        html.AppendLine("</body>");
        html.AppendLine("</html>");

        return html.ToString();
    }

    /// <summary>
    /// Composes the guest full name as the legacy <c>Guest.FullName</c> getter does (first name, a space, last name).
    /// </summary>
    private static string GuestFullName(Guest guest)
    {
        return guest.FirstName + " " + guest.LastName;
    }

    /// <summary>
    /// Formats a stay date as the legacy view did (<c>yyyy-MM-dd</c>).
    /// </summary>
    private static string FormatStayDate(DateTime date)
    {
        return date.ToString(StayDateFormat, CultureInfo.InvariantCulture);
    }

    /// <summary>
    /// Formats a money amount as the legacy view did (<c>0.00</c>), HTML-encoded.
    /// </summary>
    private static string Money(decimal amount)
    {
        return Encode(amount.ToString(AmountFormat, CultureInfo.InvariantCulture));
    }

    /// <summary>
    /// Formats an integer identifier or quantity, HTML-encoded.
    /// </summary>
    private static string Id(long value)
    {
        return Encode(value.ToString(CultureInfo.InvariantCulture));
    }

    /// <summary>
    /// HTML-encodes a value, equivalent to the automatic encoding of Razor <c>@</c> expressions.
    /// </summary>
    private static string Encode(string? value)
    {
        return WebUtility.HtmlEncode(value ?? string.Empty);
    }

    /// <inheritdoc />
    public string RenderForbiddenPage()
    {
        // Legacy: Views/Home/Forbidden.cshtml is a static page; it takes no model and exposes no data.
        var html = new StringBuilder();

        html.AppendLine("<!DOCTYPE html>");
        html.AppendLine("<html>");
        html.AppendLine("<head>");
        html.AppendLine("    <meta charset=\"UTF-8\" />");
        html.AppendLine("    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />");
        html.AppendLine($"    <title>{Encode(ForbiddenPageTitle)}</title>");
        html.AppendLine($"    <link rel=\"stylesheet\" href=\"{Encode(StylesheetLink)}\" />");
        html.AppendLine("</head>");
        html.AppendLine("<body>");
        html.AppendLine("<header class=\"hero\">");
        html.AppendLine("    <p class=\"kicker\">Wrong desk</p>");
        html.AppendLine("    <h1>That screen belongs to another role.</h1>");
        html.AppendLine($"    <p class=\"lede\">{Encode(ForbiddenPageLede)}</p>");
        html.AppendLine("</header>");
        html.AppendLine("<a class=\"btn role\" href=\"/\">Back to my desk</a>");
        html.AppendLine("</body>");
        html.AppendLine("</html>");

        return html.ToString();
    }

    /// <inheritdoc />
    public string RenderHelpPage()
    {
        // Legacy: Views/Help/Ops.cshtml is a static operations help page; it takes no model and exposes no data.
        var html = new StringBuilder();

        html.AppendLine("<!DOCTYPE html>");
        html.AppendLine("<html>");
        html.AppendLine("<head>");
        html.AppendLine("    <meta charset=\"UTF-8\" />");
        html.AppendLine("    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />");
        html.AppendLine($"    <title>{Encode(HelpPageTitle)}</title>");
        html.AppendLine($"    <link rel=\"stylesheet\" href=\"{Encode(StylesheetLink)}\" />");
        html.AppendLine("</head>");
        html.AppendLine("<body>");
        html.AppendLine("<header class=\"hero\">");
        html.AppendLine("    <p class=\"kicker\">Operator map</p>");
        html.AppendLine("    <h1>One desk, one path, no surprises.</h1>");
        html.AppendLine("    <p class=\"lede\">Every button calls a named in-process service. There is no second app and no guest portal. Use this page when you forget what happens next.</p>");
        html.AppendLine("</header>");
        html.AppendLine("<div class=\"help-grid\">");

        // Card: who sits where.
        html.AppendLine("    <article class=\"card\">");
        html.AppendLine("        <h3>Who sits where</h3>");
        html.AppendLine("        <ul>");
        html.AppendLine("            <li><strong>Admin</strong> — rooms and staff logins.</li>");
        html.AppendLine("            <li><strong>Manager</strong> — room types, rate plans, seasonal windows.</li>");
        html.AppendLine("            <li><strong>User</strong> — guests, availability, stays, check-in/out, folios.</li>");
        html.AppendLine("            <li>Hotel <strong>guests</strong> never sign in.</li>");
        html.AppendLine("        </ul>");
        html.AppendLine("    </article>");

        // Card: the stay path.
        html.AppendLine("    <article class=\"card\">");
        html.AppendLine("        <h3>The stay path</h3>");
        html.AppendLine("        <ol>");
        html.AppendLine("            <li>Find a room (FR-006).</li>");
        html.AppendLine("            <li>Hold it as PENDING (FR-008).</li>");
        html.AppendLine("            <li>Confirm (FR-009) or cancel (FR-010).</li>");
        html.AppendLine("            <li>Check in on/after arrival, room must be AVAILABLE (FR-011).</li>");
        html.AppendLine("            <li>Check out — this mints the only invoice (FR-012 / FR-013).</li>");
        html.AppendLine("            <li>Take payment ≤ remaining (FR-014). PDF reprints, never recreates (FR-015).</li>");
        html.AppendLine("        </ol>");
        html.AppendLine("    </article>");

        // Card: what "available" means. The formula is kept verbatim with its HTML entities (&lt; / &gt;) as in the legacy view.
        html.AppendLine("    <article class=\"card\">");
        html.AppendLine("        <h3>What “available” means</h3>");
        html.AppendLine("        <p>A room can be OCCUPIED tonight and still bookable next week, as long as dates do not overlap an active stay (PENDING, CONFIRMED, CHECKED_IN).</p>");
        html.AppendLine("        <pre>(existing.check_in &lt; requested.check_out)");
        html.AppendLine("AND (existing.check_out &gt; requested.check_in)</pre>");
        html.AppendLine("    </article>");

        // Card: seed walkthrough.
        html.AppendLine("    <article class=\"card\">");
        html.AppendLine("        <h3>Seed walkthrough</h3>");
        html.AppendLine("        <ol>");
        html.AppendLine("            <li>User desk → Find a room → Standard, 2026-08-22 to 24. Room 104 must not appear.</li>");
        html.AppendLine("            <li>Hold 101 for Ada with Rack Standard → PENDING.</li>");
        html.AppendLine("            <li>Confirm, then check in when business date is inside the stay.</li>");
        html.AppendLine("            <li>Check out. One invoice, night lines plus tax.</li>");
        html.AppendLine("            <li>Pay part, then the rest. Overpay 9999 — no extra payment row.</li>");
        html.AppendLine("        </ol>");
        html.AppendLine("    </article>");

        html.AppendLine("</div>");
        html.AppendLine("</body>");
        html.AppendLine("</html>");

        return html.ToString();
    }

    // NEW METHODS GO HERE
}

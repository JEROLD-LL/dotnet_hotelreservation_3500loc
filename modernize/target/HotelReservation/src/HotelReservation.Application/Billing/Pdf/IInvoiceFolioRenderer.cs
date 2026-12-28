// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Billing.Pdf;

/// <summary>
/// Contract for rendering the printable guest folio of an invoice.
/// Migrated from the legacy <c>Views/Invoices/Print.cshtml</c> view and the shared <c>Views/Home/Error.cshtml</c> error page.
/// The implementation lives in the Infrastructure layer.
/// </summary>
public interface IInvoiceFolioRenderer
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Renders the complete printable HTML guest folio of an invoice.
    /// Migrated from the legacy <c>Views/Invoices/Print.cshtml</c> view (<c>Layout = null</c>, full HTML document).
    /// </summary>
    /// <param name="detail">Invoice with its line items, payments and remaining balance.</param>
    /// <param name="reservation">Reservation the invoice belongs to, with guest, room and room type loaded.</param>
    /// <returns>The complete HTML document.</returns>
    string RenderPrintFolio(InvoiceDetailDto detail, Reservation reservation);

    /// <summary>
    /// Renders the shared HTML error page with the given message.
    /// Migrated from the legacy <c>Views/Home/Error.cshtml</c> view rendered by <c>DeskExceptionFilter</c>
    /// (<c>ViewBag.error = ex.Message</c>).
    /// </summary>
    /// <param name="message">Message of the business exception to display.</param>
    /// <returns>The complete HTML document.</returns>
    string RenderErrorPage(string message);

    /// <summary>
    /// Renders the shared HTML "wrong role" (forbidden) page.
    /// Migrated from the legacy <c>HomeController.Forbidden</c> action (<c>View("Forbidden")</c>). The page is static and exposes no data.
    /// </summary>
    /// <returns>The complete HTML document.</returns>
    string RenderForbiddenPage();

    /// <summary>
    /// Renders the static HTML operations help page (the legacy <c>Ops</c> view).
    /// Migrated from the legacy <c>HelpController.Index</c> action (<c>View("Ops")</c>, <c>[Route("help")]</c>).
    /// The page is static, takes no model and exposes no data.
    /// </summary>
    /// <returns>The complete HTML document.</returns>
    string RenderHelpPage();

    // NEW METHODS GO HERE
}

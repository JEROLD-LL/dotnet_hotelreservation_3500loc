using HotelReservation.Application.DTOs;
using System.Collections.Generic;
using System.Linq;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Requests;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.Billing;
using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.Exceptions;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging;
using System.Net;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Invoice payment endpoint (migrated from the legacy <c>HotelApiController.Pay</c> action,
/// <c>[HttpPost] [Route("api/invoices/{invoice_id:long}/payments")]</c>).
/// Invoice detail (GET) and payment (POST) endpoints of the invoice resource. The other invoice endpoints are migrated separately.
/// </summary>
[Route("api/invoices")]
public sealed class InvoicesController : ApiControllerBase
{
    /// <summary>Message of the legacy <c>ValidationException</c> raised when the invoice does not exist.</summary>
    private const string InvoiceNotFoundMessage = "Invoice not found";

    /// <summary>Error type reported for a missing invoice (HTTP 404).</summary>
    private const string NotFoundErrorType = "NotFound";

    /// <summary>Content type of the invoice PDF download (legacy <c>application/pdf</c>).</summary>
    private const string InvoicePdfContentType = "application/pdf";

    /// <summary>Download file name prefix of the invoice PDF (legacy <c>"invoice-" + invoice_id + ".pdf"</c>).</summary>
    private const string InvoicePdfFileNamePrefix = "invoice-";

    /// <summary>Download file name extension of the invoice PDF.</summary>
    private const string InvoicePdfFileExtension = ".pdf";

    /// <summary>Machine-readable error code returned for unexpected failures while listing invoices (API contract 500 body).</summary>
    private const string ListInvoicesInternalErrorCode = "INTERNAL_SERVER_ERROR";

    /// <summary>Message returned for unexpected failures while listing invoices (API contract 500 body).</summary>
    private const string ListInvoicesFailedMessage = "An unexpected error occurred.";

    // NEW CONSTANTS GO HERE

    /// <summary>Message returned for unhandled failures while recording a payment (API contract 500 body).</summary>
    private const string RecordPaymentFailedMessage = "An unexpected error occurred while recording the payment.";

    /// <summary>Message returned for unhandled failures while recording a payment.</summary>
    private const string UnexpectedErrorMessage = "An unexpected error occurred";

    /// <summary>Generic HTML body returned for unexpected failures while printing an invoice.</summary>
    private const string UnexpectedErrorHtml = "<!DOCTYPE html><html><head><meta charset=\"UTF-8\" /><title>Something went wrong · Hotel Reservation</title></head><body><p>An unexpected error occurred</p></body></html>";

    /// <summary>Error type reported for unhandled failures.</summary>
    private const string InternalServerErrorType = "InternalServerError";

    // NEW ATTRIBUTES GO HERE

    private readonly IBillingService _billingService;
    private readonly IInvoiceFolioRenderer _invoiceFolioRenderer;
    private readonly ILogger<InvoicesController> _logger;

    /// <summary>
    /// Initializes the controller with the billing use case and logger resolved through dependency injection.
    /// </summary>
    /// <param name="billingService">Invoicing and payment use case.</param>
    /// <param name="invoiceFolioRenderer">Renderer of the printable guest folio and the shared error page.</param>
    /// <param name="logger">Logger used to record unexpected failures.</param>
    public InvoicesController(
        IBillingService billingService,
        IInvoiceFolioRenderer invoiceFolioRenderer,
        ILogger<InvoicesController> logger)
    {
        _billingService = billingService ?? throw new ArgumentNullException(nameof(billingService));
        _invoiceFolioRenderer = invoiceFolioRenderer ?? throw new ArgumentNullException(nameof(invoiceFolioRenderer));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    /// <summary>
    /// Record a payment for an invoice.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>HotelApiController.Pay</c>:
    /// <c>App.Billing.RecordPayment(invoice_id, decimal.Parse(Form("amount")), Form("payment_method"))</c>, returning <c>JsonNet(payment)</c>.
    /// <c>amount</c> is parsed with <c>decimal.Parse</c> and must be greater than 0 and not exceed the remaining invoice balance.
    /// <c>payment_method</c> is trimmed by the billing rules (empty or missing defaults to CASH).
    /// The invoice must be in status UNPAID or PARTIALLY_PAID.
    /// On success the stored payment is returned with status SUCCESSFUL.
    /// Billing rule failures (ValidationException) are returned as HTTP 400 and invalid state failures (InvalidStateException) as HTTP 409.
    /// Any other unhandled error (for example a missing or non-numeric <c>amount</c>) is returned as HTTP 500.
    /// </remarks>
    /// <param name="invoiceId">Identifier of the invoice to pay (legacy route parameter <c>invoice_id</c>).</param>
    /// <param name="request">Payment form fields (<c>amount</c>, <c>payment_method</c>). Bound so the form is buffered and documented in OpenAPI;
    /// the values are read with <c>Form()</c> to keep the legacy <c>Request[]</c> lookup semantics.</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Payment recorded successfully. Returns the stored payment with status SUCCESSFUL.</response>
    /// <response code="400">Validation failure: invoice not found, invoice not UNPAID or PARTIALLY_PAID, amount not greater than 0 or amount above the remaining balance.</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access invoices.</response>
    /// <response code="409">Invalid state conflict raised as InvalidStateException during payment processing.</response>
    /// <response code="500">Unhandled server error, for example a missing or non-numeric amount.</response>
    [HttpPost("{invoice_id:long}/payments")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [Consumes("application/x-www-form-urlencoded")]
    [ProducesResponseType(StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status409Conflict)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> Pay(
        [FromRoute(Name = "invoice_id")] long invoiceId,
        [FromForm] RecordPaymentRequest request,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: Payment payment = App.Billing.RecordPayment(invoice_id, decimal.Parse(Form("amount")), Form("payment_method"));
            // decimal.Parse(null) throws ArgumentNullException for a missing amount, which is reported as HTTP 500 (unhandled, as in legacy).
            PaymentDto payment = await _billingService.RecordPaymentAsync(
                new RecordPaymentCommand(invoiceId, decimal.Parse(Form("amount")!), Form("payment_method")),
                cancellationToken);

            // Legacy: return JsonNet(payment);
            // The payment is serialized with the legacy JSON settings. paymentStatus is derived from the persisted
            // status code exactly as the legacy Payment.PaymentStatus getter did (StatusCodec.ParsePayment).
            return JsonNet(new
            {
                payment.PaymentId,
                payment.InvoiceId,
                payment.Amount,
                payment.PaymentMethod,
                payment.PaymentStatusCode,
                PaymentStatus = StatusCodec.ParsePayment(payment.PaymentStatusCode),
                payment.PaymentDate,
                payment.TransactionReference
            });
        }
        catch (ValidationException ex)
        {
            // Legacy: return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
        }
        catch (InvalidStateException ex)
        {
            // Legacy: return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
            return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
        }
        catch (Exception ex)
        {
            // Legacy: no catch for other exceptions, so the failure surfaced as an unhandled HTTP 500.
            // The migrated endpoint keeps the 500 status, logs the failure and returns the standard error body.
            _logger.LogError(ex, "Unexpected error while recording a payment for invoice {InvoiceId}.", invoiceId);
            return ApiError(HttpStatusCode.InternalServerError, InternalServerErrorType, RecordPaymentFailedMessage);
        }
    }

    /// <summary>
    /// Get invoice details (front desk): the invoice, its line items, its payments and the remaining unpaid balance.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>FrontDeskController.ShowInvoice</c> (<c>[HttpGet] [Route("invoices/{invoice_id:long}")]</c>).
    /// The invoice is looked up by identifier; when it does not exist a <c>ValidationException</c> with the message
    /// <c>Invoice not found</c> is raised and returned as HTTP 400. Otherwise the line items and payments (both ordered
    /// by identifier) and the remaining balance (<c>TotalAmount - sum(successful payments)</c>, rounded to 2 decimals) are returned.
    /// </remarks>
    /// <param name="invoiceId">Identifier of the invoice to retrieve (legacy route parameter <c>invoice_id</c>).</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Invoice found. Returns the invoice, its line items, its payments and the remaining balance.</response>
    /// <response code="400">Validation failure, for example invoice not found (message <c>Invoice not found</c>).</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access invoices.</response>
    /// <response code="500">Unhandled server error while loading the invoice, its line items, payments or the balance.</response>
    [HttpGet("{invoice_id:long}")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(InvoiceDetailResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> ShowInvoice(
        [FromRoute(Name = "invoice_id")] long invoiceId,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: invoice lookup, line items, payments and RemainingBalance run in the billing use case in the legacy order.
            InvoiceDetailDto detail = await _billingService.GetInvoiceDetailAsync(invoiceId, cancellationToken);

            // Legacy: return View("~/Views/Invoices/Detail.cshtml") with ViewBag values; the API returns the same data as JSON.
            return Ok(ToInvoiceDetailResponse(detail));
        }
        catch (Exception ex) when (ex is ValidationException || ex is InvalidStateException)
        {
            // Legacy: ValidationException("Invoice not found") is reported by CatchDesk/DeskExceptionFilter; the API returns HTTP 400.
            return BadRequest(new ApiErrorResponse(ex.GetType().Name, ex.Message));
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Unexpected error while loading invoice {InvoiceId}.", invoiceId);
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new ApiErrorResponse(InternalServerErrorType, UnexpectedErrorMessage));
        }
    }

    /// <summary>
    /// Maps the invoice detail DTO to the snake_case API response model.
    /// </summary>
    private static InvoiceDetailResponse ToInvoiceDetailResponse(InvoiceDetailDto detail)
    {
        var invoice = new InvoiceResponse(
            detail.Invoice.InvoiceId,
            detail.Invoice.ReservationId,
            detail.Invoice.InvoiceDate,
            detail.Invoice.Subtotal,
            detail.Invoice.TaxAmount,
            detail.Invoice.TotalAmount,
            detail.Invoice.InvoiceStatusCode);

        var lines = detail.Lines
            .Select(line => new InvoiceLineItemResponse(
                line.InvoiceLineItemId,
                line.InvoiceId,
                line.Description,
                line.Quantity,
                line.UnitPrice,
                line.Amount))
            .ToList();

        var payments = detail.Payments
            .Select(payment => new PaymentResponse(
                payment.PaymentId,
                payment.InvoiceId,
                payment.Amount,
                payment.PaymentMethod,
                payment.PaymentStatusCode,
                payment.PaymentDate,
                payment.TransactionReference))
            .ToList();

        return new InvoiceDetailResponse(invoice, lines, payments, detail.Remaining);
    }

    /// <summary>
    /// Print an invoice as a printer-friendly HTML guest folio.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>FrontDeskController.PrintInvoice</c> (<c>[HttpGet] [Route("invoices/{invoice_id:long}/print")]</c>).
    /// The invoice is loaded with its line items, its payments and its remaining balance in the legacy order
    /// (<c>App.Invoices.FindById</c>, <c>App.InvoiceLines.FindByInvoiceId</c>, <c>App.Payments.FindByInvoiceId</c>,
    /// <c>App.Billing.RemainingBalance</c>). A missing invoice raises <c>ValidationException("Invoice not found")</c>
    /// and the shared HTML error page is returned with HTTP 200, as the legacy <c>DeskExceptionFilter</c> did.
    /// Otherwise the legacy <c>Views/Invoices/Print.cshtml</c> guest folio is returned as <c>text/html</c>.
    /// </remarks>
    /// <param name="invoiceId">Identifier of the invoice to print (legacy route parameter <c>invoice_id</c>).</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">The printable HTML guest folio. When the invoice is not found, the shared HTML error page is returned with this status (legacy behaviour).</response>
    /// <response code="401">Authentication is required (legacy: redirect to <c>/login</c>).</response>
    /// <response code="403">The authenticated role is not allowed to access invoices (legacy: redirect to <c>/forbidden</c>).</response>
    /// <response code="500">Unexpected server error while loading the invoice, its line items, payments, balance or reservation.</response>
    [HttpGet("{invoice_id:long}/print")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [Produces("text/html")]
    [ProducesResponseType(typeof(string), StatusCodes.Status200OK, "text/html")]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(string), StatusCodes.Status500InternalServerError, "text/html")]
    public async Task<IActionResult> PrintInvoice(
        [FromRoute(Name = "invoice_id")] long invoiceId,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: invoice lookup, line items, payments and RemainingBalance (ValidationException "Invoice not found").
            InvoiceDetailDto detail = await _billingService.GetInvoiceDetailAsync(invoiceId, cancellationToken);

            // Legacy: invoice.Reservation navigation (guest, room, room type) read by the Print view.
            var reservation = await _billingService.GetInvoiceReservationAsync(detail.Invoice.ReservationId, cancellationToken);

            // Legacy: return View("~/Views/Invoices/Print.cshtml");
            return HtmlResponse(_invoiceFolioRenderer.RenderPrintFolio(detail, reservation), StatusCodes.Status200OK);
        }
        catch (Exception ex) when (ex is ValidationException || ex is InvalidStateException)
        {
            // Legacy: DeskExceptionFilter set ViewBag.error = ex.Message and rendered Views/Home/Error.cshtml with status 200.
            return HtmlResponse(_invoiceFolioRenderer.RenderErrorPage(ex.Message), StatusCodes.Status200OK);
        }
        catch (Exception ex)
        {
            // Legacy: unhandled exceptions were rethrown (server error).
            _logger.LogError(ex, "Unexpected error while printing invoice {InvoiceId}.", invoiceId);
            return HtmlResponse(UnexpectedErrorHtml, StatusCodes.Status500InternalServerError);
        }
    }

    /// <summary>
    /// Builds an HTML response with the given body and status code.
    /// </summary>
    private static ContentResult HtmlResponse(string html, int statusCode)
    {
        return new ContentResult
        {
            Content = html,
            ContentType = "text/html; charset=utf-8",
            StatusCode = statusCode
        };
    }

    /// <summary>
    /// Download the PDF for an invoice (printable guest folio, read-only).
    /// </summary>
    /// <remarks>
    /// Migrated from <c>FrontDeskController.Pdf</c> (<c>[HttpGet] [Route("invoices/{invoice_id:long}/pdf")]</c>).
    /// The endpoint reprints the existing invoice and never creates an invoice or payment.
    /// The invoice is loaded by identifier; when it does not exist the legacy <c>ValidationException</c> with the message
    /// <c>Invoice not found</c> is reported as HTTP 404. Otherwise the line items and payments (both ordered by identifier)
    /// are loaded, the PDF is generated and returned as <c>application/pdf</c> with the download name <c>invoice-{invoice_id}.pdf</c>.
    /// </remarks>
    /// <param name="invoiceId">Identifier of the invoice to download (legacy route parameter <c>invoice_id</c>).</param>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">The invoice PDF was generated and is returned as an attachment named <c>invoice-{invoice_id}.pdf</c>.</response>
    /// <response code="400">Validation failure raised by the billing rules (other than invoice not found).</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access invoices.</response>
    /// <response code="404">Invoice not found (legacy <c>ValidationException</c> with message <c>Invoice not found</c>).</response>
    /// <response code="500">The PDF could not be generated or written, or the invoice data could not be read.</response>
    [HttpGet("{invoice_id:long}/pdf")]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(byte[]), StatusCodes.Status200OK, InvoicePdfContentType)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status404NotFound)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> Pdf(
        [FromRoute(Name = "invoice_id")] long invoiceId,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: invoice lookup, line items, payments and App.Pdf.Generate run in the billing use case in the legacy order.
            byte[] pdf = await _billingService.GenerateInvoicePdfAsync(invoiceId, cancellationToken);

            // Legacy: return File(pdf, "application/pdf", "invoice-" + invoice_id + ".pdf");
            return File(
                pdf,
                InvoicePdfContentType,
                InvoicePdfFileNamePrefix + invoiceId + InvoicePdfFileExtension);
        }
        catch (ValidationException ex) when (string.Equals(ex.Message, InvoiceNotFoundMessage, StringComparison.Ordinal))
        {
            // Legacy: ValidationException("Invoice not found") is reported as HTTP 404 by this endpoint contract.
            return NotFound(new ApiErrorResponse(NotFoundErrorType, ex.Message));
        }
        catch (ValidationException ex)
        {
            // Legacy: any other ValidationException is reported by DeskExceptionFilter; the API returns HTTP 400.
            return BadRequest(new ApiErrorResponse(ex.GetType().Name, ex.Message));
        }
        catch (InvalidOperationException ex)
        {
            // Legacy: InvalidOperationException "Could not write invoice PDF" from the PDF generator is rethrown (server error).
            _logger.LogError(ex, "Could not write the PDF of invoice {InvoiceId}.", invoiceId);
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new ApiErrorResponse(InternalServerErrorType, ex.Message));
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Unexpected error while generating the PDF for invoice {InvoiceId}.", invoiceId);
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new ApiErrorResponse(InternalServerErrorType, UnexpectedErrorMessage));
        }
    }

    /// <summary>
    /// List all invoices with their remaining balance (staff).
    /// </summary>
    /// <remarks>
    /// Migrated from <c>InvoiceListController.List</c> (<c>[HttpGet] [Route("invoices")]</c>): every invoice is loaded
    /// ordered by invoice identifier descending, and for each invoice the remaining balance (<c>TotalAmount</c> minus the sum of
    /// SUCCESSFUL payments, rounded to 2 decimals) is calculated. The legacy action rendered the <c>~/Views/Invoices/Index.cshtml</c>
    /// view; the API returns the same rows as JSON. An empty array is returned when no invoice exists.
    /// </remarks>
    /// <param name="cancellationToken">Token used to cancel the request.</param>
    /// <response code="200">Invoices retrieved successfully, ordered by invoiceId descending. The array is empty when no invoices exist.</response>
    /// <response code="401">Authentication is required.</response>
    /// <response code="403">The authenticated role is not allowed to access invoices.</response>
    /// <response code="500">Unhandled server error while loading invoices or calculating balances.</response>
    [HttpGet]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(IReadOnlyList<InvoiceRowResponse>), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(InvoiceListErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> ListInvoices(CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: invoices = App.Invoices.FindAll(); each invoice gets App.Billing.RemainingBalance(invoice); ViewBag.rows = rows.
            IReadOnlyList<InvoiceRowDto> rows = await _billingService.ListInvoiceRowsAsync(cancellationToken);

            // Legacy: return View("~/Views/Invoices/Index.cshtml"); the API returns the same rows as JSON.
            return Ok(rows.Select(ToInvoiceRowResponse).ToList());
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Unexpected error while listing invoices.");
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new InvoiceListErrorResponse(ListInvoicesInternalErrorCode, ListInvoicesFailedMessage));
        }
    }

    /// <summary>
    /// Maps one invoice list row DTO to the invoice list row API response model.
    /// </summary>
    private static InvoiceRowResponse ToInvoiceRowResponse(InvoiceRowDto row)
    {
        var invoice = new InvoiceSummaryResponse(
            row.Invoice.InvoiceId,
            row.Invoice.ReservationId,
            row.Invoice.InvoiceDate,
            row.Invoice.Subtotal,
            row.Invoice.TaxAmount,
            row.Invoice.TotalAmount,
            row.Invoice.InvoiceStatusCode);

        return new InvoiceRowResponse(invoice, row.Remaining);
    }

    // NEW METHODS GO HERE
}

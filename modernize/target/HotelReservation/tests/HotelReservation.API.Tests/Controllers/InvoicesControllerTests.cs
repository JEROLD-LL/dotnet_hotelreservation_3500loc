using HotelReservation.API.Models.Requests;
using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.API.Models.Responses;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.Billing;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Domain.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class InvoicesControllerTests
{
    private readonly FakeBillingService _billing = new();

    private InvoicesController Create(IDictionary<string, string>? form = null) =>
        ControllerTestSupport.Attach(
            new InvoicesController(_billing, new FakeFolioRenderer(), NullLogger<InvoicesController>.Instance),
            form: form ?? new Dictionary<string, string>());

    private static InvoiceDetailDto Detail() => new(
        new InvoiceDto(5, 9, new DateOnly(2025, 6, 13), 300m, 30m, 330m, "PARTIALLY_PAID"),
        new List<InvoiceLineItemDto> { new(1, 5, "Room", 3, 100m, 300m) },
        new List<PaymentDto> { new(2, 5, 100m, "CARD", "SUCCESSFUL", new DateTime(2025, 6, 13, 10, 0, 0), "PAY-1") },
        230m);

    [Fact]
    public void Constructor_NullDependencies_Throw()
    {
        var logger = NullLogger<InvoicesController>.Instance;
        Assert.Throws<ArgumentNullException>(() => new InvoicesController(null!, new FakeFolioRenderer(), logger));
        Assert.Throws<ArgumentNullException>(() => new InvoicesController(_billing, null!, logger));
        Assert.Throws<ArgumentNullException>(() => new InvoicesController(_billing, new FakeFolioRenderer(), null!));
    }

    // ---- Pay

    [Fact]
    public async Task Pay_ValidForm_RecordsPaymentAndReturnsPaymentJson()
    {
        RecordPaymentCommand? command = null;
        _billing.Pay = c =>
        {
            command = c;
            return Task.FromResult(new PaymentDto(9, c.InvoiceId, c.Amount, c.PaymentMethod!, "SUCCESSFUL", new DateTime(2025, 6, 13), "PAY-ABC"));
        };
        var controller = Create(new Dictionary<string, string> { ["amount"] = "25.50", ["payment_method"] = "CARD" });

        var json = ControllerTestSupport.Json(await controller.Pay(5, new RecordPaymentRequest(), CancellationToken.None));

        Assert.Equal(new RecordPaymentCommand(5, 25.50m, "CARD"), command);
        Assert.Equal(9, json.GetProperty("paymentId").GetInt64());
        Assert.Equal(25.50m, json.GetProperty("amount").GetDecimal());
        Assert.Equal("SUCCESSFUL", json.GetProperty("paymentStatusCode").GetString());
        Assert.Equal("SUCCESSFUL", json.GetProperty("paymentStatus").GetString());
        Assert.Equal("2025-06-13", json.GetProperty("paymentDate").GetString());
        Assert.Equal("PAY-ABC", json.GetProperty("transactionReference").GetString());
    }

    [Fact]
    public async Task Pay_ValidationFailure_Returns400()
    {
        _billing.Pay = _ => throw new ValidationException("amount exceeds remaining balance 10.00");
        var controller = Create(new Dictionary<string, string> { ["amount"] = "50" });

        var json = ControllerTestSupport.Json(await controller.Pay(5, new RecordPaymentRequest(), CancellationToken.None));

        Assert.Equal(400, controller.Response.StatusCode);
        Assert.Equal("ValidationException", json.GetProperty("error").GetString());
        Assert.Equal("amount exceeds remaining balance 10.00", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task Pay_InvalidState_Returns409()
    {
        _billing.Pay = _ => throw new InvalidStateException("invoice closed");
        var controller = Create(new Dictionary<string, string> { ["amount"] = "50" });

        var json = ControllerTestSupport.Json(await controller.Pay(5, new RecordPaymentRequest(), CancellationToken.None));

        Assert.Equal(409, controller.Response.StatusCode);
        Assert.Equal("InvalidStateException", json.GetProperty("error").GetString());
    }

    [Theory]
    [InlineData(null)]
    [InlineData("abc")]
    public async Task Pay_MissingOrNonNumericAmount_Returns500WithGenericBody(string? amount)
    {
        var form = new Dictionary<string, string>();
        if (amount is not null)
        {
            form["amount"] = amount;
        }

        var controller = Create(form);

        var json = ControllerTestSupport.Json(await controller.Pay(5, new RecordPaymentRequest(), CancellationToken.None));

        Assert.Equal(500, controller.Response.StatusCode);
        Assert.Equal("InternalServerError", json.GetProperty("error").GetString());
    }

    // ---- ShowInvoice

    [Fact]
    public async Task ShowInvoice_Existing_ReturnsMappedDetail()
    {
        _billing.Detail = _ => Task.FromResult(Detail());

        var result = await Create().ShowInvoice(5, CancellationToken.None);

        var body = Assert.IsType<InvoiceDetailResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Equal(5, body.Invoice.InvoiceId);
        Assert.Equal("PARTIALLY_PAID", body.Invoice.InvoiceStatus);
        Assert.Single(body.Lines);
        Assert.Equal("PAY-1", Assert.Single(body.Payments).TransactionReference);
        Assert.Equal(230m, body.Remaining);
    }

    [Fact]
    public async Task ShowInvoice_NotFound_Returns400WithExceptionTypeName()
    {
        _billing.Detail = _ => throw new ValidationException("Invoice not found");

        var result = await Create().ShowInvoice(5, CancellationToken.None);

        var error = Assert.IsType<ApiErrorResponse>(Assert.IsType<BadRequestObjectResult>(result).Value);
        Assert.Equal("ValidationException", error.Error);
        Assert.Equal("Invoice not found", error.Message);
    }

    [Fact]
    public async Task ShowInvoice_UnexpectedFailure_Returns500()
    {
        _billing.Detail = _ => throw new InvalidOperationException("boom");

        var result = await Create().ShowInvoice(5, CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        Assert.Equal("InternalServerError", ((ApiErrorResponse)obj.Value!).Error);
    }

    // ---- PrintInvoice

    [Fact]
    public async Task PrintInvoice_Existing_ReturnsRenderedFolioHtml()
    {
        _billing.Detail = _ => Task.FromResult(Detail());
        _billing.InvoiceReservation = id => Task.FromResult(new Reservation { ReservationId = id });

        var result = await Create().PrintInvoice(5, CancellationToken.None);

        var content = Assert.IsType<ContentResult>(result);
        Assert.Equal("FOLIO:5:9", content.Content);
        Assert.Equal(200, content.StatusCode);
        Assert.Equal("text/html; charset=utf-8", content.ContentType);
    }

    [Fact]
    public async Task PrintInvoice_BusinessError_RendersErrorPageWithStatus200()
    {
        _billing.Detail = _ => throw new ValidationException("Invoice not found");

        var content = Assert.IsType<ContentResult>(await Create().PrintInvoice(5, CancellationToken.None));

        Assert.Equal("ERROR:Invoice not found", content.Content);
        Assert.Equal(200, content.StatusCode);
    }

    [Fact]
    public async Task PrintInvoice_UnexpectedFailure_Returns500Html()
    {
        _billing.Detail = _ => Task.FromResult(Detail());
        _billing.InvoiceReservation = _ => throw new InvalidOperationException("Reservation 9 of the invoice does not exist.");

        var content = Assert.IsType<ContentResult>(await Create().PrintInvoice(5, CancellationToken.None));

        Assert.Equal(500, content.StatusCode);
        Assert.Contains("An unexpected error occurred", content.Content);
        Assert.DoesNotContain("Reservation 9", content.Content);
    }

    // ---- Pdf

    [Fact]
    public async Task Pdf_Existing_ReturnsPdfFileNamedAfterInvoice()
    {
        _billing.Pdf = _ => Task.FromResult(new byte[] { 37, 80, 68, 70 });

        var result = await Create().Pdf(5, CancellationToken.None);

        var file = Assert.IsType<FileContentResult>(result);
        Assert.Equal("application/pdf", file.ContentType);
        Assert.Equal("invoice-5.pdf", file.FileDownloadName);
        Assert.Equal(new byte[] { 37, 80, 68, 70 }, file.FileContents);
    }

    [Fact]
    public async Task Pdf_InvoiceNotFound_Returns404()
    {
        _billing.Pdf = _ => throw new ValidationException("Invoice not found");

        var result = await Create().Pdf(5, CancellationToken.None);

        var error = Assert.IsType<ApiErrorResponse>(Assert.IsType<NotFoundObjectResult>(result).Value);
        Assert.Equal("NotFound", error.Error);
    }

    [Fact]
    public async Task Pdf_OtherValidationError_Returns400()
    {
        _billing.Pdf = _ => throw new ValidationException("something else");

        var result = await Create().Pdf(5, CancellationToken.None);

        Assert.IsType<BadRequestObjectResult>(result);
    }

    [Fact]
    public async Task Pdf_GeneratorFailure_Returns500WithGeneratorMessage()
    {
        _billing.Pdf = _ => throw new InvalidOperationException("Could not write invoice PDF");

        var result = await Create().Pdf(5, CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        Assert.Equal("Could not write invoice PDF", ((ApiErrorResponse)obj.Value!).Message);
    }

    [Fact]
    public async Task Pdf_UnexpectedFailure_Returns500GenericMessage()
    {
        _billing.Pdf = _ => throw new NullReferenceException();

        var result = await Create().Pdf(5, CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal("An unexpected error occurred", ((ApiErrorResponse)obj.Value!).Message);
    }

    [Fact]
    public void Metadata_AllActionsRequireUserRole()
    {
        foreach (var name in new[] { nameof(InvoicesController.Pay), nameof(InvoicesController.ShowInvoice), nameof(InvoicesController.PrintInvoice), nameof(InvoicesController.Pdf) })
        {
            Assert.Equal("USER", typeof(InvoicesController).GetMethod(name)!.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        }
    }
}

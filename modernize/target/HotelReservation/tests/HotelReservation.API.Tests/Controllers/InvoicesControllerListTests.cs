using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.API.Models.Responses;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.DTOs;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class InvoicesControllerListTests
{
    private readonly FakeBillingService _billing = new();
    private readonly CapturingLogger _logger = new();

    private InvoicesController Create() =>
        ControllerTestSupport.Attach(
            new InvoicesController(_billing, new FakeFolioRenderer(), _logger),
            form: new Dictionary<string, string>());

    private static InvoiceRowDto Row(long id, decimal total, decimal remaining, string status = "UNPAID") =>
        new(new InvoiceDto(id, id + 100, new DateOnly(2025, 6, 13), total - 10m, 10m, total, status), remaining);

    [Fact]
    public async Task ListInvoices_NoInvoices_ReturnsOkWithEmptyArray()
    {
        _billing.ListRows = () => Task.FromResult<IReadOnlyList<InvoiceRowDto>>(new List<InvoiceRowDto>());

        var result = await Create().ListInvoices(CancellationToken.None);

        var body = Assert.IsAssignableFrom<IReadOnlyList<InvoiceRowResponse>>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Empty(body);
    }

    [Fact]
    public async Task ListInvoices_DefaultFake_ReturnsOkWithEmptyArray()
    {
        var result = await Create().ListInvoices(CancellationToken.None);

        Assert.Empty(Assert.IsAssignableFrom<IReadOnlyList<InvoiceRowResponse>>(Assert.IsType<OkObjectResult>(result).Value));
    }

    [Fact]
    public async Task ListInvoices_Rows_MapsEveryFieldAndKeepsOrder()
    {
        _billing.ListRows = () => Task.FromResult<IReadOnlyList<InvoiceRowDto>>(new List<InvoiceRowDto>
        {
            Row(9, 330m, 230m, "PARTIALLY_PAID"),
            Row(4, 100m, 0m, "PAID"),
        });

        var result = await Create().ListInvoices(CancellationToken.None);

        var ok = Assert.IsType<OkObjectResult>(result);
        var body = Assert.IsAssignableFrom<IReadOnlyList<InvoiceRowResponse>>(ok.Value);
        Assert.Equal(2, body.Count);

        var first = body[0];
        Assert.Equal(9, first.Invoice.InvoiceId);
        Assert.Equal(109, first.Invoice.ReservationId);
        Assert.Equal(new DateOnly(2025, 6, 13), first.Invoice.InvoiceDate);
        Assert.Equal(320m, first.Invoice.Subtotal);
        Assert.Equal(10m, first.Invoice.TaxAmount);
        Assert.Equal(330m, first.Invoice.TotalAmount);
        Assert.Equal("PARTIALLY_PAID", first.Invoice.InvoiceStatus);
        Assert.Equal(230m, first.Remaining);

        Assert.Equal(4, body[1].Invoice.InvoiceId);
        Assert.Equal("PAID", body[1].Invoice.InvoiceStatus);
        Assert.Equal(0m, body[1].Remaining);
    }

    [Fact]
    public async Task ListInvoices_Failure_Returns500WithContractErrorBody()
    {
        _billing.ListRows = () => throw new InvalidOperationException("db down");

        var result = await Create().ListInvoices(CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        var error = Assert.IsType<InvoiceListErrorResponse>(obj.Value);
        Assert.Equal("INTERNAL_SERVER_ERROR", error.Code);
        Assert.Equal("An unexpected error occurred.", error.Message);
        Assert.DoesNotContain("db down", error.Message);
    }

    [Fact]
    public async Task ListInvoices_FaultedTask_Returns500AndLogsError()
    {
        _billing.ListRows = () => Task.FromException<IReadOnlyList<InvoiceRowDto>>(new TimeoutException("slow"));

        var result = await Create().ListInvoices(CancellationToken.None);

        Assert.Equal(500, Assert.IsType<ObjectResult>(result).StatusCode);
        Assert.Contains(_logger.Entries, e => e.Level == LogLevel.Error && e.Exception is TimeoutException);
    }

    [Fact]
    public async Task ListInvoices_Success_LogsNothing()
    {
        await Create().ListInvoices(CancellationToken.None);

        Assert.Empty(_logger.Entries);
    }

    [Fact]
    public void ListInvoices_Metadata_IsHttpGetOnCollectionRootRequiringUserRole()
    {
        var method = typeof(InvoicesController).GetMethod(nameof(InvoicesController.ListInvoices))!;

        var get = method.GetCustomAttribute<HttpGetAttribute>();
        Assert.NotNull(get);
        Assert.True(string.IsNullOrEmpty(get!.Template));
        Assert.Equal("USER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.Equal("api/invoices", typeof(InvoicesController).GetCustomAttribute<RouteAttribute>()!.Template);
    }

    [Fact]
    public void ListInvoices_Metadata_DeclaresContractResponseTypes()
    {
        var method = typeof(InvoicesController).GetMethod(nameof(InvoicesController.ListInvoices))!;
        var produced = method.GetCustomAttributes<ProducesResponseTypeAttribute>().ToDictionary(a => a.StatusCode, a => a.Type);

        Assert.Equal(typeof(IReadOnlyList<InvoiceRowResponse>), produced[StatusCodes.Status200OK]);
        Assert.Equal(typeof(InvoiceListErrorResponse), produced[StatusCodes.Status500InternalServerError]);
        Assert.Contains(StatusCodes.Status401Unauthorized, produced.Keys);
        Assert.Contains(StatusCodes.Status403Forbidden, produced.Keys);
    }

    [Fact]
    public void ListInvoices_Signature_TakesOnlyCancellationToken()
    {
        var method = typeof(InvoicesController).GetMethod(nameof(InvoicesController.ListInvoices))!;

        var parameter = Assert.Single(method.GetParameters());
        Assert.Equal(typeof(CancellationToken), parameter.ParameterType);
        Assert.Equal(typeof(Task<IActionResult>), method.ReturnType);
    }

    private sealed class CapturingLogger : ILogger<InvoicesController>
    {
        public List<(LogLevel Level, Exception? Exception)> Entries { get; } = new();

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => NullScope.Instance;

        public bool IsEnabled(LogLevel logLevel) => true;

        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter) =>
            Entries.Add((logLevel, exception));

        private sealed class NullScope : IDisposable
        {
            public static readonly NullScope Instance = new();

            public void Dispose()
            {
            }
        }
    }
}

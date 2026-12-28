using HotelReservation.Application.Billing;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.Billing;

public sealed class BillingServiceListInvoiceRowsTests
{
    private readonly FakeInvoiceWriteRepository _invoices = new();
    private readonly FakePaymentRepository _payments = new();
    private readonly FakeInvoiceLineItemReadRepository _lines = new();
    private readonly FakeInvoiceReadRepository _invoiceRead = new();
    private readonly FakeReservationReadRepository _reservations = new();
    private readonly FakeInvoicePdfGenerator _pdf = new();
    private readonly FakeUnitOfWork _uow = new();
    private readonly RecordingAuditLog _audit = new();
    private readonly BillingService _service;

    public BillingServiceListInvoiceRowsTests()
    {
        _service = new BillingService(_invoices, _payments, _payments, _lines, _invoiceRead, _uow, _audit, _reservations, _pdf, new FakePricingEngine(), new FakeBusinessDateService());
    }

    private Invoice Seed(long id, decimal total, string status = "UNPAID", decimal subtotal = 0m, decimal tax = 0m)
    {
        var invoice = new Invoice
        {
            InvoiceId = id,
            ReservationId = id + 100,
            InvoiceDate = new DateTime(2025, 6, 13, 14, 30, 0),
            Subtotal = subtotal,
            TaxAmount = tax,
            TotalAmount = total,
            InvoiceStatusCode = status,
        };
        _invoiceRead.ByReservation[invoice.ReservationId] = invoice;
        return invoice;
    }

    private void Pay(long invoiceId, decimal amount, PaymentStatus status = PaymentStatus.SUCCESSFUL) =>
        _payments.Payments.Add(new Payment
        {
            PaymentId = _payments.Payments.Count + 1,
            InvoiceId = invoiceId,
            Amount = amount,
            PaymentStatusCode = StatusCodec.Code(status),
            PaymentMethod = "CASH",
        });

    [Fact]
    public async Task ListInvoiceRows_NoInvoices_ReturnsEmptyList()
    {
        var rows = await _service.ListInvoiceRowsAsync(CancellationToken.None);

        Assert.NotNull(rows);
        Assert.Empty(rows);
    }

    [Fact]
    public async Task ListInvoiceRows_MapsInvoiceToDtoWithDateOnly()
    {
        Seed(7, 330m, "PARTIALLY_PAID", subtotal: 300m, tax: 30m);

        var row = Assert.Single(await _service.ListInvoiceRowsAsync(CancellationToken.None));

        Assert.Equal(new InvoiceDto(7, 107, new DateOnly(2025, 6, 13), 300m, 30m, 330m, "PARTIALLY_PAID"), row.Invoice);
    }

    [Fact]
    public async Task ListInvoiceRows_NoPayments_RemainingEqualsTotal()
    {
        Seed(1, 150m);

        var row = Assert.Single(await _service.ListInvoiceRowsAsync(CancellationToken.None));

        Assert.Equal(150m, row.Remaining);
    }

    [Fact]
    public async Task ListInvoiceRows_OnlySuccessfulPaymentsReduceRemaining()
    {
        Seed(1, 100m);
        Pay(1, 30m);
        Pay(1, 20m, PaymentStatus.FAILED);
        Pay(1, 10m, PaymentStatus.REFUNDED);
        Pay(1, 5m, PaymentStatus.PENDING);

        var row = Assert.Single(await _service.ListInvoiceRowsAsync(CancellationToken.None));

        Assert.Equal(70m, row.Remaining);
    }

    [Fact]
    public async Task ListInvoiceRows_CalculatesRemainingPerInvoice()
    {
        Seed(1, 100m);
        Seed(2, 200m);
        Seed(3, 50m, "PAID");
        Pay(1, 40m);
        Pay(2, 200m);
        Pay(3, 50m);

        var rows = await _service.ListInvoiceRowsAsync(CancellationToken.None);

        Assert.Equal(3, rows.Count);
        Assert.Equal(60m, rows.Single(r => r.Invoice.InvoiceId == 1).Remaining);
        Assert.Equal(0m, rows.Single(r => r.Invoice.InvoiceId == 2).Remaining);
        Assert.Equal(0m, rows.Single(r => r.Invoice.InvoiceId == 3).Remaining);
    }

    [Fact]
    public async Task ListInvoiceRows_PreservesRepositoryOrder()
    {
        var order = new[] { 9L, 5L, 2L };
        foreach (var id in order)
        {
            Seed(id, 10m);
        }

        var rows = await _service.ListInvoiceRowsAsync(CancellationToken.None);

        Assert.Equal(order, rows.Select(r => r.Invoice.InvoiceId).ToArray());
    }

    [Fact]
    public async Task ListInvoiceRows_RemainingRoundedToTwoDecimals()
    {
        Seed(1, 10.005m);

        var row = Assert.Single(await _service.ListInvoiceRowsAsync(CancellationToken.None));

        Assert.Equal(10.01m, row.Remaining);
    }

    [Fact]
    public async Task ListInvoiceRows_RepositoryFailure_Propagates()
    {
        var service = new BillingService(_invoices, _payments, _payments, _lines, new ThrowingInvoiceReadRepository(), _uow, _audit, _reservations, _pdf, new FakePricingEngine(), new FakeBusinessDateService());

        await Assert.ThrowsAsync<InvalidOperationException>(() => service.ListInvoiceRowsAsync(CancellationToken.None));
    }

    private sealed class ThrowingInvoiceReadRepository : IInvoiceReadRepository
    {
        public Task<bool> ExistsByReservationIdAsync(long reservationId, CancellationToken cancellationToken) =>
            throw new InvalidOperationException("db down");

        public Task<List<Invoice>> FindAllAsync(CancellationToken cancellationToken) =>
            throw new InvalidOperationException("db down");

        public Task<Invoice?> FindByReservationIdAsync(long reservationId, CancellationToken cancellationToken) =>
            throw new InvalidOperationException("db down");
    }
}

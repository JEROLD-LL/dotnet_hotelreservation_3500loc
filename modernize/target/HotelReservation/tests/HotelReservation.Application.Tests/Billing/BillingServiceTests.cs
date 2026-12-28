using HotelReservation.Application.Billing;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.Billing;

public sealed class BillingServiceTests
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

    public BillingServiceTests()
    {
        _service = new BillingService(_invoices, _payments, _payments, _lines, _invoiceRead, _uow, _audit, _reservations, _pdf, new FakePricingEngine(), new FakeBusinessDateService());
    }

    private Invoice SeedInvoice(decimal total = 100m, string status = "UNPAID", long id = 1)
    {
        var invoice = new Invoice { InvoiceId = id, ReservationId = 9, TotalAmount = total, InvoiceStatusCode = status, InvoiceDate = new DateTime(2025, 6, 13) };
        _invoices.Store[id] = invoice;
        return invoice;
    }

    private void SeedPayment(decimal amount, PaymentStatus status = PaymentStatus.SUCCESSFUL, long invoiceId = 1) =>
        _payments.Payments.Add(new Payment { PaymentId = _payments.Payments.Count + 1, InvoiceId = invoiceId, Amount = amount, PaymentStatusCode = StatusCodec.Code(status), PaymentMethod = "CASH" });

    [Fact]
    public void Constructor_NullDependency_Throws()
    {
        Assert.Throws<ArgumentNullException>(() =>
            new BillingService(null!, _payments, _payments, _lines, _invoiceRead, _uow, _audit, _reservations, _pdf, new FakePricingEngine(), new FakeBusinessDateService()));
        Assert.Throws<ArgumentNullException>(() =>
            new BillingService(_invoices, _payments, _payments, _lines, _invoiceRead, _uow, _audit, _reservations, null!, new FakePricingEngine(), new FakeBusinessDateService()));
    }

    // ---- RemainingBalance

    [Fact]
    public async Task RemainingBalance_NoPayments_ReturnsTotal()
    {
        var invoice = SeedInvoice(150m);

        Assert.Equal(150m, await _service.RemainingBalanceAsync(invoice, CancellationToken.None));
    }

    [Fact]
    public async Task RemainingBalance_OnlySuccessfulPaymentsCount()
    {
        var invoice = SeedInvoice(100m);
        SeedPayment(30m);
        SeedPayment(20m, PaymentStatus.FAILED);
        SeedPayment(10m, PaymentStatus.REFUNDED);
        SeedPayment(5m, PaymentStatus.PENDING);

        Assert.Equal(70m, await _service.RemainingBalanceAsync(invoice, CancellationToken.None));
    }

    [Fact]
    public async Task RemainingBalance_PaymentsOnOtherInvoicesIgnored()
    {
        var invoice = SeedInvoice(100m);
        SeedPayment(60m, invoiceId: 2);

        Assert.Equal(100m, await _service.RemainingBalanceAsync(invoice, CancellationToken.None));
    }

    [Fact]
    public async Task RemainingBalance_ResultRoundedToTwoDecimals()
    {
        var invoice = SeedInvoice(10.005m);

        Assert.Equal(10.01m, await _service.RemainingBalanceAsync(invoice, CancellationToken.None));
    }

    [Fact]
    public async Task RemainingBalance_NullInvoice_Throws()
    {
        await Assert.ThrowsAsync<ArgumentNullException>(() => _service.RemainingBalanceAsync(null!, CancellationToken.None));
    }

    // ---- RecordPayment

    [Fact]
    public async Task RecordPayment_PartialAmount_MarksInvoicePartiallyPaid()
    {
        var invoice = SeedInvoice(100m);

        var dto = await _service.RecordPaymentAsync(new RecordPaymentCommand(1, 40m, "CARD"), CancellationToken.None);

        Assert.Equal("PARTIALLY_PAID", invoice.InvoiceStatusCode);
        Assert.Same(invoice, _invoices.Saved);
        Assert.Equal(40m, dto.Amount);
        Assert.Equal("CARD", dto.PaymentMethod);
        Assert.Equal("SUCCESSFUL", dto.PaymentStatusCode);
        Assert.Equal(1, dto.InvoiceId);
        Assert.Equal(900, dto.PaymentId);
    }

    [Fact]
    public async Task RecordPayment_FullRemainingAmount_MarksInvoicePaid()
    {
        var invoice = SeedInvoice(100m);

        await _service.RecordPaymentAsync(new RecordPaymentCommand(1, 100m, "CARD"), CancellationToken.None);

        Assert.Equal("PAID", invoice.InvoiceStatusCode);
    }

    [Fact]
    public async Task RecordPayment_SecondPaymentSettlingBalance_MarksInvoicePaid()
    {
        var invoice = SeedInvoice(100m, "PARTIALLY_PAID");
        SeedPayment(60m);

        await _service.RecordPaymentAsync(new RecordPaymentCommand(1, 40m, null), CancellationToken.None);

        Assert.Equal("PAID", invoice.InvoiceStatusCode);
    }

    [Fact]
    public async Task RecordPayment_AmountAboveRemaining_ThrowsAndDoesNotSave()
    {
        SeedInvoice(100m);
        SeedPayment(60m);

        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.RecordPaymentAsync(new RecordPaymentCommand(1, 40.01m, "CASH"), CancellationToken.None));

        Assert.Equal("amount exceeds remaining balance 40.00", ex.Message);
        Assert.Null(_invoices.Saved);
        Assert.Equal(0, _uow.Scope!.CommitCount);
    }

    [Fact]
    public async Task RecordPayment_BlankMethod_DefaultsToCash()
    {
        SeedInvoice(100m);

        var dto = await _service.RecordPaymentAsync(new RecordPaymentCommand(1, 10m, "  "), CancellationToken.None);

        Assert.Equal("CASH", dto.PaymentMethod);
    }

    [Fact]
    public async Task RecordPayment_AmountRounded_ToTwoDecimals()
    {
        SeedInvoice(100m);

        var dto = await _service.RecordPaymentAsync(new RecordPaymentCommand(1, 10.005m, "CASH"), CancellationToken.None);

        Assert.Equal(10.01m, dto.Amount);
    }

    [Fact]
    public async Task RecordPayment_Success_GeneratesTransactionReferenceAuditsAndCommits()
    {
        SeedInvoice(100m);

        var dto = await _service.RecordPaymentAsync(new RecordPaymentCommand(1, 25m, "CASH"), CancellationToken.None);

        Assert.StartsWith("PAY-", dto.TransactionReference);
        Assert.Equal(16, dto.TransactionReference.Length);
        Assert.Equal(new[] { "payment:1:900:25.00" }, _audit.Entries);
        Assert.Equal(1, _uow.Scope!.CommitCount);
    }

    [Fact]
    public async Task RecordPayment_InvoiceMissing_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.RecordPaymentAsync(new RecordPaymentCommand(42, 10m, "CASH"), CancellationToken.None));

        Assert.Equal("Invoice not found: 42", ex.Message);
    }

    [Theory]
    [InlineData("PAID")]
    [InlineData("CANCELLED")]
    public async Task RecordPayment_InvoiceNotPayable_Throws(string status)
    {
        SeedInvoice(100m, status);

        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.RecordPaymentAsync(new RecordPaymentCommand(1, 10m, "CASH"), CancellationToken.None));

        Assert.Equal("recordPayment requires UNPAID or PARTIALLY_PAID, found " + status, ex.Message);
        Assert.Null(_payments.Saved);
    }

    [Theory]
    [InlineData(0)]
    [InlineData(-1)]
    public async Task RecordPayment_NonPositiveAmount_Throws(int amount)
    {
        SeedInvoice(100m);

        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.RecordPaymentAsync(new RecordPaymentCommand(1, amount, "CASH"), CancellationToken.None));

        Assert.Equal("amount must be greater than 0", ex.Message);
    }

    [Fact]
    public async Task RecordPayment_NullCommand_Throws()
    {
        await Assert.ThrowsAsync<ArgumentNullException>(() => _service.RecordPaymentAsync(null!, CancellationToken.None));
    }

    // ---- reads

    [Fact]
    public async Task FindByInvoiceId_MapsLineItemsToDtos()
    {
        _lines.Items.Add(new InvoiceLineItem { InvoiceLineItemId = 1, InvoiceId = 1, Description = "Room", Quantity = 3, UnitPrice = 100m, Amount = 300m });
        _lines.Items.Add(new InvoiceLineItem { InvoiceLineItemId = 2, InvoiceId = 2, Description = "Other" });

        var result = await _service.FindByInvoiceIdAsync(1, CancellationToken.None);

        var dto = Assert.Single(result);
        Assert.Equal("Room", dto.Description);
        Assert.Equal(300m, dto.Amount);
    }

    [Fact]
    public async Task FindPaymentsByInvoiceId_MapsPaymentsToDtos()
    {
        SeedPayment(10m);
        SeedPayment(5m, invoiceId: 2);

        var result = await _service.FindPaymentsByInvoiceIdAsync(1, CancellationToken.None);

        Assert.Equal(10m, Assert.Single(result).Amount);
    }

    [Fact]
    public async Task FindByInvoiceIdAndPaymentStatus_FiltersByStatus()
    {
        SeedPayment(10m);
        SeedPayment(5m, PaymentStatus.FAILED);

        var result = await _service.FindByInvoiceIdAndPaymentStatusAsync(1, PaymentStatus.FAILED, CancellationToken.None);

        Assert.Equal(5m, Assert.Single(result).Amount);
    }

    [Fact]
    public async Task GetInvoiceDetail_Existing_AggregatesLinesPaymentsAndRemaining()
    {
        SeedInvoice(100m, "PARTIALLY_PAID");
        SeedPayment(30m);
        _lines.Items.Add(new InvoiceLineItem { InvoiceLineItemId = 1, InvoiceId = 1, Description = "Room" });

        var detail = await _service.GetInvoiceDetailAsync(1, CancellationToken.None);

        Assert.Equal(1, detail.Invoice.InvoiceId);
        Assert.Equal("PARTIALLY_PAID", detail.Invoice.InvoiceStatusCode);
        Assert.Single(detail.Lines);
        Assert.Single(detail.Payments);
        Assert.Equal(70m, detail.Remaining);
    }

    [Fact]
    public async Task GetInvoiceDetail_Missing_ThrowsInvoiceNotFound()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.GetInvoiceDetailAsync(5, CancellationToken.None));

        Assert.Equal("Invoice not found", ex.Message);
    }

    [Fact]
    public async Task FindByReservationId_ReturnsInvoiceFromReadRepository()
    {
        var invoice = new Invoice { InvoiceId = 3 };
        _invoiceRead.ByReservation[9] = invoice;

        Assert.Same(invoice, await _service.FindByReservationIdAsync(9, CancellationToken.None));
        Assert.Null(await _service.FindByReservationIdAsync(10, CancellationToken.None));
    }

    [Fact]
    public async Task GetInvoiceReservation_Existing_ReturnsReservation()
    {
        var reservation = new Reservation { ReservationId = 9 };
        _reservations.Store[9] = reservation;

        Assert.Same(reservation, await _service.GetInvoiceReservationAsync(9, CancellationToken.None));
    }

    [Fact]
    public async Task GetInvoiceReservation_Missing_ThrowsInvalidOperation()
    {
        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() => _service.GetInvoiceReservationAsync(9, CancellationToken.None));

        Assert.Equal("Reservation 9 of the invoice does not exist.", ex.Message);
    }

    // ---- pdf

    [Fact]
    public async Task GenerateInvoicePdf_Existing_PassesInvoiceLinesAndPaymentsToGenerator()
    {
        var invoice = SeedInvoice(100m);
        _lines.Items.Add(new InvoiceLineItem { InvoiceId = 1 });
        _lines.Items.Add(new InvoiceLineItem { InvoiceId = 1 });
        SeedPayment(10m);
        _pdf.Bytes = new byte[] { 9, 8, 7 };

        var bytes = await _service.GenerateInvoicePdfAsync(1, CancellationToken.None);

        Assert.Equal(new byte[] { 9, 8, 7 }, bytes);
        Assert.Equal((invoice, 2, 1), _pdf.Request);
    }

    [Fact]
    public async Task GenerateInvoicePdf_Missing_ThrowsInvoiceNotFound()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.GenerateInvoicePdfAsync(5, CancellationToken.None));

        Assert.Equal("Invoice not found", ex.Message);
        Assert.Null(_pdf.Request);
    }
}

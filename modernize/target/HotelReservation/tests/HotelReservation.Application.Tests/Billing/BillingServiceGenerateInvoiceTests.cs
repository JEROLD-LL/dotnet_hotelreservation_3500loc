using HotelReservation.Application.Billing;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using Xunit;

namespace HotelReservation.Application.Tests.Billing;

public sealed class BillingServiceGenerateInvoiceTests
{
    private readonly FakeInvoiceWriteRepository _invoices = new();
    private readonly FakePaymentRepository _payments = new();
    private readonly FakeInvoiceLineItemReadRepository _lines = new();
    private readonly FakeInvoiceReadRepository _invoiceRead = new();
    private readonly FakeReservationReadRepository _reservations = new();
    private readonly FakeInvoicePdfGenerator _pdf = new();
    private readonly FakeUnitOfWork _uow = new();
    private readonly RecordingAuditLog _audit = new();
    private readonly FakePricingEngine _pricing = new();
    private readonly FakeBusinessDateService _businessDate = new() { Date = new DateTime(2025, 6, 13) };
    private readonly BillingService _service;

    public BillingServiceGenerateInvoiceTests()
    {
        _service = new BillingService(_invoices, _payments, _payments, _lines, _invoiceRead, _uow, _audit, _reservations, _pdf, _pricing, _businessDate);
        _pricing.Result = Breakdown(100m, 110m, 120m);
    }

    private static PriceBreakdownDto Breakdown(params decimal[] nights)
    {
        decimal subtotal = nights.Sum();
        decimal tax = Math.Round(subtotal * 0.10m, 2);
        var dto = new PriceBreakdownDto(subtotal / nights.Length, subtotal + tax)
        {
            Nights = nights.Length,
            Subtotal = subtotal,
            TaxAmount = tax,
        };
        foreach (var n in nights)
        {
            dto.AddNightRate(n);
        }

        return dto;
    }

    private Reservation Seed(string status = "CHECKED_IN", long id = 10) =>
        _reservations.Store[id] = new Reservation
        {
            ReservationId = id,
            BookingStatusCode = status,
            CheckInDate = new DateTime(2025, 6, 10),
            CheckOutDate = new DateTime(2025, 6, 13),
            Room = new Room { RoomId = 2, RoomType = new RoomType { RoomTypeId = 7 } },
            RatePlan = new RatePlan { RatePlanId = 8 },
        };

    [Theory]
    [InlineData("CHECKED_IN")]
    [InlineData("CHECKED_OUT")]
    public async Task GenerateInvoice_CheckedInOrOutReservation_SavesUnpaidInvoiceWithPricingTotals(string status)
    {
        var reservation = Seed(status);

        var invoice = await _service.GenerateInvoiceAsync(10, CancellationToken.None);

        Assert.Same(invoice, _invoices.Saved);
        Assert.Same(reservation, invoice.Reservation);
        Assert.Equal(10, invoice.ReservationId);
        Assert.Equal(new DateTime(2025, 6, 13), invoice.InvoiceDate);
        Assert.Equal("UNPAID", invoice.InvoiceStatusCode);
        Assert.Equal(330m, invoice.Subtotal);
        Assert.Equal(33m, invoice.TaxAmount);
        Assert.Equal(363m, invoice.TotalAmount);
    }

    [Fact]
    public async Task GenerateInvoice_PricesStayWithReservationRoomTypeRatePlanAndDates()
    {
        Seed();

        await _service.GenerateInvoiceAsync(10, CancellationToken.None);

        Assert.Equal((7L, 8L, new DateTime(2025, 6, 10), new DateTime(2025, 6, 13)), _pricing.Request);
    }

    [Fact]
    public async Task GenerateInvoice_AddsOneLineItemPerNightPlusTaxLine()
    {
        Seed();

        var invoice = await _service.GenerateInvoiceAsync(10, CancellationToken.None);

        var items = invoice.LineItems.ToList();
        Assert.Equal(4, items.Count);
        Assert.Equal(new[] { "Night 2025-06-10", "Night 2025-06-11", "Night 2025-06-12", "Tax" }, items.Select(i => i.Description));
        Assert.Equal(new[] { 100m, 110m, 120m, 33m }, items.Select(i => i.UnitPrice));
        Assert.Equal(new[] { 100m, 110m, 120m, 33m }, items.Select(i => i.Amount));
        Assert.All(items, i => Assert.Equal(1, i.Quantity));
        Assert.All(items, i => Assert.Same(invoice, i.Invoice));
    }

    [Fact]
    public async Task GenerateInvoice_Success_AuditsInvoiceWithSavedId()
    {
        Seed();

        await _service.GenerateInvoiceAsync(10, CancellationToken.None);

        // Saved invoice id is 0 in the in-memory fake because no database assigns it.
        Assert.Equal(new[] { "invoice:10:0" }, _audit.Entries);
    }

    [Fact]
    public async Task GenerateInvoice_ReservationNotFound_ThrowsValidation()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.GenerateInvoiceAsync(404, CancellationToken.None));

        Assert.Equal("Reservation not found: 404", ex.Message);
        Assert.Null(_invoices.Saved);
        Assert.Empty(_audit.Entries);
    }

    [Theory]
    [InlineData("PENDING")]
    [InlineData("CONFIRMED")]
    [InlineData("CANCELLED")]
    public async Task GenerateInvoice_InvalidBookingStatus_ThrowsInvalidState(string status)
    {
        Seed(status);

        var ex = await Assert.ThrowsAsync<InvalidStateException>(() => _service.GenerateInvoiceAsync(10, CancellationToken.None));

        Assert.Equal("generateInvoice requires CHECKED_IN or CHECKED_OUT, found " + status, ex.Message);
        Assert.Null(_pricing.Request);
        Assert.Null(_invoices.Saved);
        Assert.Empty(_audit.Entries);
    }

    [Fact]
    public async Task GenerateInvoice_InvoiceAlreadyExists_ThrowsInvalidState()
    {
        Seed();
        _invoiceRead.ByReservation[10] = new Invoice { InvoiceId = 1, ReservationId = 10 };

        var ex = await Assert.ThrowsAsync<InvalidStateException>(() => _service.GenerateInvoiceAsync(10, CancellationToken.None));

        Assert.Equal("Invoice already exists for reservation_id 10", ex.Message);
        Assert.Null(_pricing.Request);
        Assert.Null(_invoices.Saved);
        Assert.Empty(_audit.Entries);
    }

    [Fact]
    public async Task GenerateInvoice_PricingFails_PropagatesWithoutSaving()
    {
        Seed();
        var failing = new BillingService(_invoices, _payments, _payments, _lines, _invoiceRead, _uow, _audit, _reservations, _pdf, new ThrowingPricingEngine(), _businessDate);

        await Assert.ThrowsAsync<ValidationException>(() => failing.GenerateInvoiceAsync(10, CancellationToken.None));

        Assert.Null(_invoices.Saved);
        Assert.Empty(_audit.Entries);
    }

    [Fact]
    public async Task ExistsByReservationId_DelegatesToInvoiceReadRepository()
    {
        _invoiceRead.ByReservation[10] = new Invoice { InvoiceId = 1, ReservationId = 10 };

        Assert.True(await _service.ExistsByReservationIdAsync(10, CancellationToken.None));
        Assert.False(await _service.ExistsByReservationIdAsync(11, CancellationToken.None));
    }

    private sealed class ThrowingPricingEngine : HotelReservation.Application.Pricing.IPricingEngine
    {
        public Task<PriceBreakdownDto> CalculateReservationPriceAsync(long roomTypeId, long ratePlanId, DateTime checkInDate, DateTime checkOutDate, CancellationToken cancellationToken) =>
            throw new ValidationException("RatePlan not found: " + ratePlanId);
    }
}

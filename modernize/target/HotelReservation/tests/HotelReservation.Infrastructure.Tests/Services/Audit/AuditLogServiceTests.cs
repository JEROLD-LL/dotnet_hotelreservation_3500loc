using HotelReservation.Infrastructure.Services.Audit;
using Microsoft.Extensions.Logging;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Services.Audit;

public sealed class AuditLogServiceTests
{
    private sealed class CapturingLogger : ILogger<AuditLogService>
    {
        public List<(LogLevel Level, string Message)> Entries { get; } = new();

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(LogLevel logLevel) => true;

        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter) =>
            Entries.Add((logLevel, formatter(state, exception)));
    }

    private readonly CapturingLogger _logger = new();
    private readonly AuditLogService _service;

    public AuditLogServiceTests()
    {
        _service = new AuditLogService(_logger);
    }

    [Fact]
    public void Constructor_NullLogger_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new AuditLogService(null!));
    }

    [Fact]
    public void CreateReservation_LogsPendingReservationAtInformation()
    {
        _service.CreateReservation(12, 34);

        var entry = Assert.Single(_logger.Entries);
        Assert.Equal(LogLevel.Information, entry.Level);
        Assert.Equal("AUDIT ReservationService.createReservation reservation_id=12 room_id=34 booking_status=PENDING", entry.Message);
    }

    [Fact]
    public void Confirm_LogsReservationId()
    {
        _service.Confirm(5);

        Assert.Equal("AUDIT ReservationService.confirmReservation reservation_id=5", Assert.Single(_logger.Entries).Message);
    }

    [Fact]
    public void Cancel_LogsReservationId()
    {
        _service.Cancel(6);

        Assert.Equal("AUDIT ReservationService.cancelReservation reservation_id=6", Assert.Single(_logger.Entries).Message);
    }

    [Fact]
    public void Payment_LogsInvoicePaymentAndAmount()
    {
        _service.Payment(1, 2, "10.00");

        Assert.Equal(
            "AUDIT BillingService.recordPayment invoice_id=1 payment_id=2 amount=10.00 payment_status=SUCCESSFUL",
            Assert.Single(_logger.Entries).Message);
    }

    [Fact]
    public void Availability_LogsRoomTypeDatesAndRoomCount()
    {
        _service.Availability(7, "2025-06-10", "2025-06-15", 3);

        Assert.Equal(
            "AUDIT AvailabilityService.checkAvailability room_type_id=7 check_in_date=2025-06-10 check_out_date=2025-06-15 rooms=3",
            Assert.Single(_logger.Entries).Message);
    }

    [Fact]
    public void CheckIn_LogsReservationId()
    {
        _service.CheckIn(8);

        var entry = Assert.Single(_logger.Entries);
        Assert.Equal(LogLevel.Information, entry.Level);
        Assert.Equal("AUDIT CheckInService.processCheckIn reservation_id=8", entry.Message);
    }

    [Fact]
    public void CheckOut_LogsReservationAndInvoiceIds()
    {
        _service.CheckOut(8, 21);

        var entry = Assert.Single(_logger.Entries);
        Assert.Equal(LogLevel.Information, entry.Level);
        Assert.Equal("AUDIT CheckInService.processCheckOut reservation_id=8 invoice_id=21", entry.Message);
    }

    [Fact]
    public void Price_LogsRoomTypeRatePlanAndTotal()
    {
        _service.Price(3, 4, "330.00");

        var entry = Assert.Single(_logger.Entries);
        Assert.Equal(LogLevel.Information, entry.Level);
        Assert.Equal("AUDIT PricingEngine.calculateReservationPrice room_type_id=3 rate_plan_id=4 total_amount=330.00", entry.Message);
    }

    [Fact]
    public void Invoice_LogsReservationAndInvoiceIds()
    {
        _service.Invoice(8, 21);

        var entry = Assert.Single(_logger.Entries);
        Assert.Equal(LogLevel.Information, entry.Level);
        Assert.Equal("AUDIT BillingService.generateInvoice reservation_id=8 invoice_id=21", entry.Message);
    }
}

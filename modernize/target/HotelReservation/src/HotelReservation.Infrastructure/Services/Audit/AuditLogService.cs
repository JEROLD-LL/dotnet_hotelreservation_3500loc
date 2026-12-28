// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Common.Interfaces;
using Microsoft.Extensions.Logging;

namespace HotelReservation.Infrastructure.Services.Audit;

/// <summary>
/// Persists reservation lifecycle audit events.
/// Replaces the legacy OperationAuditLog (System.Diagnostics.Trace) with structured ILogger output.
/// </summary>
public sealed class AuditLogService : IAuditLog
{
    // NEW CONSTANTS GO HERE

    private readonly ILogger<AuditLogService> _logger;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes a new instance of the <see cref="AuditLogService"/> class.
    /// </summary>
    /// <param name="logger">Logger used to emit audit entries.</param>
    public AuditLogService(ILogger<AuditLogService> logger)
    {
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    /// <inheritdoc />
    public void Payment(long invoiceId, long paymentId, string amount)
    {
        _logger.LogInformation(
            "AUDIT BillingService.recordPayment invoice_id={InvoiceId} payment_id={PaymentId} amount={Amount} payment_status=SUCCESSFUL",
            invoiceId,
            paymentId,
            amount);
    }

    /// <inheritdoc />
    public void Confirm(long reservationId)
    {
        _logger.LogInformation(
            "AUDIT ReservationService.confirmReservation reservation_id={ReservationId}",
            reservationId);
    }

    /// <inheritdoc />
    public void Cancel(long reservationId)
    {
        _logger.LogInformation(
            "AUDIT ReservationService.cancelReservation reservation_id={ReservationId}",
            reservationId);
    }

    /// <inheritdoc />
    public void Availability(long roomTypeId, string checkIn, string checkOut, int rooms)
    {
        _logger.LogInformation(
            "AUDIT AvailabilityService.checkAvailability room_type_id={RoomTypeId} check_in_date={CheckIn} check_out_date={CheckOut} rooms={Rooms}",
            roomTypeId,
            checkIn,
            checkOut,
            rooms);
    }

    /// <inheritdoc />
    public void CheckIn(long reservationId)
    {
        _logger.LogInformation(
            "AUDIT CheckInService.processCheckIn reservation_id={ReservationId}",
            reservationId);
    }

    /// <inheritdoc />
    public void CheckOut(long reservationId, long invoiceId)
    {
        _logger.LogInformation(
            "AUDIT CheckInService.processCheckOut reservation_id={ReservationId} invoice_id={InvoiceId}",
            reservationId,
            invoiceId);
    }

    /// <inheritdoc />
    public void Price(long roomTypeId, long ratePlanId, string total)
    {
        _logger.LogInformation(
            "AUDIT PricingEngine.calculateReservationPrice room_type_id={RoomTypeId} rate_plan_id={RatePlanId} total_amount={TotalAmount}",
            roomTypeId,
            ratePlanId,
            total);
    }

    /// <inheritdoc />
    public void Invoice(long reservationId, long invoiceId)
    {
        _logger.LogInformation(
            "AUDIT BillingService.generateInvoice reservation_id={ReservationId} invoice_id={InvoiceId}",
            reservationId,
            invoiceId);
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public void CreateReservation(long reservationId, long roomId)
    {
        _logger.LogInformation(
            "AUDIT ReservationService.createReservation reservation_id={ReservationId} room_id={RoomId} booking_status=PENDING",
            reservationId,
            roomId);
    }
}

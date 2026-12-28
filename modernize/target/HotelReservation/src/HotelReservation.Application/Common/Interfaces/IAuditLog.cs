// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Common.Interfaces;

/// <summary>
/// Contract for recording audit entries of reservation lifecycle operations.
/// Replaces the legacy OperationAuditLog service.
/// </summary>
public interface IAuditLog
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Records an audit entry for a newly created reservation (booking status PENDING).
    /// </summary>
    /// <param name="reservationId">Identifier of the created reservation.</param>
    /// <param name="roomId">Identifier of the room assigned to the reservation.</param>
    void CreateReservation(long reservationId, long roomId);

    /// <summary>
    /// Records an audit entry for a successfully recorded payment against an invoice.
    /// </summary>
    /// <param name="invoiceId">Identifier of the invoice the payment is applied to.</param>
    /// <param name="paymentId">Identifier of the recorded payment.</param>
    /// <param name="amount">Payment amount as recorded (string representation, legacy compatible).</param>
    void Payment(long invoiceId, long paymentId, string amount);

    /// <summary>
    /// Records an audit entry when a reservation is confirmed (legacy OperationAuditLog.Confirm).
    /// </summary>
    /// <param name="reservationId">Identifier of the confirmed reservation.</param>
    void Confirm(long reservationId);

    /// <summary>
    /// Records an audit entry when a reservation is cancelled (legacy OperationAuditLog.Cancel).
    /// </summary>
    /// <param name="reservationId">Identifier of the cancelled reservation.</param>
    void Cancel(long reservationId);

    /// <summary>
    /// Records an audit entry when room availability is checked for a room type and stay
    /// (legacy OperationAuditLog.Availability).
    /// </summary>
    /// <param name="roomTypeId">Identifier of the requested room type.</param>
    /// <param name="checkIn">Requested check-in date (string representation, legacy compatible).</param>
    /// <param name="checkOut">Requested check-out date (string representation, legacy compatible).</param>
    /// <param name="rooms">Number of rooms requested.</param>
    void Availability(long roomTypeId, string checkIn, string checkOut, int rooms);

    /// <summary>
    /// Records an audit entry when a reservation is checked in (legacy OperationAuditLog.CheckIn).
    /// </summary>
    /// <param name="reservationId">Identifier of the checked-in reservation.</param>
    void CheckIn(long reservationId);

    /// <summary>
    /// Records an audit entry when a reservation is checked out and its invoice is generated
    /// (legacy OperationAuditLog.CheckOut).
    /// </summary>
    /// <param name="reservationId">Identifier of the checked-out reservation.</param>
    /// <param name="invoiceId">Identifier of the invoice generated at check-out.</param>
    void CheckOut(long reservationId, long invoiceId);

    /// <summary>
    /// Records an audit entry when a reservation price is calculated
    /// (legacy OperationAuditLog.Price).
    /// </summary>
    /// <param name="roomTypeId">Identifier of the room type priced.</param>
    /// <param name="ratePlanId">Identifier of the rate plan applied.</param>
    /// <param name="total">Calculated total amount (string representation, legacy compatible).</param>
    void Price(long roomTypeId, long ratePlanId, string total);

    /// <summary>
    /// Records an audit entry when an invoice is generated for a reservation
    /// (legacy OperationAuditLog.Invoice).
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation the invoice belongs to.</param>
    /// <param name="invoiceId">Identifier of the generated invoice.</param>
    void Invoice(long reservationId, long invoiceId);

    // NEW METHODS GO HERE
}

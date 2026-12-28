// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Domain.Entities;

/// <summary>
/// Payment entity (legacy table "Payment", legacy <c>Domain/Payment.cs</c>).
/// Persistence mapping lives in Infrastructure, not in the Domain layer.
/// </summary>
public class Payment
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Primary key (legacy column "payment_id").
    /// </summary>
    public long PaymentId { get; set; }

    /// <summary>
    /// Foreign key to the invoice (legacy column "invoice_id").
    /// </summary>
    public long InvoiceId { get; set; }

    /// <summary>
    /// Navigation to the invoice (legacy virtual property <c>Invoice</c>, foreign key <c>InvoiceId</c>).
    /// </summary>
    public Invoice Invoice { get; set; } = new();

    /// <summary>
    /// Amount paid (legacy column "amount").
    /// </summary>
    public decimal Amount { get; set; }

    /// <summary>
    /// Payment method (legacy column "payment_method", required, max length 40).
    /// </summary>
    public string PaymentMethod { get; set; } = string.Empty;

    /// <summary>
    /// Persisted payment status code (legacy column "payment_status", required, max length 32).
    /// Stored as the enum member name produced by <c>StatusCodec.Code(PaymentStatus)</c>.
    /// </summary>
    public string PaymentStatusCode { get; set; } = string.Empty;

    /// <summary>
    /// Date and time the payment was recorded (legacy column "payment_date").
    /// </summary>
    public DateTime PaymentDate { get; set; }

    /// <summary>
    /// External transaction reference (legacy column "transaction_reference", required, max length 80).
    /// </summary>
    public string TransactionReference { get; set; } = string.Empty;

    // NEW METHODS GO HERE
}

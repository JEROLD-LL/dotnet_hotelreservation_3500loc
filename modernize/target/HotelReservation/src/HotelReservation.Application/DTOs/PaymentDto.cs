// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Payment data (migrated from legacy <c>Domain/Payment.cs</c>).
/// </summary>
/// <param name="PaymentId">Identifier of the payment (legacy column "payment_id").</param>
/// <param name="InvoiceId">Identifier of the invoice the payment is applied to (legacy column "invoice_id").</param>
/// <param name="Amount">Amount paid (legacy column "amount").</param>
/// <param name="PaymentMethod">Payment method (legacy column "payment_method").</param>
/// <param name="PaymentStatusCode">Persisted payment status code (legacy column "payment_status").</param>
/// <param name="PaymentDate">Date and time the payment was recorded (legacy column "payment_date").</param>
/// <param name="TransactionReference">External transaction reference (legacy column "transaction_reference").</param>
public sealed record PaymentDto(
    long PaymentId,
    long InvoiceId,
    decimal Amount,
    string PaymentMethod,
    string PaymentStatusCode,
    DateTime PaymentDate,
    string TransactionReference)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
